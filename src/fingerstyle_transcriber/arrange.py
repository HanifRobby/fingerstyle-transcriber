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
    STEPS_PER_BEAT,
    ArrangerSettings,
    Chord,
    MelodyNote,
    Song,
    arrange,
)
from fingerstyle_transcriber.fretboard import DROP_D_TUNING, STANDARD_TUNING, Guitar
from fingerstyle_transcriber.lead_sheet import BeatGrid, merge_melodies, read_rows, render_pdf
from fingerstyle_transcriber.notation import Sheet, ascii_tab, expected_notes
from fingerstyle_transcriber.playability import measure
from fingerstyle_transcriber.tab_export import (
    read_gp5,
    read_musicxml,
    render_audio,
    write_gp5,
    write_midi,
    write_musicxml,
)

CAPOS = range(8)
TRANSPOSITIONS = range(-7, 3)
SLOW_SPEED = 0.6
WORKERS = 6


def read_song(folder, first_bar, last_bar):
    grid = BeatGrid(read_rows(folder / "notation/song_beats.txt"))
    origin = grid.bar_starts[first_bar - 1] * STEPS_PER_BEAT
    bar_edges = [*grid.bar_starts, grid.last_beat]
    end = bar_edges[last_bar] * STEPS_PER_BEAT - origin
    beats = grid.times[grid.bar_starts[first_bar - 1] : bar_edges[last_bar] + 1]

    def read_spans(name):
        rows = read_rows(folder / name)
        return [(grid.step(float(a)), grid.step(float(b)), value) for a, b, value in rows]

    def read_melody(name):
        return [(a, max(b, a + 1), int(value)) for a, b, value in read_spans(name)]

    melody = merge_melodies(
        read_melody("melody_vocal.lab"), read_melody("melody_instrumental.lab"), grid.bar
    )
    melody = [MelodyNote(a - origin, min(b - origin, end), value) for a, b, value in melody]
    first = pickup_start(melody)
    chords = []

    for start, stop, label in read_spans("notation/song_chords.txt"):
        start, stop = start - origin, min(stop - origin, end)
        if stop <= first or start >= end or label == "N":
            continue
        root, intervals, bass = chord_labels.encode(label)
        tones = frozenset((root + int(step)) % 12 for step in np.flatnonzero(intervals))
        kind = label.split(":")[1].split("/")[0]
        chords.append(Chord(start, stop, root, kind, tones, (root + bass) % 12))

    keys = read_spans("notation/song_keys.txt")
    tonic, mode = max((k for k in keys if k[0] <= origin), default=keys[0])[2].split(":")
    bpm = 60 / float(np.median(np.diff(beats)))
    song = Song(
        tuple(n for n in melody if first <= n.start < end),
        tuple(chords),
        end,
        bpm,
        grid.bar_counts[first_bar - 1],
    )
    return song, pitch.Pitch(tonic.replace("b", "-")).pitchClass, mode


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


def main():
    parser = argparse.ArgumentParser(prog="fingerstyle_transcriber.arrange")
    parser.add_argument("transcription", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--bars", type=bar_range, required=True, metavar="FIRST-LAST")
    parser.add_argument("--title", default="Fingerstyle arrangement")
    parser.add_argument("--capo", type=int, choices=CAPOS)
    parser.add_argument("--transpose", type=int, choices=TRANSPOSITIONS)
    args = parser.parse_args()

    song, root, mode = read_song(args.transcription, *args.bars)
    capos = CAPOS if args.capo is None else [args.capo]
    transpositions = TRANSPOSITIONS if args.transpose is None else [args.transpose]
    options = list(product((STANDARD_TUNING, DROP_D_TUNING), capos, transpositions))
    ranking = rank_options(song, options)
    if not ranking:
        parser.error("no playable arrangement was found")

    sheets = [
        Sheet(args.title, Guitar(tuning, capo), (root + transpose) % 12, mode)
        for _, (tuning, capo, transpose) in ranking
    ]
    export(ranking[0][0], sheets[0], args.output)

    limits = ArrangerSettings().limits
    summaries = [
        {
            "tuning": sheet.tuning_name,
            "capo": option[1],
            "transpose": option[2],
            "sounding_key": sheet.key_name,
            "shapes": sheet.shape_key_name,
            **measure(arrangement, limits),
        }
        for (arrangement, option), sheet in zip(ranking, sheets, strict=True)
    ]
    numbers = args.output / "numbers.json"
    numbers.write_text(json.dumps(summaries, indent=2), encoding="utf-8")

    for summary in summaries[:3]:
        print("{tuning}, capo {capo}, {shapes} shapes, cost {cost}".format(**summary))
    print(args.output.resolve())


if __name__ == "__main__":
    main()
