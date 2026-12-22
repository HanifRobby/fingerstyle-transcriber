import pytest

from fingerstyle_transcriber.arrange import check_meter, pickup_start, read_song
from fingerstyle_transcriber.arrangement import (
    NO_CHORD,
    ArrangerSettings,
    Chord,
    MelodyNote,
    Song,
    arrange,
    blocked_events,
)
from fingerstyle_transcriber.fretboard import Guitar
from fingerstyle_transcriber.notation import Key


@pytest.fixture
def transcription(tmp_path):
    def write(name, rows):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("\n".join("\t".join(map(str, row)) for row in rows), encoding="utf-8")

    beats = [1, 2, *[1, 2, 3, 4] * 2, 1]
    write("notation/song_beats.txt", [(i / 2, beat, 4, 4) for i, beat in enumerate(beats)])
    write("notation/song_keys.txt", [(0, 3, "D:major"), (3, 5, "Bb:major")])
    write("notation/song_structures.txt", [(0, 3, "intro"), (3, 5, "verse")])
    write("notation/song_chords.txt", [(0, 1, "N"), (1, 3, "D:maj/3"), (3, 5, "Bb:maj")])
    write("melody_vocal.lab", [(0.5, 1, 62), (2.75, 3, 65)])
    write("melody_instrumental.lab", [(1, 1.5, 74), (2.5, 3, 77), (3, 4, 70)])
    return tmp_path


def test_whole_song_starts_with_a_full_first_bar(transcription):
    song, keys, sections = read_song(transcription)

    assert (song.first_bar, song.end) == (1, 48)
    assert [(c.start, c.end, c.kind, c.bass) for c in song.chords] == [
        (0, 16, NO_CHORD, 0),
        (16, 32, "maj", 6),
        (32, 48, "maj", 10),
    ]
    assert keys == (Key(0, 2, "major"), Key(32, 10, "major"))
    assert sections == ((0, "Intro"), (32, "Verse"))


def test_instrumental_fills_the_beats_without_vocals(transcription):
    song, _, _ = read_song(transcription)

    assert [(n.start, n.pitch) for n in song.melody] == [(12, 62), (16, 74), (30, 65), (32, 70)]


def test_a_range_of_bars_keeps_its_numbers_and_pickup(transcription):
    song, keys, sections = read_song(transcription, 3, 3)

    assert (song.first_bar, song.end) == (3, 16)
    assert [(n.start, n.pitch) for n in song.melody] == [(-2, 65), (0, 70)]
    assert keys == (Key(0, 10, "major"),)
    assert sections == ((0, "Verse"),)


def test_bars_outside_the_song_are_refused(transcription):
    with pytest.raises(ValueError, match="3 bars"):
        read_song(transcription, 2, 4)


def test_pickup_joins_the_first_bar():
    detached = [MelodyNote(-4, -3, 60), MelodyNote(-2, -1, 60), MelodyNote(-1, 0, 62)]

    assert pickup_start(detached) == -2
    assert pickup_start([MelodyNote(0, 4, 60)]) == 0


def test_unsupported_meters_name_the_bars_and_a_way_out():
    with pytest.raises(ValueError, match="bar 81 in 3/8.*--bars 1-80"):
        check_meter(["4/4"] * 80 + ["3/8"] + ["4/4"] * 39, 1)
    with pytest.raises(ValueError, match="6/8"):
        check_meter(["6/8"] * 4, 1)
    check_meter(["3/4"] * 4, 1)


def test_the_moment_without_a_fingering_is_found():
    melody = (MelodyNote(0, 4, 64), MelodyNote(4, 8, 90))
    chord = Chord(0, 16, 0, "maj", frozenset((0, 4, 7)), 0)
    song = Song(melody, (chord,), 16, 90)

    assert [event.step for event in blocked_events(song, Guitar(), ArrangerSettings())] == [4, 6]


def test_the_last_chord_lasts_until_the_end_of_the_last_bar(transcription):
    chords = transcription / "notation/song_chords.txt"
    chords.write_text("0\t1\tN\n1\t3\tD:maj\n3\t4.2\tBb:maj", encoding="utf-8")

    song, _, _ = read_song(transcription)

    assert song.chords[-1].end == song.end
    assert arrange(song, Guitar(), ArrangerSettings()) is not None
