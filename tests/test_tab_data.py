import json

import pytest
from arrange_help import write_irregular_song

from fingerstyle_transcriber.arrange import main
from fingerstyle_transcriber.tab_data import TAB_DATA


@pytest.fixture
def arranged(monkeypatch, one_thread, tmp_path):
    for name in ("require_musescore", "require_ffmpeg", "render_tab_pdf", "render_audio"):
        monkeypatch.setattr(f"fingerstyle_transcriber.arrange.{name}", lambda *_: None)

    def run(source, *more):
        options = ["--tuning", "standard", "--capo", "0", "--transpose", "0", *more]
        monkeypatch.setattr("sys.argv", ["arrange", str(source), str(tmp_path / "tab"), *options])
        main()
        return json.loads((tmp_path / "tab" / TAB_DATA).read_text(encoding="utf-8"))

    return run


def seconds_of(bar, note):
    places = [*bar["beats"], {"at": bar["length"], "time": bar["end"]}]
    for first, second in zip(places, places[1:], strict=False):
        if first["at"] <= note["at"] < second["at"]:
            part = (note["at"] - first["at"]) / (second["at"] - first["at"])
            return first["time"] + part * (second["time"] - first["time"])


def test_every_bar_has_its_own_length_time_and_section(arranged, tmp_path):
    write_irregular_song(tmp_path)

    bars = arranged(tmp_path)["bars"]

    assert [(b["number"], b["meter"], b["length"]) for b in bars] == [
        (1, "4/4", 16),
        (2, "3/4", 12),
        (3, "7/8", 14),
        (4, "4/4", 16),
    ]
    assert [(b["start"], b["end"]) for b in bars] == [(0, 2), (2, 3.5), (3.5, 5.25), (5.25, 7.25)]
    assert [b["section"] for b in bars] == ["Verse", None, None, "Chorus"]
    assert bars[1]["beats"][1] == {"at": 4, "time": 2.5}


def test_a_chord_goes_on_in_the_next_bars(arranged, tmp_path):
    write_irregular_song(tmp_path)

    bars = arranged(tmp_path)["bars"]

    assert [b["chords"] for b in bars] == [
        [{"at": 0, "name": "C", "continues": False}],
        [{"at": 0, "name": "C", "continues": True}],
        [{"at": 0, "name": "C", "continues": True}],
        [{"at": 0, "name": "G", "continues": False}],
    ]


def test_the_notes_are_at_the_times_of_the_guitar_track(arranged, tmp_path):
    write_irregular_song(tmp_path)

    bars = arranged(tmp_path)["bars"]

    recording = json.loads((tmp_path / "tab/recording.json").read_text())
    written = {
        round(seconds_of(bar, note), 2) for bar in bars for note in bar["notes"] if not note["tied"]
    }
    assert written == {round(start, 2) for start, *_ in recording["notes"]}


def test_a_long_note_is_tied_and_every_note_fits_its_bar(arranged, transcription):
    lines = "0.5\t1\t62\n2.5\t4\t65"
    (transcription / "melody_vocal.lab").write_text(lines, encoding="utf-8")
    (transcription / "melody_instrumental.lab").write_text("", encoding="utf-8")

    bars = arranged(transcription)["bars"]

    assert any(note["tied"] and note["role"] == "melody" for note in bars[2]["notes"])
    for bar in bars:
        pressed = [note["fret"] for note in bar["notes"] if note["fret"]]
        assert bar["lowest_fret"] == min(pressed, default=None)
        assert bar["highest_fret"] == max(pressed, default=None)
        for note in bar["notes"]:
            assert 0 <= note["at"] < note["at"] + note["length"] <= bar["length"]
            assert 1 <= note["string"] <= 6


def test_a_pickup_is_a_short_bar_before_the_first_one(arranged, transcription):
    bars = arranged(transcription, "--bars", "3-3")["bars"]

    assert [(bar["number"], bar["length"]) for bar in bars] == [(2, 2), (3, 16)]
    assert bars[0]["end"] == bars[1]["start"] == 3


def test_a_hit_has_a_string_and_no_fret(arranged, transcription):
    report = {"hits": {"backbeat": True, "seconds": [1.5, 3.5]}}
    (transcription / "corrections.json").write_text(json.dumps(report), encoding="utf-8")

    data = arranged(transcription)

    hits = [note for bar in data["bars"] for note in bar["notes"] if note["role"] == "hit"]
    assert (data["hits"], len(hits)) == (1, 1)
    assert hits[0]["fret"] is None
    assert data["strings"] == ["e", "B", "G", "D", "A", "E"]
