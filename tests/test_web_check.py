import json
import shutil
import socket

import numpy as np
import pytest
from arrange_help import SOUND, write_heard_song, write_irregular_song
from web_help import add_tab_page, ask, read_songs, write_wave

from fingerstyle_transcriber import tools
from fingerstyle_transcriber.choices import CHOICES, NO_CHOICES
from fingerstyle_transcriber.corrections import write_corrections
from fingerstyle_transcriber.tools import load_audio
from fingerstyle_transcriber.web import check_page

ABOUT = {
    "title": "Song",
    "artist": "Someone",
    "file": "a.mp3",
    "kind": "Audio",
    "seconds": 20,
    "added": "2026-12-24",
    "state": "done",
    "problem": None,
}


@pytest.fixture
def song(web):
    shutil.rmtree(web.songs.output / "older")
    folder = write_heard_song(web.songs.output / "heard")
    write_corrections(folder, SOUND)
    web.songs.save(folder, ABOUT)
    write_wave(folder / "source.wav", seconds=3).rename(folder / "source")
    return read_songs(web)["songs"][0]["id"]


def read_check(web, song):
    answer, content = ask(web, "GET", f"/api/songs/{song}/check")
    assert answer.status == 200
    return json.loads(content)


def save(web, song, **sent):
    body = json.dumps(NO_CHOICES | sent)
    answer, content = ask(web, "POST", f"/api/songs/{song}/check", body)
    return answer.status, json.loads(content)


def test_the_bars_have_the_chords_that_sound(web, song):
    page = read_check(web, song)

    assert (page["title"], page["artist"], page["seconds"]) == ("Song", "Someone", 20)
    assert len(page["bars"]) == 10
    first, third = page["bars"][0], page["bars"][2]
    assert (first["number"], first["length"], first["section"]) == (1, 16, "Verse")
    assert first["chords"] == [
        {
            "at": 0,
            "length": 16,
            "name": "E♭",
            "pitches": [51, 58, 63, 67],
            "continues": False,
            "heard": "E♭",
            "changed": False,
        }
    ]
    assert (third["chords"][0]["name"], third["chords"][0]["continues"]) == ("E♭", True)


def test_the_melody_is_as_the_model_wrote_it_and_knows_its_part(web, song):
    page = read_check(web, song)

    assert [(p["line"], p["start"], p["octaves"], p["found_octaves"]) for p in page["parts"]] == [
        ("vocal", 0.0, -1, -1),
        ("instrumental", 10.0, 0, 0),
        ("instrumental", 14.0, -1, -1),
    ]
    assert page["parts"][1]["match"] == 1
    assert page["notes"][0] == {
        "start": 0,
        "end": 1,
        "pitch": 75,
        "line": "vocal",
        "part": 0,
        "left_out": False,
    }
    assert [note["part"] for note in page["notes"]] == [0, 0, 1, 1, 1, 1, 2, 2, 2, 2]


def test_a_note_under_the_voice_is_marked(web, song):
    lines = web.songs.output / "heard/model/melody_instrumental.lab"
    lines.write_text("0.5\t1\t60\n10\t11\t63")

    notes = read_check(web, song)["notes"]

    assert [note["left_out"] for note in notes] == [False, False, True, False]


def test_the_key_and_the_chords_that_fit_it(web, song):
    key = read_check(web, song)["key"]

    assert (key["chosen"], key["name"], key["found"]) == (None, "E♭ major", "E♭ major")
    assert len(key["all"]) == 24
    assert [chord["name"] for chord in key["places"][0]["chords"]] == [
        "E♭",
        "Fm",
        "Gm",
        "A♭",
        "B♭",
        "Cm",
    ]


def test_more_than_one_key_is_told_with_its_time(web, song):
    corrections = web.songs.output / "heard/corrections.json"
    report = json.loads(corrections.read_text())
    report["keys"]["keys"] = [[0, 12.1, "Eb:major"], [12.1, 20, "F:major"]]
    corrections.write_text(json.dumps(report))

    key = read_check(web, song)["key"]

    assert key["found"] == "E♭ major, F major from 0:12"
    assert [(place["bar"], place["name"]) for place in key["places"]] == [
        (1, "E♭ major"),
        (7, "F major"),
    ]


def test_the_first_key_starts_at_bar_1_when_the_song_starts_late_in_it(web, song):
    beats = [(0.0, 4, 4, 4), *((i / 2, (i - 1) % 4 + 1, 4, 4) for i in range(1, 42))]
    rows = "\n".join("\t".join(map(str, row)) for row in beats)
    (web.songs.output / "heard/model/notation/song_beats.txt").write_text(rows)

    page = read_check(web, song)

    assert (page["bars"][0]["start"], page["bars"][0]["chords"][0]["at"]) == (-1.5, 12)
    assert page["key"]["places"][0]["bar"] == 1


def test_saved_choices_come_back_in_the_answer(web, song):
    sent = {
        "octaves": [{"line": "vocal", "start": 0.0, "octaves": -2}],
        "chords": [{"bar": 3, "at": 0, "name": "bb7"}],
        "key": "Ab:major",
    }

    status, page = save(web, song, **sent)

    assert status == 200
    assert page == read_check(web, song)
    changed = page["bars"][2]["chords"][0]
    assert (changed["name"], changed["heard"], changed["changed"]) == ("B♭7", "E♭", True)
    assert (page["parts"][0]["octaves"], page["parts"][0]["found_octaves"]) == (-2, -1)
    assert (page["key"]["chosen"], page["key"]["name"]) == ("Ab:major", "A♭ major")
    assert page["choices"]["chords"] == [{"bar": 3, "at": 0, "name": "B♭7"}]

    choices = web.songs.output / "heard" / CHOICES
    before = choices.stat().st_mtime_ns
    assert save(web, song, **page["choices"]) == (200, page)
    assert choices.stat().st_mtime_ns == before


def test_everything_back_is_no_change(web, song):
    before = read_check(web, song)
    save(web, song, key="C:major", chords=[{"bar": 1, "at": 0, "name": "C"}])

    assert save(web, song) == (200, before)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b"", "could not be read"),
        (b"{", "could not be read"),
        (b"\xff", "could not be read"),
        (b"[" * 100000, "could not be read"),
        (b"[]", "could not be read"),
        (b"null", "could not be read"),
        (b'{"octaves": [], "chords": [], "key": "../x"}', "could not be read"),
        (
            b'{"octaves": [], "chords": [{"bar": 99, "at": 0, "name": "C"}], "key": null}',
            "does not fit this song",
        ),
        (
            b'{"octaves": [], "chords": [{"bar": 1, "at": 0, "name": "H7"}], "key": null}',
            "This chord is not known. Write it like Bb7, F#m7, Gsus4 or C/E.",
        ),
    ],
)
def test_wrong_choices_are_refused_and_change_nothing(web, song, body, message):
    answer, content = ask(web, "POST", f"/api/songs/{song}/check", body)

    assert answer.status == 409
    assert message in json.loads(content)["error"]
    assert not (web.songs.output / "heard" / CHOICES).exists()


@pytest.mark.parametrize("length", ["", "-1", "9999999999"])
def test_a_wrong_size_of_the_choices_is_refused(web, song, length):
    with socket.create_connection(("127.0.0.1", web.server_port), timeout=10) as connection:
        here = f"127.0.0.1:{web.server_port}"
        head = f"POST /api/songs/{song}/check HTTP/1.1\r\nHost: {here}\r\nOrigin: http://{here}\r\n"
        connection.sendall(f"{head}Content-Length: {length}\r\n\r\n".encode())

        assert b" 409 " in connection.recv(100)


def test_choices_from_another_site_are_refused(web, song):
    body = json.dumps(NO_CHOICES | {"key": "C:major"})

    answer, _ = ask(web, "POST", f"/api/songs/{song}/check", body, Origin="http://evil.example")

    assert answer.status == 403
    assert not (web.songs.output / "heard" / CHOICES).exists()


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_song_without_a_transcription_has_no_check(web, method):
    older = read_songs(web)["songs"][0]
    body = json.dumps(NO_CHOICES)

    assert not older["has_check_page"]
    for song in (older["id"], "unknown", ".."):
        assert ask(web, method, f"/api/songs/{song}/check", body)[0].status == 404


def test_a_broken_transcription_has_no_check(web, song):
    (web.songs.output / "heard/corrections.json").write_text("[]")

    assert ask(web, "GET", f"/api/songs/{song}/check")[0].status == 404


def test_nothing_is_saved_while_the_tab_is_made(web, song):
    web.songs.update(web.songs.output / "heard", state="waiting for the tab")
    web.queue.next_check = float("inf")

    status, answer = save(web, song, key="C:major")

    assert (status, "The tab of this song is being made" in answer["error"]) == (409, True)
    assert not (web.songs.output / "heard" / CHOICES).exists()


def test_a_song_from_the_terminal_can_be_checked_without_its_recording(web, song):
    for name in ("song.json", "source"):
        (web.songs.output / "heard" / name).unlink()
    (web.songs.output / "heard/model/result.json").write_text('{"duration_seconds": 20.5}')

    page = read_check(web, song)

    assert (page["title"], page["seconds"], page["recording"]) == ("heard", 20.5, None)
    assert ask(web, "GET", f"/song/{song}/recording.mp3")[0].status == 404


def test_the_recording_is_made_once_and_starts_where_the_song_starts(monkeypatch, web, song):
    link = read_check(web, song)["recording"]

    answer, content = ask(web, "GET", link)
    monkeypatch.setattr(check_page, "run_ffmpeg", None)
    again = ask(web, "GET", link)[1]

    assert answer.headers["Content-Type"] == "audio/mpeg"
    assert content == again == (web.songs.output / "heard/recording.mp3").read_bytes()
    source, made = (load_audio(web.songs.output / "heard" / n) for n in ("source", "recording.mp3"))
    window = made[2000:42000]
    fits = [np.dot(window, source[2000 + shift : 42000 + shift]) for shift in range(-300, 300)]
    assert abs(int(np.argmax(fits)) - 300) < 0.01 * tools.SAMPLE_RATE


def test_a_recording_that_cannot_be_read_is_told(web, song):
    (web.songs.output / "heard/source").write_text("words")

    answer, content = ask(web, "GET", f"/song/{song}/recording.mp3")

    assert answer.status == 409
    assert "The sound of this song could not be read" in json.loads(content)["error"]
    assert not (web.songs.output / "heard/recording.mp3").exists()


def test_changes_after_the_tab_ask_for_a_new_one(web, song):
    folder = web.songs.output / "heard"
    assert read_check(web, song)["changed_since_tab"]
    add_tab_page(folder / "tab")
    assert not read_check(web, song)["changed_since_tab"]
    assert not read_songs(web)["songs"][0]["can_make_tab"]

    save(web, song, key="C:major")

    assert read_check(web, song)["changed_since_tab"]
    row = read_songs(web)["songs"][0]
    assert (row["has_check_page"], row["can_make_tab"]) == (True, True)
    shutil.copy(folder / CHOICES, folder / "tab")
    assert not read_check(web, song)["changed_since_tab"]


def test_the_bars_are_the_bars_of_the_tab(web, song, arranged, tmp_path):
    folder = web.songs.output / "heard"
    irregular = tmp_path / "irregular"
    irregular.mkdir()
    write_irregular_song(irregular)
    shutil.rmtree(folder / "model")
    shutil.copytree(irregular, folder / "model")

    bars = read_check(web, song)["bars"]

    frame = ("number", "start", "end", "length", "meter", "beats", "section")
    assert [{name: bar[name] for name in frame} for bar in bars] == [
        {name: bar[name] for name in frame} for bar in arranged(irregular)["bars"]
    ]


def test_the_check_page_of_a_song_opens(web, song):
    answer, content = ask(web, "GET", f"/song/{song}/check")

    assert answer.status == 200
    assert b"/check.js" in content
