import pytest

from fingerstyle_transcriber.fretboard import (
    DROP_D_TUNING,
    Guitar,
    PlayabilityLimits,
    fingerings,
    shape_kind,
)


def test_capo_and_tuning_raise_or_lower_the_pitch():
    assert Guitar(capo=2).pitch(0, 3) == 45
    assert Guitar(DROP_D_TUNING).pitch(0, 0) == 38


@pytest.mark.parametrize(
    ("frets", "capo", "fits"),
    [
        ([1, 4], 0, True),
        ([1, 5], 0, False),
        ([5, 9], 0, True),
        ([5, 10], 0, False),
        ([3, 7], 2, True),
        ([19], 0, True),
        ([17], 3, False),
        ([], 7, True),
    ],
)
def test_span_and_last_fret(frets, capo, fits):
    assert PlayabilityLimits().fits_span(frets, capo) is fits


def test_longer_gaps_allow_larger_shifts():
    limits = PlayabilityLimits()

    assert limits.largest_shift(0.05) == 0
    assert limits.largest_shift(60 / 167 / 2) == 1
    assert limits.largest_shift(0.2) == 1
    assert limits.largest_shift(0.79) == 8


def test_open_strings_need_no_finger():
    assert fingerings((0, -1, 0, 0, -1, -1)) == [((0, 0, 0, 0, 0, 0), None)]


def test_full_barre_uses_one_finger_for_all_its_strings():
    assert ((1, 3, 4, 2, 1, 1), 1) in fingerings((1, 3, 3, 2, 1, 1))


def test_five_fretted_notes_without_a_barre_are_impossible():
    assert fingerings((1, 2, 3, 2, 3, -1)) == []


def test_barre_cannot_cross_an_open_string():
    assert all(fingers.count(1) < 2 for fingers, _ in fingerings((2, -1, 0, 2, -1, -1)))


def test_partial_chords_are_recognized():
    assert shape_kind(((0, 3), (3, 0), (4, 0))) == "open"
    assert shape_kind(((0, 5), (3, 6), (4, 5))) == "barre"
    assert shape_kind(((0, 3), (1, 0), (3, 4))) == "unfamiliar"
