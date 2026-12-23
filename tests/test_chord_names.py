import pytest

from fingerstyle_transcriber.chord_names import (
    KEYS,
    ChordNameError,
    chord_name,
    chord_pitches,
    fitting_chords,
    key_name,
    parse_chord,
    read_key,
    respell,
)
from fingerstyle_transcriber.lead_sheet import BASS_INTERVALS, CHORD_KINDS, chord_symbol


@pytest.mark.parametrize(
    ("written", "label"),
    [
        ("Bb7", "Bb:7"),
        ("B♭7", "Bb:7"),
        ("bb7", "Bb:7"),
        ("b7", "B:7"),
        ("ebm7", "Eb:min7"),
        ("EbMin7", "Eb:min7"),
        ("D#-7", "Eb:min7"),
        ("F#m7b5", "F#:hdim7"),
        ("F♯m7(♭5)", "F#:hdim7"),
        ("F#ø", "F#:hdim7"),
        ("F#ø7", "F#:hdim7"),
        ("Gsus4", "G:sus4"),
        ("Gsus", "G:sus4"),
        ("G7sus4", "G:sus4(b7)"),
        ("Gsus2", "G:sus2"),
        ("C", "C:maj"),
        ("CM", "C:maj"),
        ("Cmaj", "C:maj"),
        ("Cm", "C:min"),
        ("Cmin", "C:min"),
        ("C-", "C:min"),
        ("CM7", "C:maj7"),
        ("Cmaj7", "C:maj7"),
        ("CΔ", "C:maj7"),
        ("Cm(maj7)", "C:minmaj7"),
        ("CmM7", "C:minmaj7"),
        ("Cdim", "C:dim"),
        ("C°", "C:dim"),
        ("C°7", "C:dim7"),
        ("Cdim7", "C:dim7"),
        ("C+", "C:aug"),
        ("Caug", "C:aug"),
        ("C6", "C:maj6"),
        ("Cm6", "C:min6"),
        ("C/E", "C:maj/3"),
        ("G / b", "G:maj/3"),
        ("Am/F#", "A:min/6"),
        ("C/C", "C:maj"),
        ("Cb", "B:maj"),
        ("N.C.", "N"),
        ("nc", "N"),
    ],
)
def test_the_usual_ways_to_write_a_chord_are_read(written, label):
    assert parse_chord(written) == label


@pytest.mark.parametrize("written", ["", "H", "C9", "C6/9", "Cfoo", "C/H", "C/", "<b>", "C" * 99])
def test_an_unknown_chord_is_refused(written):
    with pytest.raises(ChordNameError, match="Write it like Bb7, F#m7, Gsus4 or C/E"):
        parse_chord(written)


@pytest.mark.parametrize(
    ("label", "key", "name"),
    [
        ("D#:maj", "Eb:major", "E♭"),
        ("F:min7", "Eb:major", "Fm7"),
        ("A#:7", "Eb:major", "B♭7"),
        ("G:maj/3", "G:major", "G/B"),
        ("Bb:maj", "C:major", "B♭"),
        ("Gb:hdim7", "C:major", "F♯m7♭5"),
        ("Eb:min", "B:major", "D♯m"),
        ("Ab:dim", "A:minor", "G♯dim"),
        ("D:maj/3", "D:minor", "D/F♯"),
        ("C:sus4(b7)", "F:major", "C7sus4"),
        ("N", "C:major", "N.C."),
    ],
)
def test_a_chord_is_spelled_like_its_key(label, key, name):
    assert chord_name(label, read_key(key)) == name
    assert chord_name(respell(label, read_key(key)), read_key(key)) == name


def test_every_name_of_the_program_can_be_typed_and_written():
    for key in KEYS:
        for kind in CHORD_KINDS:
            for degree in ("", *(f"/{degree}" for degree in BASS_INTERVALS)):
                label = f"F#:{kind}{degree}"

                assert parse_chord(chord_name(label, read_key(key))) == label
                assert chord_symbol(respell(label, read_key(key))).bass().pitchClass == (
                    chord_pitches(label)[0] % 12
                )


def test_the_pitches_are_a_bass_and_three_or_four_notes_above_it():
    assert chord_pitches("Eb:maj") == [51, 58, 63, 67]
    assert chord_pitches("C:maj/3") == [52, 60, 64, 67]
    assert chord_pitches("Bb:7") == [46, 58, 62, 65, 68]
    assert chord_pitches("N") == []


def test_the_chords_that_fit_a_key():
    names = {
        key: [chord_name(label, read_key(key)) for label in fitting_chords(read_key(key))]
        for key in ("Eb:major", "A:minor")
    }

    assert names == {
        "Eb:major": ["E♭", "Fm", "Gm", "A♭", "B♭", "Cm"],
        "A:minor": ["Am", "C", "Dm", "Em", "F", "G", "E"],
    }


def test_there_are_24_keys():
    assert len({(read_key(key).root, read_key(key).mode) for key in KEYS}) == 24
    assert key_name("Eb:major") == "E♭ major"
