import http.client
import json
import socket
import subprocess
import sys
from threading import Thread

import pytest
from web_help import make_old_song, wait_for, write_wave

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
    for method, path in (("GET", "/api/songs"), ("GET", "/songs"), ("POST", "/api/download/start")):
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


@pytest.mark.parametrize("length", ["-1", "many", "²"])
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
