import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import product
from pathlib import Path

import numpy as np
from mir_eval import chord as chord_labels
from music21 import pitch

from fingerstyle_transcriber.arrangement import (
    NO_CHORD,
    STEPS_PER_BEAT,
    ArrangerSettings,
    Chord,
    MelodyNote,
    Song,
    arrange,
)
from fingerstyle_transcriber.fretboard import DROP_D_TUNING, STANDARD_TUNING, Guitar
from fingerstyle_transcriber.lead_sheet import BeatGrid, merge_melodies, read_rows, render_pdf
from fingerstyle_transcriber.notation import TUNING_NAMES, Key, Sheet, ascii_tab, expected_notes
from fingerstyle_transcriber.playability import find_violations, measure
from fingerstyle_transcriber.tab_export import (
    read_gp5,
    read_musicxml,
    render_audio,
    write_gp5,
    write_midi,
    write_musicxml,
)

TUNINGS = {"standard": STANDARD_TUNING, "drop-d": DROP_D_TUNING}
CAPOS = range(8)
TRANSPOSITIONS = range(-7, 3)
SLOW_SPEED = 0.6
WORKERS = 6


def read_song(folder, first_bar=1, last_bar=None):
    grid = BeatGrid(read_rows(folder / "notation/song_beats.txt"))
    bar_edges = [*grid.bar_starts, grid.last_beat]
    last_bar = last_bar or len(grid.bar_starts)
    if last_bar > len(grid.bar_starts):
        raise ValueError(f"the song has {len(grid.bar_starts)} bars")
    meters = set(grid.meters[first_bar - 1 : last_bar])
    if len(meters) > 1 or not grid.meters[first_bar - 1].endswith("/4"):
        raise ValueError(f"one meter in quarter notes is needed, found {sorted(meters)}")

    beats_per_bar = grid.bar_counts[first_bar - 1]
    bar_steps = beats_per_bar * STEPS_PER_BEAT
    origin = grid.bar_starts[first_bar - 1] * STEPS_PER_BEAT
    if first_bar == 1:
        origin = bar_edges[1] * STEPS_PER_BEAT - bar_steps
    end = (last_bar - first_bar + 1) * bar_steps
    beats = grid.times[grid.bar_starts[first_bar - 1] : bar_edges[last_bar] + 1]

    def read_spans(name):
        rows = read_rows(folder / name)
        return [
            (grid.step(float(a)) - origin, grid.step(float(b)) - origin, value)
            for a, b, value in rows
        ]

    def read_melody(name):
        return [(a, max(b, a + 1), int(value)) for a, b, value in read_spans(name)]

    def read_marks(name):
        marks = {}
        for start, stop, value in read_spans(name):
            if start < end and stop > 0:
                marks[max(0, round(start / bar_steps)) * bar_steps] = value
        return sorted(marks.items())

    notes = merge_melodies(
        read_melody("melody_vocal.lab"),
        read_melody("melody_instrumental.lab"),
        lambda step: step // STEPS_PER_BEAT,
    )
    melody = [MelodyNote(start, min(stop, end), value) for start, stop, value in notes]
    first = pickup_start(melody)
    chords = []

    for start, stop, label in read_spans("notation/song_chords.txt"):
        if stop <= first or start >= end:
            continue
        start = start if chords else min(start, 0)
        stop = end if stop >= end - 1 else stop
        if label == NO_CHORD:
            chords.append(Chord(start, stop, 0, NO_CHORD, frozenset(), 0))
            continue

        root, intervals, bass = chord_labels.encode(label)
        tones = frozenset((root + int(step)) % 12 for step in np.flatnonzero(intervals))
        kind = label.split(":")[1].split("/")[0]
        chords.append(Chord(start, stop, root, kind, tones, (root + bass) % 12))

    keys = []
    for start, name in read_marks("notation/song_keys.txt"):
        tonic, mode = name.split(":")
        keys.append(Key(start, pitch.Pitch(tonic.replace("b", "-")).pitchClass, mode))
    sections = [
        (start, name.capitalize()) for start, name in read_marks("notation/song_structures.txt")
    ]

    song = Song(
        tuple(note for note in melody if first <= note.start < end),
        tuple(chords),
        end,
        60 / float(np.median(np.diff(beats))),
        beats_per_bar,
        first_bar,
    )
    return song, tuple(keys), tuple(sections)


def pickup_start(melody):
    first = 0
    for note in reversed([n for n in melody if -STEPS_PER_BEAT < n.start < 0]):
        if note.end == first:
            first = note.start
    return first


def arrange_option(song, option):
    tuning, capo, transpose = option
    return arrange(song.transposed(transpose), Guitar(tuning, capo), ArrangerSettings())


def rank_options(song, options):
    with ProcessPoolExecutor(WORKERS) as pool:
        arrangements = pool.map(partial(arrange_option, song), options)
        playable = [(a, o) for a, o in zip(arrangements, options, strict=True) if a]
    return sorted(playable, key=lambda pair: pair[0].cost)


def export(arrangement, sheet, folder):
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder.resolve().name
    musicxml, guitar_pro = folder / f"{stem}.musicxml", folder / f"{stem}.gp5"
    write_musicxml(arrangement, sheet, musicxml)
    write_gp5(arrangement, sheet, guitar_pro)
    (folder / f"{stem}.txt").write_text(ascii_tab(arrangement, sheet), encoding="utf-8")

    expected = expected_notes(arrangement)
    if read_gp5(guitar_pro) != expected:
        raise ValueError(f"{guitar_pro} does not match the arrangement")
    if read_musicxml(musicxml, arrangement.guitar.capo) != expected:
        raise ValueError(f"{musicxml} does not match the arrangement")

    render_pdf(musicxml)
    for name, speed in ((stem, 1.0), (f"{stem}_slow", SLOW_SPEED)):
        midi = folder / f"{name}.mid"
        write_midi(arrangement, midi, speed)
        render_audio(midi, midi.with_suffix(".mp3"))


def bar_range(text):
    first, last = map(int, text.split("-"))
    if not 1 <= first <= last:
        raise ValueError(text)
    return first, last


def describe(arrangement, option, sheet):
    limits = ArrangerSettings().limits
    violations = find_violations(arrangement, limits)
    song = arrangement.song
    tuning, capo, transpose = option
    starts = [start for start, _ in sheet.sections]
    spans = zip(sheet.sections, [*starts[1:], song.end], strict=True)

    return {
        "tuning": TUNING_NAMES[tuning],
        "capo": capo,
        "transpose": transpose,
        "shapes": sheet.shape_statement(0),
        "cost": round(arrangement.cost, 1),
        **measure(arrangement, violations, min(0, song.melody[0].start), song.end, hardest=5),
        "sections": [
            {"name": name, **measure(arrangement, violations, start, end)}
            for (start, name), end in spans
        ],
    }


def main():
    parser = argparse.ArgumentParser(prog="fingerstyle_transcriber.arrange")
    parser.add_argument("transcription", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--bars", type=bar_range, default=(1, None), metavar="FIRST-LAST")
    parser.add_argument("--title", default="Fingerstyle arrangement")
    parser.add_argument("--tuning", choices=TUNINGS)
    parser.add_argument("--capo", type=int, choices=CAPOS)
    parser.add_argument("--transpose", type=int, choices=TRANSPOSITIONS)
    args = parser.parse_args()

    try:
        song, keys, sections = read_song(args.transcription, *args.bars)
    except ValueError as error:
        parser.error(str(error))
    tunings = TUNINGS.values() if args.tuning is None else [TUNINGS[args.tuning]]
    capos = CAPOS if args.capo is None else [args.capo]
    transpositions = TRANSPOSITIONS if args.transpose is None else [args.transpose]
    ranking = rank_options(song, list(product(tunings, capos, transpositions)))
    if not ranking:
        parser.error("no playable arrangement was found")

    sheets = [
        Sheet(args.title, a.guitar, tuple(key.transposed(option[2]) for key in keys), sections)
        for a, option in ranking
    ]
    export(ranking[0][0], sheets[0], args.output)
    summaries = [describe(*pair, sheet) for pair, sheet in zip(ranking, sheets, strict=True)]
    numbers = args.output / "numbers.json"
    numbers.write_text(json.dumps(summaries, indent=2), encoding="utf-8")

    for summary in summaries[:3]:
        print("{tuning}, capo {capo}, {shapes}, cost {cost}".format(**summary))
    print(args.output.resolve())


if __name__ == "__main__":
    main()
