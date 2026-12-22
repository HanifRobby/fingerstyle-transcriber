import pytest

from fingerstyle_transcriber.lead_sheet import (
    BeatGrid,
    build_part,
    merge_melodies,
    rest_gaps,
    spell,
    write_lead_sheet,
)


@pytest.fixture
def transcription(tmp_path):
    def write(name, rows):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("\n".join("\t".join(map(str, row)) for row in rows), encoding="utf-8")

    beat_positions = [4, 1, 2, 3, 4, 1, 2, 3, 4, 1, 2, 1]
    write("notation/song_beats.txt", [(i / 2, p, 4, 4) for i, p in enumerate(beat_positions)])
    write("notation/song_keys.txt", [(0, 2.5, "B:major"), (2.5, 5.5, "Eb:major")])
    write("notation/song_structures.txt", [(0, 5.5, "verse")])
    write("notation/song_chords.txt", [(0.5, 2.5, "B:maj/3"), (2.5, 5.5, "F#:sus4(b7)")])
    write("melody_vocal.lab", [(0, 0.5, 71), (2.25, 2.75, 70)])
    write("melody_instrumental.lab", [])
    return tmp_path


def test_bars_follow_downbeats_and_are_full(transcription):
    measures = list(build_part(transcription).getElementsByClass("Measure"))

    assert [m.timeSignature.ratioString for m in measures if m.timeSignature] == ["4/4", "2/4"]
    assert [m.barDuration.quarterLength for m in measures] == [4, 4, 4, 2]
    for measure in measures:
        assert sum(n.quarterLength for n in measure.notesAndRests) == (
            measure.barDuration.quarterLength
        )


def test_keys_and_chords_are_kept(transcription):
    elements = build_part(transcription).recurse()
    chords = list(elements.getElementsByClass("ChordSymbol"))

    assert [k.sharps for k in elements.getElementsByClass("KeySignature")] == [5, -3]
    assert chords[0].bass().name == "D#"
    assert chords[1].chordKind == "suspended-fourth-seventh"


def test_note_is_tied_across_the_barline(transcription):
    notes = [n for n in build_part(transcription).recurse().notes if n.quarterLength]

    assert [n.pitch.midi for n in notes] == [71, 70, 70]
    assert notes[1].tie.type == "start"


def test_accidentals_covered_by_the_key_are_hidden(transcription):
    path = write_lead_sheet(transcription, "test")

    assert path.read_text(encoding="utf-8").count("<accidental") == 0


def test_musicxml_is_written(transcription):
    assert write_lead_sheet(transcription, "test").stat().st_size > 0


def test_instrumental_fills_only_bars_without_vocals():
    vocal = [(0, 9, 60), (4, 6, 62)]
    instrumental = [(0, 2, 70), (16, 18, 71)]

    merged = merge_melodies(vocal, instrumental, lambda step: step // 16)

    assert merged == [(0, 4, 60), (4, 6, 62), (16, 18, 71)]


@pytest.mark.parametrize(
    ("midi", "sharps", "name"),
    [(64, 5, "E"), (64, -3, "E"), (70, 5, "A#"), (70, -3, "B-")],
)
def test_notes_are_spelled_for_the_key(midi, sharps, name):
    assert spell(midi, sharps).name == name


@pytest.mark.parametrize("first_positions", [[3, 4], [1, 2]])
def test_short_first_bar_is_padded_to_the_meter(first_positions):
    positions = [*first_positions, 1, 2, 3, 4, 1]

    grid = BeatGrid([[i / 2, position, 4, 4] for i, position in enumerate(positions)])

    assert grid.meters == ["4/4", "4/4"]
    assert grid.beat_offsets[0] == 2


def test_rests_split_at_barlines():
    assert rest_gaps([(1, 2)], [0, 4, 8]) == [(0, 1), (2, 4), (4, 8)]


def test_a_leading_fragment_in_another_meter_is_dropped():
    rows = [[0.01, 1, 1, 8], *([0.4 + i / 2, i % 4 + 1, 4, 4] for i in range(9))]

    grid = BeatGrid(rows)

    assert grid.meters == ["4/4", "4/4"]
    assert grid.times[0] == 0.4
