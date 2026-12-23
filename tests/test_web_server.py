import http.client
import json
import socket
import subprocess
import sys
from threading import Thread

import pytest
from web_help import add_tab_page, make_old_song, wait_for, write_wave

from fingerstyle_transcriber import model_files
from fingerstyle_transcriber.web import computer, server, song_queue
from fingerstyle_transcriber.web.computer import Card
from fingerstyle_transcriber.web.server import WebServer

HOSTILE_TITLE = "<img src=x onerror=alert(1)>"


def finish(tell, folder, source, title):
    (folder / "notation").mkdir()
    (folder / "notation/song_beats.txt").write_text(title)


@pytest.fixture
def web(monkeypatch, tmp_path):
    monkeypatch.setattr(song_queue, "TICK_SECONDS", 0.02)
    monkeypatch.setattr(song_queue, "CHECK_SECONDS", 0)
    monkeypatch.setattr(song_queue, "make_lead_sheet", finish)
    monkeypatch.setattr(computer, "read_card", lambda: Card("RTX 3070 Ti", 8192, 6300))
    monkeypatch.setattr(computer, "has_musescore", lambda: True)
    monkeypatch.setattr(model_files, "missing_files", list)
    make_old_song(tmp_path / "output", "older")
    (tmp_path / "secret.pdf").write_text("secret")
    web = WebServer(0, tmp_path / "output")
    Thread(target=web.serve_forever, args=(0.02,), daemon=True).start()
    yield web
    web.shutdown()
    web.close()


def ask(web, method, path, body=None, **headers):
    here = f"127.0.0.1:{web.server_port}"
    headers = {"Host": here, "Origin": f"http://{here}"} | headers
    connection = http.client.HTTPConnection("127.0.0.1", web.server_port, timeout=10)
    try:
        connection.request(method, path, body, {k: v for k, v in headers.items() if v})
        answer = connection.getresponse()
        return answer, answer.read()
    finally:
        connection.close()


def read_songs(web):
    return json.loads(ask(web, "GET", "/api/songs")[1])


def test_only_this_computer_can_connect(web):
    assert web.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1", "127.0.0.1:1", "evil.example:80"])
def test_a_request_for_another_host_is_refused(web, host):
    song = read_songs(web)["songs"][0]["id"]
    for method, path in (
        ("GET", "/api/songs"),
        ("GET", "/songs"),
        ("GET", f"/api/songs/{song}"),
        ("GET", f"/song/{song}/tab"),
        ("GET", f"/song/{song}/versions"),
        ("GET", f"/files/{song}/easiest/both.mp3"),
        ("POST", f"/api/songs/{song}/tab"),
        ("POST", "/api/download/start"),
    ):
        answer, _ = ask(web, method, path, Host=host, Origin=f"http://{host}")

        assert answer.status == 403


@pytest.mark.parametrize("origin", [None, "null", "http://evil.example", "https://127.0.0.1"])
def test_a_change_from_another_site_is_refused(web, origin):
    answer, _ = ask(web, "POST", "/api/songs?name=a.mp3", b"sound", Origin=origin)

    assert answer.status == 403
    assert read_songs(web)["queue"] == []


def test_localhost_is_this_server_too(web):
    here = f"localhost:{web.server_port}"

    answer, _ = ask(web, "POST", "/api/download/pause", Host=here, Origin=f"http://{here}")

    assert answer.status == 200


def test_an_added_song_goes_through_the_queue(web, tmp_path):
    sound = write_wave(tmp_path / "a.wav").read_bytes()

    answer, _ = ask(web, "POST", "/api/songs?name=%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E", sound)

    assert answer.status == 200
    wait_for(lambda: len(read_songs(web)["songs"]) == 2)
    assert read_songs(web)["songs"][0]["title"] == HOSTILE_TITLE


@pytest.mark.parametrize(
    "path",
    [
        "/pdf/../lead-sheet",
        "/pdf/%2e%2e/lead-sheet",
        "/pdf/older/lead-sheet",
        "/pdf/{song}/../../../secret.pdf",
        "/pdf/{song}/song.json",
        "/pdf/{song}/tab",
        "/../secret.pdf",
        "/..%5Csecret.pdf",
        "/pages/songs.html",
        "/server.py",
        "/api/songs/older",
        "/api/songs/..",
        "/api/songs/{song}/tab",
        "/song/older/tab",
        "/song/older/versions",
        "/song/{song}",
        "/song/{song}/tab/x",
        "/song/{song}/versions/x",
        "/files/{song}/easiest/tab.pdf",
        "/files/{song}/easiest/song.json",
        "/files/{song}/../lead_sheet.pdf",
        "/files/{song}/easiest/../../lead_sheet.pdf",
        "/files/{song}/easiest/..%2F..%2Flead_sheet.pdf",
        "/files/{song}/easiest/..\\..\\lead_sheet.pdf",
        "/files/../easiest/tab.pdf",
    ],
)
def test_paths_that_the_server_does_not_know_give_nothing(web, path):
    song = read_songs(web)["songs"][0]["id"]

    answer, _ = ask(web, "GET", path.format(song=song))

    assert answer.status == 404


def test_the_pdf_of_a_song_opens(web):
    song = read_songs(web)["songs"][0]

    answer, content = ask(web, "GET", f"/pdf/{song['id']}/{song['pdf']}")

    assert (answer.status, content) == (200, b"%PDF lead sheet")
    assert answer.headers["Content-Type"] == "application/pdf"


def test_a_song_from_the_terminal_cannot_be_removed(web):
    song = read_songs(web)["songs"][0]["id"]

    answer, _ = ask(web, "POST", f"/api/songs/{song}/remove")

    assert answer.status == 409
    assert (web.songs.output / "older/lead_sheet.pdf").is_file()


@pytest.mark.parametrize("path", ["/api/songs/x/delete", "/api/songs/x", "/api", "/", "/api/song"])
def test_unknown_changes_are_refused(web, path):
    assert ask(web, "POST", path)[0].status == 404


@pytest.mark.parametrize("length", ["-1", "many", "Â²"])
def test_a_wrong_size_is_refused(web, length):
    with socket.create_connection(("127.0.0.1", web.server_port), timeout=10) as connection:
        here = f"127.0.0.1:{web.server_port}"
        head = f"POST /api/songs?name=a HTTP/1.1\r\nHost: {here}\r\nOrigin: http://{here}\r\n"
        connection.sendall(f"{head}Content-Length: {length}\r\n\r\n".encode())
        assert b" 409 " in connection.recv(100)

    assert read_songs(web)["queue"] == []


def test_the_first_page_depends_on_the_computer(monkeypatch, web):
    assert ask(web, "GET", "/")[0].headers["Location"] == "/songs"

    monkeypatch.setattr(computer, "has_musescore", lambda: False)
    assert ask(web, "GET", "/")[0].headers["Location"] == "/computer"


def test_every_page_file_is_served(web):
    for path in server.PAGE_FILES:
        answer, content = ask(web, "GET", path)

        assert answer.status == 200
        assert content


def test_a_second_server_on_the_same_port_does_not_start(web, tmp_path):
    with pytest.raises(OSError):
        WebServer(web.server_port, tmp_path / "other")

    assert not (tmp_path / "other").exists()


def test_the_server_never_loads_the_model_library():
    code = "import sys, fingerstyle_transcriber.web.server; print('torch' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert result.stdout.strip() == "False"


def make_tab_pages(web, title="Song"):
    folder = web.songs.output / "older"
    for name in ("tab", "tab/closest"):
        add_tab_page(folder / name)
    about = {"title": title, "artist": "Someone", "file": "a.mp3", "kind": "Audio"}
    state = {"seconds": 171.4, "added": "2026-12-23", "state": "done", "problem": None}
    web.songs.save(folder, about | state)
    return read_songs(web)["songs"][0]


def test_one_answer_describes_both_versions_of_a_song(web):
    row = make_tab_pages(web)

    page = json.loads(ask(web, "GET", f"/api/songs/{row['id']}")[1])

    assert row["has_tab_page"]
    assert (page["title"], page["artist"], page["seconds"]) == ("Song", "Someone", 171.4)
    easiest, closest = page["versions"]
    assert (easiest["version"], closest["version"]) == ("easiest", "closest")
    assert easiest["line"] == "G shapes, standard tuning, capo 4"
    assert easiest["distance"] == "1 semitone below the recording"
    assert easiest["bars"][0]["notes"][0]["fret"] == 3
    assert easiest["sounds"].keys() == {"recording", "both", "guitar"}
    assert easiest["files"].keys() == {"pdf", "gp5", "musicxml", "midi", "mp3", "slow_mp3"}


def test_every_link_of_a_song_gives_its_own_file(web):
    page = json.loads(ask(web, "GET", f"/api/songs/{make_tab_pages(web)['id']}")[1])

    contents = set()
    for version in page["versions"]:
        for link in version["sounds"].values():
            answer, content = ask(web, "GET", link)
            assert (answer.status, answer.headers["Content-Type"]) == (200, "audio/mpeg")
            assert answer.headers["Content-Disposition"] is None
            contents.add(content)
        for link in version["files"].values():
            answer, content = ask(web, "GET", link)
            assert answer.status == 200
            assert answer.headers["Content-Disposition"].startswith("attachment; ")
            contents.add(content)
    assert len(contents) == 18
    assert b"closest/closest_slow.mp3" in contents


def test_a_hostile_title_stays_inside_the_name_of_a_saved_file(web):
    row = make_tab_pages(web, title='a"\r\nSet-Cookie: x=1; ../♭')

    answer, _ = ask(web, "GET", f"/files/{row['id']}/closest/tab.pdf")

    assert answer.headers["Set-Cookie"] is None
    assert answer.headers["Content-Disposition"] == (
        "attachment; filename*=UTF-8''a%22%0D%0ASet-Cookie%3A%20x%3D1%3B%20..%2F%E2%99%AD"
        "%20tab%20closest.pdf"
    )


@pytest.mark.parametrize("content", [None, "", "[]", "{", '{"bars": []}'])
def test_a_song_without_tab_data_has_no_versions(web, content):
    song = read_songs(web)["songs"][0]["id"]
    if content is not None:
        (web.songs.output / "older/tab").mkdir()
        (web.songs.output / "older/tab/tab_data.json").write_text(content)

    answer, page = ask(web, "GET", f"/api/songs/{song}")

    assert answer.status == 200
    assert json.loads(page) == {
        "id": song,
        "title": "older",
        "artist": "",
        "seconds": 171.4,
        "versions": [],
    }


def test_the_tab_page_of_a_song_opens(web):
    song = read_songs(web)["songs"][0]["id"]

    answer, content = ask(web, "GET", f"/song/{song}/tab")

    assert answer.status == 200
    assert b"/tab.js" in content


def test_the_versions_page_of_a_song_opens(web):
    song = read_songs(web)["songs"][0]["id"]

    answer, content = ask(web, "GET", f"/song/{song}/versions")

    assert answer.status == 200
    assert b"/versions.js" in content


def test_a_tab_is_only_made_for_this_page(web):
    song = make_tab_pages(web)["id"]
    (web.songs.output / "older/source").write_bytes(b"sound")

    refused, _ = ask(web, "POST", f"/api/songs/{song}/tab", Origin="http://evil.example")

    assert refused.status == 403
    assert read_songs(web)["queue"] == []
