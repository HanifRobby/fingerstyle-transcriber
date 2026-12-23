from dataclasses import replace

import pytest

from fingerstyle_transcriber.arrangement import (
    BASS,
    HIT,
    INNER,
    MELODY,
    NO_CHORD,
    ArrangerSettings,
    Chord,
    GuitarNote,
    MelodyNote,
    Song,
    arrange,
    count_hits,
    hits_on_hand_shifts,
    plan_events,
    repeated_events,
    with_hits,
    without_empty_end,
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


def test_a_melody_note_on_the_lowest_bass_carries_the_bass():
    melody = (MelodyNote(0, 8, 64), MelodyNote(8, 12, 48), MelodyNote(12, 16, 52))
    arrangement = arrange(Song(melody, (major(0, 16, 0),), 16, 90), Guitar(), SETTINGS)

    assert missing_melody(arrangement) == []
    assert find_violations(arrangement, SETTINGS.limits) == []
    assert [n.start for n in arrangement.notes if n.role == BASS] == [0]
    assert [n.pitch for n in arrangement.notes if n.start <= 8 < n.end] == [48]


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
    numbers = measure(arrangement, [], -2, 32)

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

    assert len(arrangement.shortened) > 0
    assert missing_melody(arrangement) == []
    assert find_violations(arrangement, SETTINGS.limits) == []


def test_section_measurements_add_up_to_the_whole(arrangement):
    whole = measure(arrangement, [("rule", 20)], -2, 32)
    parts = [measure(arrangement, [("rule", 20)], *span) for span in ((-2, 16), (16, 32))]

    assert [part["rule_violations"] for part in parts] == [0, 1]
    assert [part["bars"] for part in parts] == [[1, 1], [2, 2]]
    for name in ("melody_notes", "bass_notes", "position_shifts_per_bar", "chord_tone_coverage"):
        assert parts[0][name] + parts[1][name] == whole[name]


def test_a_bar_without_a_chord_has_only_melody(song):
    silent = Chord(-4, 16, 0, NO_CHORD, frozenset(), 0)
    arrangement = arrange(replace(song, chords=(silent, *song.chords[2:])), Guitar(), SETTINGS)
    opening = [note for note in arrangement.notes if note.start < 16]

    assert {note.role for note in opening} == {MELODY}
    assert missing_melody(arrangement) == []


def test_a_bar_without_melody_keeps_moving(song):
    longer = replace(song, chords=(*song.chords, major(32, 64, 0)), end=64)
    onsets = {note.start for note in arrange(longer, Guitar(), SETTINGS).notes}

    assert set(range(32, 48, 2)) <= onsets


def test_a_last_bar_without_melody_is_one_ringing_chord(song):
    longer = replace(song, chords=(*song.chords, major(32, 48, 0)), end=48)
    closing = [n for n in arrange(longer, Guitar(), SETTINGS).notes if n.start >= 32]

    assert {(note.start, note.end) for note in closing} == {(32, 48)}
    assert len(closing) >= 3


def test_empty_bars_at_the_end_are_dropped():
    silence = Chord(16, 64, 0, NO_CHORD, frozenset(), 0)
    song = Song((MelodyNote(0, 8, 64),), (major(0, 16, 0), silence), 64, 90)
    arrangement = arrange(song, Guitar(), SETTINGS)

    trimmed = without_empty_end(arrangement)

    assert trimmed.notes == arrangement.notes
    assert trimmed.song.bar_edges == (0, 16)
    assert [chord.end for chord in trimmed.song.chords] == [16]


def test_repeated_bars_get_the_same_grips():
    verse = [(0, 4, 67), (4, 8, 64), (8, 14, 72), (16, 20, 71), (20, 32, 67)]
    middle = [(32, 40, 76), (40, 48, 74)]
    melody = [*verse, *middle, *((a + 48, b + 48, p) for a, b, p in verse)]
    roots = (0, 7, 5, 0, 7)
    chords = tuple(major(i * 16, i * 16 + 16, root) for i, root in enumerate(roots))
    song = Song(tuple(MelodyNote(*note) for note in melody), chords, 80, 76)
    hands = dict(arrange(song, Guitar(), SETTINGS).hands)

    assert [hands[step] for step in hands if step < 32] == [
        hands[step] for step in hands if step >= 48
    ]


def test_only_bars_with_equal_chords_and_melody_are_repeats():
    chords = (major(0, 16, 0), major(16, 32, 7), major(32, 48, 0), major(48, 64, 0))
    melody = tuple(MelodyNote(*n) for n in [(0, 4, 67), (16, 20, 67), (32, 36, 67), (48, 52, 69)])
    song = Song(melody, chords, 64, 76)
    events = plan_events(song, SETTINGS)
    pairs = [(events[a].step, events[b].step) for a, b in repeated_events(events, song)]

    assert pairs == [(step, step + 32) for step in range(0, 16, 2)]


def test_fills_may_rise_above_a_low_melody_that_has_stopped():
    chord = major(0, 16, 9)
    song = Song((MelodyNote(0, 4, 52), MelodyNote(14, 16, 52)), (chord,), 16, 76)
    arrangement = arrange(song, Guitar(), SETTINGS)
    onsets = {note.start for note in arrangement.notes}

    assert {4, 6, 8, 10, 12} <= onsets
    assert find_violations(arrangement, SETTINGS.limits) == []


def test_hits_stop_the_low_strings_and_change_no_onset(song, arrangement):
    notes = (
        GuitarNote(0, 16, 1, 3, 3, 48, BASS),
        GuitarNote(0, 16, 4, 1, 1, 60, INNER),
        GuitarNote(0, 16, 5, 0, 0, 64, MELODY),
        GuitarNote(12, 16, 2, 2, 2, 52, INNER),
    )
    played = replace(arrangement, song=replace(song, hits=(4, 12, 40)), notes=notes)

    hit = with_hits(played)

    assert [(n.start, n.end, n.string) for n in hit.notes if n.role == HIT] == [(4, 6, 1)]
    assert [n.end for n in hit.notes if n.role != HIT] == [4, 16, 16, 16]
    assert [replace(n, end=0) for n in hit.notes if n.role != HIT] == [
        replace(n, end=0) for n in notes
    ]


def test_a_hit_leaves_a_melody_on_a_low_string_ringing(song, arrangement):
    notes = (GuitarNote(0, 8, 1, 3, 3, 48, MELODY),)
    played = replace(arrangement, song=replace(song, hits=(4,)), notes=notes)

    hit = with_hits(played)

    assert hit.notes[0] == notes[0]
    assert hit.notes[1].string == 0


@pytest.mark.parametrize(("bars", "hits"), [(16, 2), (17, 0)])
def test_fewer_than_one_hit_per_eight_bars_are_left_out(song, arrangement, bars, hits):
    notes = (GuitarNote(0, 16, 1, 3, 3, 48, BASS),)
    longer = replace(song, hits=(4, 12), end=16 * bars, bars=())
    played = replace(arrangement, song=longer, notes=notes)

    assert count_hits(with_hits(played)) == hits
    assert hits or with_hits(played) == played


def test_hits_on_a_hand_shift_are_counted(song, arrangement):
    before, after = (replace(arrangement.hands[0][1], position=p) for p in (1, 5))
    played = replace(
        arrangement, song=replace(song, hits=(4, 12)), notes=(), hands=((0, before), (4, after))
    )

    assert hits_on_hand_shifts(with_hits(played)) == 1
