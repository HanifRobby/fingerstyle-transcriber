import json

import pretty_midi
import pytest
from arrange_help import SOUND, write_heard_song

from fingerstyle_transcriber.arrange import read_song
from fingerstyle_transcriber.choices import (
    CHOICES,
    NO_CHOICES,
    ChoiceError,
    check_choices,
    read_choices,
    save_choices,
)
from fingerstyle_transcriber.chord_names import ChordNameError
from fingerstyle_transcriber.corrections import (
    describe_corrections,
    settings_by_hand,
    write_corrections,
)
from fingerstyle_transcriber.lead_sheet import read_grid, read_rows, write_lead_sheet

PHRASES = {
    "vocal": [{"start": 0.0, "octaves": -1}],
    "instrumental": [{"start": 10.0, "octaves": 0}, {"start": 14.0, "octaves": -1}],
}


@pytest.fixture
def song(tmp_path):
    return write_heard_song(tmp_path)


def choose(song, **sent):
    chords = read_rows(song / "model/notation/song_chords.txt")
    choices = check_choices(NO_CHOICES | sent, read_grid(song / "model"), chords, PHRASES)
    save_choices(song, choices)
    return choices


def chord(bar, at, name):
    return {"bar": bar, "at": at, "name": name}


def octave(line, start, octaves):
    return {"line": line, "start": start, "octaves": octaves}


def written_chords(song):
    return [tuple(row) for row in read_rows(song / "notation/song_chords.txt")]


def written_files(song):
    write_lead_sheet(song, "Song")
    return {
        path.relative_to(song): path.read_bytes()
        for path in song.rglob("*")
        if path.is_file() and path.suffix != ".musicxml" and path.name != CHOICES
    }


def instrumental_pitches(song):
    return [int(row[2]) for row in read_rows(song / "melody_instrumental.lab")]


def tracks(song):
    midi = pretty_midi.PrettyMIDI(str(song / "transcription.mid"))
    return {
        track.name: [(note.pitch, round(note.start, 2), round(note.end, 2)) for note in track.notes]
        for track in midi.instruments
    }


def test_the_octave_of_one_part_changes_only_that_part(song):
    choose(song, octaves=[octave("instrumental", 14.0, 1)])

    report = write_corrections(song, SOUND)

    assert instrumental_pitches(song) == [63, 65, 63, 65, 91, 89, 91, 89]
    assert report["instrumental"]["source"] == "automatic"


def test_a_part_is_found_by_its_start(song):
    choose(song, octaves=[octave("instrumental", 10.0, -2), octave("vocal", 0.0, 0)])

    report = write_corrections(song, SOUND)

    assert instrumental_pitches(song) == [39, 41, 39, 41, 67, 65, 67, 65]
    assert [row[2] for row in read_rows(song / "melody_vocal.lab")] == ["75", "77"]
    assert tracks(song)["Vocal"] == [(75, 0, 1)]
    assert tracks(song)["Ins"][0][0] == 39
    assert report["instrumental"]["phrases"][0]["octaves"] == 0
    assert "changed on the Check page: 2 octaves" in describe_corrections(report)


def test_a_chord_is_changed_from_a_beat_to_the_end_of_the_bar(song):
    choose(song, chords=[chord(2, 8, "Bb7")])

    write_corrections(song, SOUND)

    assert written_chords(song) == [
        ("0", "2", "Eb:maj"),
        ("2", "3.0", "Eb:maj"),
        ("3.0", "4.0", "Bb:7"),
        ("4.0", "6", "Eb:maj"),
        ("6", "7", "Bb:maj"),
        ("7", "20", "C:min"),
    ]
    parts = [(a, b) for pitch, a, b in sorted(tracks(song)["Chords"]) if pitch == 39]
    assert parts[:3] == [(0, 2), (2, 3), (4, 6)]
    assert {p for p, a, _ in tracks(song)["Chords"] if a == 3} == {46, 58, 62, 65, 68}


def test_a_chord_over_a_bar_line_is_changed_in_one_bar_only(song):
    choose(song, chords=[chord(3, 0, "Fm")])

    write_corrections(song, SOUND)

    assert written_chords(song)[1:3] == [("2", "4.0", "Eb:maj"), ("4.0", "6", "F:min")]


def test_a_changed_chord_ends_at_the_next_chord_of_the_bar(song):
    choose(song, chords=[chord(4, 0, "Gm")])

    write_corrections(song, SOUND)

    assert written_chords(song)[2:] == [("6", "7", "G:min"), ("7", "20", "C:min")]


def test_two_changes_in_one_bar_keep_their_places(song):
    choices = choose(song, chords=[chord(1, 8, "Eb"), chord(1, 0, "Cm")])

    write_corrections(song, SOUND)

    assert len(choices["chords"]) == 2
    assert written_chords(song)[:2] == [("0", "1.0", "C:min"), ("1.0", "2", "Eb:maj")]


def test_the_same_change_in_two_bars_is_kept_for_both(song):
    choices = choose(song, chords=[chord(2, 0, "Cm"), chord(3, 0, "Cm")])

    assert [(c["bar"], c["at"]) for c in choices["chords"]] == [(2, 0), (3, 0)]


def test_a_choice_equal_to_what_was_heard_is_no_choice(song):
    assert (
        choose(
            song,
            chords=[chord(1, 0, "D#"), chord(2, 4, "Eb"), chord(4, 8, "Cm")],
            octaves=[octave("vocal", 0.0, -1)],
        )
        == NO_CHOICES
    )
    assert not (song / CHOICES).exists()


def test_one_key_for_the_whole_song_changes_the_spelling_and_no_chord(song):
    choose(song, key="B:major", chords=[chord(1, 0, "Ebm")])

    report = write_corrections(song, SOUND)

    assert read_rows(song / "notation/song_keys.txt") == [["0.0", "20.0", "B:major"]]
    assert written_chords(song)[0][2] == "D#:min"
    assert written_chords(song)[1][2] == "Eb:maj"
    assert report["keys"]["keys"] == [[0.0, 20.0, "Eb:major"]]


def test_everything_back_gives_the_same_files_again(song):
    write_corrections(song, SOUND)
    before = written_files(song)
    choose(
        song,
        key="B:major",
        chords=[chord(2, 8, "F#m7b5/C")],
        octaves=[octave("vocal", 0.0, -2)],
    )
    write_corrections(song, SOUND)
    changed = written_files(song)

    choose(song)
    write_corrections(song, SOUND)

    assert changed != before
    assert written_files(song) == before


def test_a_choice_that_no_longer_fits_is_left_out(song):
    write_corrections(song, SOUND)
    before = written_files(song)
    choices = {
        "octaves": [{"line": "vocal", "start": 5.0, "octaves": 1}],
        "chords": [
            {"bar": 99, "at": 0, "chord": "C:maj"},
            {"bar": 1, "at": 1, "chord": "C:maj"},
            {"bar": 1, "at": 16, "chord": "C:maj"},
        ],
        "key": None,
    }
    (song / CHOICES).write_text(json.dumps(choices))

    write_corrections(song, SOUND)

    files = written_files(song)
    report = song.joinpath("corrections.json").relative_to(song)
    assert {k: v for k, v in files.items() if k != report} == {
        k: v for k, v in before.items() if k != report
    }


def test_the_last_bar_can_be_changed_when_the_recording_ends_before_it(song):
    chords = song / "model/notation/song_chords.txt"
    chords.write_text("0\t7\tEb:maj\n7\t18\tC:min")
    choose(song, chords=[chord(10, 0, "Gm"), chord(10, 8, "Fm")])

    write_corrections(song, SOUND)

    changed = read_song(song)[0].chords[-2:]
    assert [(c.start, c.end, c.root) for c in changed] == [(144, 152, 7), (152, 160, 5)]
    write_lead_sheet(song, "Song")


def test_the_arranger_reads_the_changed_song(song):
    choose(song, chords=[chord(2, 8, "C/E")], key="C:minor")
    write_corrections(song, SOUND)

    arranged, keys, _ = read_song(song)

    changed = next(c for c in arranged.chords if c.start == 24)
    assert (changed.root, changed.bass, changed.tones, changed.end) == (0, 4, {0, 4, 7}, 32)
    assert [key.name for key in keys] == ["C minor"]


def test_settings_of_the_terminal_are_kept(song):
    write_corrections(song, SOUND, instrumental=-1, keys=[(1, "D:major"), (3, "E:minor")])

    assert settings_by_hand(song) == {
        "instrumental": -1,
        "keys": [(1, "D:major"), (3, "E:minor")],
    }
    before = written_files(song)
    write_corrections(song, SOUND, **settings_by_hand(song))
    assert written_files(song) == before


@pytest.mark.parametrize(
    "sent",
    [
        {"chords": [chord(0, 0, "C")]},
        {"chords": [chord(11, 0, "C")]},
        {"chords": [chord(1, 1, "C")]},
        {"chords": [chord(1, 16, "C")]},
        {"chords": [chord(1, -4, "C")]},
        {"octaves": [octave("vocal", 1.0, 0)]},
        {"octaves": [octave("drums", 0.0, 0)]},
        {"octaves": [octave("vocal", float("nan"), 0)]},
        {"octaves": [octave("vocal", 0.0, 2)]},
    ],
)
def test_a_change_at_a_wrong_place_is_refused(song, sent):
    with pytest.raises(ChoiceError, match="does not fit this song"):
        choose(song, **sent)


@pytest.mark.parametrize(
    "sent",
    [
        {"chords": None},
        {"chords": {}},
        {"chords": ["C"]},
        {"chords": [{"bar": 1, "at": 0}]},
        {"chords": [chord("1", 0, "C")]},
        {"chords": [chord(True, 0, "C")]},
        {"chords": [chord(1, 0.0, "C")]},
        {"chords": [chord(1, 0, 5)]},
        {"chords": [chord(1, 0, "C") | {"path": "x"}]},
        {"octaves": [octave("vocal", "0", 0)]},
        {"octaves": [octave([], 0.0, 0)]},
        {"key": "H:major"},
        {"key": []},
        {"more": 1},
    ],
)
def test_a_wrong_field_is_refused(song, sent):
    with pytest.raises(ChoiceError, match="could not be read"):
        choose(song, **sent)


def test_an_unknown_chord_changes_nothing(song):
    before = choose(song, chords=[chord(1, 0, "Cm")])

    with pytest.raises(ChordNameError):
        choose(song, chords=[chord(1, 0, "Fm"), chord(2, 0, "H7")])

    assert read_choices(song) == before
