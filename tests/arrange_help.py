import numpy as np
import pretty_midi

from fingerstyle_transcriber.tools import SAMPLE_RATE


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


def write_irregular_song(folder):
    bars = [(4, 4), (3, 4), (7, 8), (4, 4)]
    beats, time = [], 0.0
    for count, unit in bars:
        for position in range(1, count + 1):
            beats.append((time, position, count, unit))
            time += 2 / unit
    beats.append((time, 1, 4, 4))
    files = {
        "notation/song_beats.txt": beats,
        "notation/song_keys.txt": [(0, 5.25, "C:major"), (5.25, 7.25, "G:major")],
        "notation/song_structures.txt": [(0, 5.25, "verse"), (5.25, 7.25, "chorus")],
        "notation/song_chords.txt": [(0, 5.25, "C:maj"), (5.25, 7.25, "G:maj")],
        "melody_vocal.lab": [(0, 1, 64), (2, 3, 67), (3.5, 4.5, 72), (5.25, 6, 71)],
        "melody_instrumental.lab": [],
    }
    (folder / "notation").mkdir()
    for name, rows in files.items():
        text = "\n".join("\t".join(map(str, row)) for row in rows)
        (folder / name).write_text(text, encoding="utf-8")


LOW_PART = [(10 + i / 2, 10.5 + i / 2, pitch) for i, pitch in enumerate((63, 65, 63, 65))]
HIGH_PART = [(14 + i / 2, 14.5 + i / 2, pitch) for i, pitch in enumerate((79, 77, 79, 77))]
SOUND = tone([*LOW_PART, *((a, b, pitch - 12) for a, b, pitch in HIGH_PART)])


def write_heard_song(folder):
    model = folder / "model"
    (model / "notation").mkdir(parents=True)

    def write(name, rows):
        text = "\n".join("\t".join(map(str, row)) for row in rows)
        (model / name).write_text(text, encoding="utf-8")

    write("notation/song_beats.txt", [(i / 2, i % 4 + 1, 4, 4) for i in range(41)])
    write("notation/song_keys.txt", [(0, 20, "Eb:major")])
    write("notation/song_structures.txt", [(0, 20, "verse")])
    chords = [(0, 2, "Eb:maj"), (2, 6, "Eb:maj"), (6, 7, "Bb:maj"), (7, 20, "C:min")]
    write("notation/song_chords.txt", chords)
    write("melody_vocal.lab", [(0, 1, 75), (1, 2, 77)])
    write("melody_instrumental.lab", [*LOW_PART, *HIGH_PART])

    midi = pretty_midi.PrettyMIDI()
    notes = {
        "Vocal": [(75, 0, 1)],
        "Ins": [(63, 10, 10.5), (79, 14, 14.5)],
        "Chords": [(p, a, b) for a, b, _ in chords for p in (39, 51)],
    }
    for name, rows in notes.items():
        track = pretty_midi.Instrument(0, name=name)
        track.notes = [pretty_midi.Note(48, pitch, a, b) for pitch, a, b in rows]
        midi.instruments.append(track)
    midi.write(str(model / "transcription.mid"))
    return folder
