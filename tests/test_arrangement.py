from dataclasses import replace

import pytest

from fingerstyle_transcriber.arrangement import (
    BASS,
    INNER,
    MELODY,
    ArrangerSettings,
    Chord,
    MelodyNote,
    Song,
    arrange,
    plan_events,
)
from fingerstyle_transcriber.fretboard import DROP_D_TUNING, Guitar
from fingerstyle_transcriber.playability import find_violations, measure, missing_melody

SETTINGS = ArrangerSettings()


def major(start, end, root, bass=None):
    tones = frozenset((root + interval) % 12 for interval in (0, 4, 7))
    return Chord(start, end, root, "maj", tones, root if bass is None else bass)


@pytest.fixture
def song():
    pitches = [(-2, 0, 67), (0, 4, 72), (4, 6, 71), (6, 7, 69), (7, 8, 67), (8, 14, 64)]
    pitches += [(16, 18, 65), (18, 22, 69), (24, 28, 67), (28, 32, 62)]
    chords = (major(-4, 8, 0), major(8, 16, 0, 4), major(16, 24, 5), major(24, 32, 7))
    return Song(tuple(MelodyNote(*note) for note in pitches), chords, 32, 76)


@pytest.fixture
def arrangement(song):
    return arrange(song, Guitar(), SETTINGS)


def broken_rules(arrangement, **changes):
    first = next(n for n in arrangement.notes if n.role == INNER)
    notes = tuple(replace(n, **changes) if n is first else n for n in arrangement.notes)
    return {rule for rule, _ in find_violations(replace(arrangement, notes=notes), SETTINGS.limits)}


def test_plan_puts_bass_on_changes_and_strong_beats(song):
    events = plan_events(song, SETTINGS)

    assert [e.step for e in events if e.bass_onset] == [0, 8, 16, 24]
    assert next(e for e in events if e.step == 0).inner_notes == 2
    assert next(e for e in events if e.step == 4).inner_notes == 0
    assert next(e for e in events if e.step == 14).inner_notes == 1
    assert next(e for e in events if e.step == -2).inner_notes == 0


@pytest.mark.parametrize("guitar", [Guitar(), Guitar(capo=3), Guitar(DROP_D_TUNING)])
def test_every_melody_note_is_kept_without_violations(song, guitar):
    arrangement = arrange(song, guitar, SETTINGS)

    assert missing_melody(arrangement) == []
    assert find_violations(arrangement, SETTINGS.limits) == []


def test_bass_follows_the_chord_and_its_inversion(arrangement):
    bass = [n.pitch % 12 for n in arrangement.notes if n.role == BASS]

    assert bass == [0, 4, 5, 7]


def test_fills_stay_below_the_last_melody_note(arrangement):
    melody = arrangement.song.melody

    for note in arrangement.notes:
        if note.role == INNER:
            assert note.pitch < [n for n in melody if n.start <= note.start][-1].pitch


def test_transposition_and_capo_keep_the_same_shapes(song):
    low = arrange(song, Guitar(), SETTINGS)
    high = arrange(song.transposed(1), Guitar(capo=1), SETTINGS)

    assert [n.pitch + 1 for n in low.notes if n.role == MELODY] == [
        n.pitch for n in high.notes if n.role == MELODY
    ]


def test_unreachable_melody_has_no_arrangement(song):
    assert arrange(song.transposed(36), Guitar(), SETTINGS) is None


@pytest.mark.parametrize(
    ("changes", "rule"),
    [
        ({"string": 5}, "two notes on one string"),
        ({"fret": 20}, "fret span or last fret"),
        ({"pitch": 90}, "melody is not the highest note"),
        ({"pitch": 41}, "pitch does not match string and fret"),
        ({"fret": 2, "finger": 0}, "one finger on two frets"),
    ],
)
def test_validator_reports_broken_rules(arrangement, changes, rule):
    assert rule in broken_rules(arrangement, **changes)


def test_validator_reports_fast_shifts(arrangement):
    step, grip = arrangement.hands[1]
    hands = (arrangement.hands[0], (step, replace(grip, position=15)), *arrangement.hands[2:])
    violations = find_violations(replace(arrangement, hands=hands), SETTINGS.limits)

    assert ("position shift is too fast", step) in violations


def test_validator_reports_too_many_plucked_strings_and_fingers(arrangement):
    base = next(n for n in arrangement.notes if n.role == INNER)
    crowd = tuple(
        replace(base, string=string, fret=string + 1, finger=string + 1) for string in range(5)
    )
    rules = {
        rule for rule, _ in find_violations(replace(arrangement, notes=crowd), SETTINGS.limits)
    }

    assert {"too many plucked strings", "too many fingers"} <= rules


def test_measurements_describe_the_arrangement(arrangement):
    numbers = measure(arrangement, SETTINGS.limits)

    assert numbers["melody_notes_kept"] == numbers["melody_notes"] == 10
    assert numbers["bass_notes_matching"] == numbers["bass_notes"] == 4
    assert numbers["rule_violations"] == 0
    assert len(numbers["position_shifts_per_bar"]) == 2
    assert len(numbers["hardest_moments"]) == 3


def test_validator_reports_a_ringing_note_that_is_not_held(arrangement):
    held = next(n for n in arrangement.notes if n.fret > 0 and n.end - n.start > 2)
    index, grip = next(
        (i, grip)
        for i, (step, grip) in enumerate(arrangement.hands)
        if held.start < step < held.end
    )
    frets = tuple(0 if s == held.string else fret for s, fret in enumerate(grip.frets))
    hands = list(arrangement.hands)
    hands[index] = (hands[index][0], replace(grip, frets=frets))
    violations = find_violations(replace(arrangement, hands=tuple(hands)), SETTINGS.limits)

    assert ("ringing note is not held", hands[index][0]) in violations


def test_notes_cut_by_a_far_melody_note_are_counted():
    chord = Chord(0, 16, 10, "maj", frozenset({10, 2, 5}), 10)
    melody = (MelodyNote(0, 4, 53), MelodyNote(8, 16, 82))
    arrangement = arrange(Song(melody, (chord,), 16, 60), Guitar(), SETTINGS)

    assert arrangement.shortened > 0
    assert missing_melody(arrangement) == []
    assert find_violations(arrangement, SETTINGS.limits) == []
