import json

import numpy as np
import pretty_midi
import pytest

from fingerstyle_transcriber.corrections import (
    Phrase,
    correct_keys,
    decide_octaves,
    is_sure,
    octave_evidence,
    parse_keys,
    shift_melody,
    write_corrections,
)
from fingerstyle_transcriber.tools import SAMPLE_RATE

MAJOR_CHORDS = {"B": ["B:maj", "E:maj", "F#:maj", "C#:min"], "A": ["A:maj", "D:maj", "E:maj"]}
MAJOR_SCALES = {"B": [59, 61, 63, 64, 66, 68, 70], "A": [57, 59, 61, 62, 64, 66, 68]}


def tone(notes, partials=(1, 0.6, 0.4, 0.3, 0.2, 0.1)):
    samples = np.zeros(int((notes[-1][1] + 1) * SAMPLE_RATE), dtype=np.float32)
    for start, end, pitch in notes:
        frequency = pretty_midi.note_number_to_hz(pitch)
        times = np.arange(int((end - start) * SAMPLE_RATE)) / SAMPLE_RATE
        first = int(start * SAMPLE_RATE)
        for number, level in enumerate(partials, 1):
            wave = level * np.sin(2 * np.pi * number * frequency * times)
            samples[first : first + len(times)] += wave.astype(np.float32)
    return samples


def scale(start, count, lowest=60):
    steps = [0, 4, 7, 2, 5, 9, 11]
    return [(start + i * 0.4, start + i * 0.4 + 0.35, lowest + steps[i % 7]) for i in range(count)]


def music(key, start, end):
    chords = MAJOR_CHORDS[key]
    pitches = MAJOR_SCALES[key]
    times = np.arange(start, end, 2.0)
    return (
        [(t, t + 2, chords[i % len(chords)]) for i, t in enumerate(times)],
        [(t, t + 2, pitches[i % 7]) for i, t in enumerate(times)],
    )


def test_evidence_tells_a_line_written_an_octave_high():
    sounding = scale(0.5, 12)
    samples = tone(sounding)

    written_high = octave_evidence(samples, shift_melody(sounding, 1))

    assert (written_high > 0).mean() > 0.9
    assert (octave_evidence(samples, sounding) > 0).mean() < 0.1


def test_a_clear_phrase_gets_its_own_octave_and_a_short_one_follows_the_line():
    notes = scale(0, 6) + scale(10, 6) + scale(20, 2)
    evidence = np.array([5.0] * 6 + [-5.0] * 6 + [5.0] * 2)

    phrases = decide_octaves(notes, evidence)

    assert [(phrase.count, phrase.octaves) for phrase in phrases] == [(6, -1), (8, 0)]
    assert phrases[0].agreement == 1


def test_undecided_evidence_keeps_the_written_octave():
    phrases = decide_octaves(scale(0, 6), np.array([1.0, -1.0] * 3))

    assert phrases == [Phrase(0, pytest.approx(2.35), 6, 0, 0.5)]
    assert not is_sure(phrases[0], "instrumental")


def test_key_is_corrected_where_chords_and_melody_contradict_it():
    parts = [music(key, start, start + 20) for key, start in (("B", 0), ("A", 20), ("B", 40))]
    chords = [row for part, _ in parts for row in part]
    melody = [row for _, part in parts for row in part]
    sections = [(0, 20, "verse"), (20, 40, "chorus"), (40, 60, "verse")]

    keys, changes = correct_keys(
        [(0, 20, "B:major"), (20, 60, "A:major")], sections, chords, melody
    )

    assert keys == [(0, 20, "B:major"), (20, 40, "A:major"), (40, 60, "B:major")]
    assert [(change["start"], change["was"], change["now"]) for change in changes] == [
        (40, "A:major", "B:major")
    ]


def test_key_is_kept_when_only_the_chords_disagree():
    chords, _ = music("B", 0, 20)
    _, melody = music("A", 0, 20)

    keys, changes = correct_keys([(0, 20, "A:major")], [(0, 20, "verse")], chords, melody)

    assert keys == [(0, 20, "A:major")]
    assert changes == []


def test_key_of_a_closely_related_passage_is_kept():
    chords = [(0, 10, "D:maj"), (10, 20, "G:maj")]
    melody = [(t, t + 1, pitch) for t, pitch in enumerate([62, 66, 69, 67, 71, 74, 62, 66] * 2)]

    keys, _ = correct_keys([(0, 20, "A:major")], [(0, 20, "verse")], chords, melody)

    assert keys == [(0, 20, "A:major")]


def test_keys_are_read_from_bars():
    assert parse_keys("1=B,18=F#m,30=Bb") == [(1, "B:major"), (18, "F#:minor"), (30, "Bb:major")]


@pytest.mark.parametrize("text", ["B", "2=B", "1=H", "1=B,9=A,5=C", "0=A", "1=B major"])
def test_wrong_keys_are_refused(text):
    with pytest.raises(ValueError, match="1=B,18=F#m"):
        parse_keys(text)


@pytest.fixture
def model_folder(tmp_path):
    model = tmp_path / "model"
    (model / "notation").mkdir(parents=True)

    def write(name, rows):
        text = "\n".join("\t".join(map(str, row)) for row in rows)
        (model / name).write_text(text, encoding="utf-8")

    write("notation/song_beats.txt", [(i / 2, i % 4 + 1, 4, 4) for i in range(41)])
    write("notation/song_keys.txt", [(0, 20, "A:major")])
    write("notation/song_structures.txt", [(0, 20, "verse")])
    write("notation/song_chords.txt", music("A", 0, 20)[0])
    write("melody_vocal.lab", [(0, 1, 81), (1, 2, 83)])
    write("melody_instrumental.lab", scale(10, 12, 72))

    midi = pretty_midi.PrettyMIDI()
    for name, pitch in (("Vocal", 81), ("Ins", 72), ("Chords", 57)):
        track = pretty_midi.Instrument(0, name=name)
        track.notes = [pretty_midi.Note(90, pitch, 10, 11)]
        midi.instruments.append(track)
    midi.write(str(model / "transcription.mid"))
    return tmp_path


def pitches(path):
    return [int(line.split("\t")[2]) for line in path.read_text().splitlines()]


def test_corrected_files_agree_and_the_model_output_is_kept(model_folder):
    before = {p: p.read_bytes() for p in (model_folder / "model").rglob("*") if p.is_file()}

    report = write_corrections(model_folder, tone(scale(10, 12, 60)))

    assert pitches(model_folder / "melody_vocal.lab") == [69, 71]
    assert pitches(model_folder / "melody_instrumental.lab")[:2] == [60, 64]
    midi = pretty_midi.PrettyMIDI(str(model_folder / "transcription.mid"))
    assert {track.name: track.notes[0].pitch for track in midi.instruments} == {
        "Vocal": 69,
        "Ins": 60,
        "Chords": 57,
    }
    assert report["instrumental"]["phrases"][0]["octaves"] == -1
    assert json.loads((model_folder / "corrections.json").read_text()) == report
    assert all(path.read_bytes() == content for path, content in before.items())


def test_choices_by_hand_win(model_folder):
    report = write_corrections(
        model_folder, None, vocal=0, instrumental=1, keys=[(1, "D:major"), (3, "E:minor")]
    )

    assert pitches(model_folder / "melody_vocal.lab") == [81, 83]
    assert pitches(model_folder / "melody_instrumental.lab")[0] == 84
    assert (model_folder / "notation/song_keys.txt").read_text().splitlines() == [
        "0.0\t4.0\tD:major",
        "4.0\t20.0\tE:minor",
    ]
    assert report["keys"]["source"] == "set by hand"


def test_a_key_after_the_last_bar_is_refused(model_folder):
    with pytest.raises(ValueError, match="10 bars"):
        write_corrections(model_folder, None, 0, 0, [(1, "D:major"), (30, "E:minor")])


def test_a_missing_key_has_to_be_set_by_hand(model_folder):
    (model_folder / "model/notation/song_keys.txt").write_text("")

    with pytest.raises(ValueError, match="--keys 1=C"):
        write_corrections(model_folder, None, 0, 0)

    report = write_corrections(model_folder, None, 0, 0, [(1, "C:major")])
    assert report["keys"]["keys"] == [[0.0, 20.0, "C:major"]]
