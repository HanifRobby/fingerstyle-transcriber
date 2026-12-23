from bisect import bisect_right
from itertools import accumulate, pairwise

import numpy as np
from music21 import expressions, harmony, interval, key, metadata, meter, note, pitch, stream, tempo
from music21.stream import makeNotation

from fingerstyle_transcriber.tools import run_musescore

STEPS_PER_BEAT = 4

CHORD_KINDS = {
    "maj": "major",
    "min": "minor",
    "dim": "diminished",
    "aug": "augmented",
    "maj7": "major-seventh",
    "min7": "minor-seventh",
    "7": "dominant-seventh",
    "hdim7": "half-diminished-seventh",
    "dim7": "diminished-seventh",
    "minmaj7": "minor-major-seventh",
    "sus2": "suspended-second",
    "sus4": "suspended-fourth",
    "sus4(b7)": "suspended-fourth-seventh",
    "maj6": "major-sixth",
    "min6": "minor-sixth",
}
BASS_INTERVALS = {
    "b2": "m2",
    "2": "M2",
    "b3": "m3",
    "3": "M3",
    "4": "P4",
    "b5": "d5",
    "5": "P5",
    "b6": "m6",
    "6": "M6",
    "b7": "m7",
    "7": "M7",
}


def read_rows(path):
    return [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()]


def drop_leading_fragment(rows):
    second_bar = next((i for i, row in enumerate(rows) if i and int(row[1]) == 1), 0)
    is_fragment = int(rows[0][3]) != int(rows[second_bar][3]) and second_bar < int(rows[0][2]) + 1
    return rows[second_bar:] if is_fragment else rows


class BeatGrid:
    def __init__(self, rows):
        self.times = [float(row[0]) for row in rows]
        positions, meter_counts, units = zip(*[map(int, row[1:]) for row in rows], strict=True)
        self.last_beat = len(rows) - 1
        self.beat_quarters = [4 / unit for unit in units]

        downbeats = [i for i in range(self.last_beat) if positions[i] == 1]
        self.bar_starts = [0, *(i for i in downbeats if i > 0)]

        self.bar_counts = [end - start for start, end in pairwise(self.bar_starts)]
        ends_on_downbeat = positions[-1] == 1
        final_start = self.bar_starts[-1]
        self.bar_counts.append(
            self.last_beat - final_start if ends_on_downbeat else meter_counts[final_start]
        )
        missing_beats = max(0, meter_counts[0] - self.bar_counts[0])
        self.bar_counts[0] += missing_beats
        lead = missing_beats * self.beat_quarters[0]

        self.meters = [
            f"{count}/{units[start]}"
            for count, start in zip(self.bar_counts, self.bar_starts, strict=True)
        ]
        self.beat_offsets = list(accumulate(self.beat_quarters[:-1], initial=lead))
        bar_lengths = [
            count * self.beat_quarters[start]
            for count, start in zip(self.bar_counts, self.bar_starts, strict=True)
        ]
        self.barlines = list(accumulate(bar_lengths, initial=0))

    def step(self, seconds):
        beat = np.interp(seconds, self.times, range(len(self.times)))
        return round(float(beat) * STEPS_PER_BEAT)

    def sixteenth(self, seconds):
        return round(float(np.interp(seconds, self.times, self.beat_offsets)) * STEPS_PER_BEAT)

    def seconds(self, sixteenth):
        quarter = sixteenth / STEPS_PER_BEAT
        first, last = self.beat_offsets[0], self.beat_offsets[-1]
        beyond = min(0, quarter - first) + max(0, quarter - last)
        inside = float(np.interp(quarter, self.beat_offsets, self.times))
        return inside + beyond * self.quarter_seconds() if beyond else inside

    def quarter_seconds(self, first=0, last=None):
        times, offsets = self.times[first:last], self.beat_offsets[first:last]
        return float(np.median(np.diff(times) / np.diff(offsets)))

    def offset(self, step):
        beat = min(step // STEPS_PER_BEAT, self.last_beat)
        fraction = step / STEPS_PER_BEAT - beat
        return self.beat_offsets[beat] + fraction * self.beat_quarters[beat]

    def bar(self, step):
        return bisect_right(self.bar_starts, step // STEPS_PER_BEAT) - 1

    def nearest_barline(self, step):
        return min(self.barlines[:-1], key=lambda barline: abs(barline - self.offset(step)))


def read_grid(folder):
    rows = read_rows(folder / "notation/song_beats.txt")
    full, trimmed = BeatGrid(rows), BeatGrid(drop_leading_fragment(rows))
    onsets = [
        full.sixteenth(float(row[0]))
        for name in ("vocal", "instrumental")
        for row in read_rows(folder / f"melody_{name}.lab")
    ]
    has_pickup = min(onsets, default=float("inf")) < full.sixteenth(trimmed.times[0])
    return full if has_pickup else trimmed


def merge_melodies(vocal, instrumental):
    fills = [n for n in instrumental if not any(a < n[1] and n[0] < b for a, b, _ in vocal)]
    lines = [(note, "vocal") for note in vocal] + [(note, "instrumental") for note in fills]
    by_start = {note[0]: (note, line) for note, line in sorted(lines)}
    kept = list(by_start.values())
    left_out = [(*note, "instrumental") for note in instrumental if note not in fills]
    left_out += [(*note, line) for note, line in lines if by_start[note[0]] != (note, line)]

    ends = [note[0] for note, _ in kept[1:]] + [float("inf")]
    melody = [(a, min(b, end), p, line) for ((a, b, p), line), end in zip(kept, ends, strict=True)]
    return melody, sorted(left_out)


def read_melody(folder, to_step):
    def read_line(name):
        rows = read_rows(folder / f"melody_{name}.lab")
        spans = [(to_step(float(a)), to_step(float(b)), int(pitch)) for a, b, pitch in rows]
        return [(start, max(end, start + 1), pitch) for start, end, pitch in spans]

    return merge_melodies(read_line("vocal"), read_line("instrumental"))


def rest_gaps(sounding, barlines):
    edges = [barlines[0], *(edge for span in sounding for edge in span), barlines[-1]]
    gaps = []

    for start, end in zip(edges[::2], edges[1::2], strict=True):
        cuts = [start, *(line for line in barlines if start < line < end), end]
        gaps += [(a, b) for a, b in pairwise(cuts) if b > a]

    return gaps


def chord_symbol(label):
    if label == "N":
        return harmony.NoChord()

    root_name, quality = label.split(":")
    kind, _, degree = quality.partition("/")
    root = pitch.Pitch(root_name.replace("b", "-"))
    symbol = {"root": root.name, "kind": CHORD_KINDS[kind]}
    if degree:
        symbol["bass"] = interval.Interval(BASS_INTERVALS[degree]).transposePitch(root).name

    return harmony.ChordSymbol(**symbol)


def spell(midi, sharps):
    spelled = pitch.Pitch(midi)
    if spelled.alter * sharps < 0:
        spelled = spelled.getEnharmonic()
    return pitch.Pitch(spelled.nameWithOctave)


def build_part(folder):
    grid = read_grid(folder)
    part = stream.Part()

    def read_spans(name):
        rows = read_rows(folder / name)
        return [(grid.step(float(a)), grid.step(float(b)), value) for a, b, value in rows]

    part.insert(0, tempo.MetronomeMark(number=round(60 / grid.quarter_seconds())))

    for index, ratio in enumerate(grid.meters):
        if index == 0 or ratio != grid.meters[index - 1]:
            part.insert(grid.barlines[index], meter.TimeSignature(ratio))

    keys = []
    for start, _, name in read_spans("notation/song_keys.txt"):
        tonic, mode = name.split(":")
        signature = key.Key(tonic.replace("b", "-"), mode)
        keys.append((grid.nearest_barline(start), signature))
        part.insert(*keys[-1])

    for start, _, name in read_spans("notation/song_structures.txt"):
        part.insert(grid.offset(start), expressions.RehearsalMark(name))

    for start, _, label in read_spans("notation/song_chords.txt"):
        part.insert(grid.offset(start), chord_symbol(label))

    melody, _ = read_melody(folder, grid.step)
    melody = [note for note in melody if note[0] < grid.last_beat * STEPS_PER_BEAT]
    sounding = []
    for start_step, end_step, midi, _ in melody:
        start, end = grid.offset(start_step), grid.offset(end_step)
        sharps = next((k.sharps for at, k in reversed(keys) if at <= start), keys[0][1].sharps)
        part.insert(start, note.Note(spell(midi, sharps), quarterLength=end - start))
        sounding.append((start, end))

    for start, end in rest_gaps(sounding, grid.barlines):
        part.insert(start, note.Rest(quarterLength=end - start))

    part.makeMeasures(inPlace=True)
    makeNotation.makeAccidentalsInMeasureStream(part)
    part.makeTies(inPlace=True)
    return part


def write_lead_sheet(folder, title):
    score = stream.Score([build_part(folder)])
    score.metadata = metadata.Metadata(title=title, composer="Transcribed by SheetSage2")
    target = folder / "lead_sheet.musicxml"
    score.write("musicxml", fp=target)
    return target


def render_pdf(musicxml):
    run_musescore("-o", musicxml.with_suffix(".pdf"), musicxml)
