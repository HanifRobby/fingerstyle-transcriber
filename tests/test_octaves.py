import pytest

from fingerstyle_transcriber.arrangement import Chord, MelodyNote, Song
from fingerstyle_transcriber.octaves import (
    LINES,
    find_phrases,
    lowerings,
    moved_phrases,
    until_narrowest,
)

SILENCE = 16


def make_song(*phrases):
    melody, step = [], 0
    for line, *pitches in phrases:
        melody += [
            MelodyNote(step + 4 * i, step + 4 * i + 4, p, line) for i, p in enumerate(pitches)
        ]
        step = melody[-1].end + SILENCE
    end = -(-step // 16) * 16
    chord = Chord(0, end, 0, "maj", frozenset((0, 4, 7)), 0)
    return Song(tuple(melody), (chord,), end, 90)


def pitches(song):
    return [note.pitch for note in song.melody]


def test_a_silence_ends_an_instrumental_phrase_but_the_vocal_line_is_one():
    song = make_song(
        ("vocal", 60, 62), ("instrumental", 70, 72), ("vocal", 64), ("instrumental", 74)
    )

    instrumental = find_phrases(song, "instrumental")

    assert [[note.pitch for note in phrase] for phrase in instrumental] == [[70, 72], [74]]
    assert [[note.pitch for note in phrase] for phrase in find_phrases(song, "vocal")] == [
        [60, 62, 64]
    ]


def test_the_highest_phrases_move_first_and_as_a_whole():
    song = make_song(
        ("vocal", 60, 72), ("instrumental", 72, 84), ("instrumental", 80, 90), ("instrumental", 70)
    )

    ((first, second, *_),) = lowerings(song, LINES)

    assert pitches(first) == [60, 72, 72, 84, 68, 78, 70]
    assert pitches(second) == [60, 72, 60, 72, 68, 78, 70]


def test_a_refused_song_is_lowered_until_the_melody_is_narrowest():
    song = make_song(("vocal", 55, 72), ("instrumental", 74, 90), ("instrumental", 56, 74))
    ((*steps, last),) = lowerings(song, LINES)

    assert pitches(last) == [55, 72, 50, 66, 44, 62]
    assert [pitches(step) for step in until_narrowest([*steps, last])] == [[55, 72, 62, 78, 56, 74]]


def test_equal_phrases_move_together():
    song = make_song(("instrumental", 80, 88), ("vocal", 60, 72), ("instrumental", 80, 88))

    ((lowered, *_),) = lowerings(song, LINES)

    assert pitches(lowered) == [68, 76, 60, 72, 68, 76]


def test_the_vocal_line_moves_last_and_as_a_whole():
    song = make_song(("vocal", 70, 86), ("instrumental", 50, 72), ("vocal", 72, 74))

    ((lowered,),) = lowerings(song, LINES)

    assert pitches(lowered) == [58, 74, 50, 72, 60, 62]


@pytest.mark.parametrize("by_hand", LINES)
def test_a_line_set_by_hand_does_not_move(by_hand):
    song = make_song(("vocal", 60, 72), ("instrumental", 78, 90))
    if by_hand == "vocal":
        song = make_song(("vocal", 78, 90), ("instrumental", 60, 72))

    assert lowerings(song, LINES) != []
    assert lowerings(song, [line for line in LINES if line != by_hand]) == []


def test_a_song_without_vocals_can_move_as_a_whole():
    song = make_song(("instrumental", 84, 96))

    ((lowered,),) = lowerings(song, LINES)

    assert pitches(lowered) == [72, 84]


def test_moved_phrases_name_the_line_the_notes_and_the_octaves():
    song = make_song(("vocal", 50, 64), ("instrumental", 80, 88), ("instrumental", 60))
    ((*_, lowered),) = lowerings(song, LINES)

    ((line, phrase, octaves),) = moved_phrases(song, lowered)

    assert (line, [note.pitch for note in phrase], octaves) == ("instrumental", [80, 88], -2)
