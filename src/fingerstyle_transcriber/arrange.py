import argparse
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from functools import partial
from itertools import chain, pairwise, product
from pathlib import Path

import numpy as np
from mir_eval import chord as chord_labels
from music21 import pitch

from fingerstyle_transcriber.arrangement import (
    BARS_PER_HIT,
    HIT,
    NO_CHORD,
    STEPS_PER_BEAT,
    ArrangerSettings,
    Chord,
    MelodyNote,
    Song,
    arrange,
    blocked_events,
    count_hits,
    hits_on_hand_shifts,
    with_every_hit,
    with_hits,
    without_empty_end,
)
from fingerstyle_transcriber.fretboard import DROP_D_TUNING, STANDARD_TUNING, Guitar
from fingerstyle_transcriber.lead_sheet import read_grid, read_melody, read_rows
from fingerstyle_transcriber.notation import TUNING_NAMES, Key, Sheet, ascii_tab, expected_notes
from fingerstyle_transcriber.octaves import LINES, VOCAL, lowerings, moved_phrases, until_narrowest
from fingerstyle_transcriber.playability import bar_and_beat, find_violations, measure
from fingerstyle_transcriber.tab_data import write_tab_data
from fingerstyle_transcriber.tab_export import (
    VELOCITIES,
    read_gp5,
    read_musicxml,
    render_audio,
    render_tab_pdf,
    write_gp5,
    write_midi,
    write_musicxml,
)
from fingerstyle_transcriber.tools import SetupError, clock, require_ffmpeg, require_musescore

TUNINGS = {"standard": STANDARD_TUNING, "drop-d": DROP_D_TUNING}
CAPOS = range(8)
TRANSPOSITIONS = range(-7, 13)
SLOW_SPEED = 0.6
WORKERS = 6
WRITTEN_OPTIONS = 5
COMPARED_SHAPES = 3
REASONABLE_EXTRA_COST = 0.25
NEARLY_SAME_COST = 0.06
HIGH_FRET = 10


class NoArrangementError(ValueError):
    pass


def read_song(folder, first_bar=1, last_bar=None):
    grid = read_grid(folder)
    last_bar = last_bar or len(grid.bar_starts)
    if last_bar > len(grid.bar_starts):
        raise ValueError(f"the song has {len(grid.bar_starts)} bars")
    meters = tuple(grid.meters[first_bar - 1 : last_bar])
    check_meter(meters)

    edges = [round(line * STEPS_PER_BEAT) for line in grid.barlines[first_bar - 1 : last_bar + 1]]
    origin = edges[0]
    bars = tuple(edge - origin for edge in edges)
    end = bars[-1]
    first_beat = grid.bar_starts[first_bar - 1]
    last_beat = [*grid.bar_starts, grid.last_beat][last_bar]

    def read_spans(name):
        rows = read_rows(folder / name)
        return [
            (grid.sixteenth(float(a)) - origin, grid.sixteenth(float(b)) - origin, value)
            for a, b, value in rows
        ]

    def read_marks(name):
        marks = {}
        for start, stop, value in read_spans(name):
            if start < end and stop > 0:
                marks[min(bars[:-1], key=lambda bar, start=start: abs(bar - start))] = value
        return sorted(marks.items())

    notes, _ = read_melody(folder, grid.sixteenth)
    melody = [
        MelodyNote(start - origin, min(stop - origin, end), value, line)
        for start, stop, value, line in notes
    ]
    first = pickup_start(melody)
    chords = []

    for start, stop, label in read_spans("notation/song_chords.txt"):
        if stop <= first or start >= end:
            continue
        start = start if chords else min(start, 0)
        if label == NO_CHORD:
            chords.append(Chord(start, stop, 0, NO_CHORD, frozenset(), 0))
            continue

        root, intervals, bass = chord_labels.encode(label)
        tones = frozenset((root + int(step)) % 12 for step in np.flatnonzero(intervals))
        kind = label.split(":")[1].split("/")[0]
        chords.append(Chord(start, stop, root, kind, tones, (root + bass) % 12))

    chords[-1] = replace(chords[-1], end=end)

    keys = []
    for start, name in read_marks("notation/song_keys.txt"):
        tonic, mode = name.split(":")
        keys.append(Key(start, pitch.Pitch(tonic.replace("b", "-")).pitchClass, mode))
    sections = []
    for start, name in read_marks("notation/song_structures.txt"):
        if not sections or sections[-1][1] != name.capitalize():
            sections.append((start, name.capitalize()))

    hit_times = read_report(folder).get("hits", {}).get("seconds", ())
    hits = [grid.sixteenth(time) - origin for time in hit_times]
    song = Song(
        tuple(note for note in melody if first <= note.start < end),
        tuple(chords),
        end,
        60 / grid.quarter_seconds(first_beat, last_beat + 1),
        first_bar,
        origin,
        bars,
        meters,
        tuple(hit for hit in hits if 0 <= hit < end),
    )
    return song, tuple(keys), tuple(sections)


def read_report(transcription):
    source = transcription / "corrections.json"
    return json.loads(source.read_text(encoding="utf-8")) if source.is_file() else {}


def check_meter(meters):
    usual = Counter(meters).most_common(1)[0][0]
    if not usual.endswith("/4"):
        raise ValueError(f"the song is in {usual}; only meters in quarter notes are supported")


def pickup_start(melody):
    first = 0
    for note in reversed([n for n in melody if -STEPS_PER_BEAT < n.start < 0]):
        if note.end == first:
            first = note.start
    return first


def arrange_option(song, option):
    tuning, capo, transpose = option
    return arrange(song.transposed(transpose), Guitar(tuning, capo), ArrangerSettings())


def worker_pool():
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    return ProcessPoolExecutor(WORKERS)


def blocked_option(song, option):
    tuning, capo, transpose = option
    return blocked_events(song.transposed(transpose), Guitar(tuning, capo), ArrangerSettings())


def explain_failure(song, options):
    options = list(
        {transpose: (*rest, transpose) for *rest, transpose in reversed(options)}.values()
    )
    with worker_pool() as pool:
        blocked = list(pool.map(partial(blocked_option, song), options))
    (cause, events), (tuning, capo, transpose) = min(
        zip(blocked, options, strict=True), key=lambda pair: len(pair[0][1])
    )
    pitches = [note.pitch for note in song.melody]
    bar, beat = bar_and_beat(song, events[0].step)
    lowest, highest = (pitch.Pitch(p).nameWithOctave for p in (min(pitches), max(pitches)))
    top = pitch.Pitch(STANDARD_TUNING[-1] + ArrangerSettings().limits.last_fret)

    return (
        "no playable arrangement was found.\n"
        f"The melody goes from {lowest} to {highest}, {max(pitches) - min(pitches)} semitones; "
        f"the highest note of the guitar is {top.nameWithOctave}.\n"
        f"The closest option is {TUNING_NAMES[tuning]}, capo {capo}, transpose {transpose:+d}: "
        f"{cause} at {len(events)} moment(s), the first at bar {bar} beat {beat:g}.\n"
        "Check the octave of the melody with fingerstyle_transcriber.compare and correct it with "
        "--vocal-octaves or --instrumental-octaves, or arrange a part with --bars."
    )


def shape(option):
    tuning, capo, transpose = option
    return tuning, transpose - capo


def rank_options(song, options):
    shapes = {}
    for option in sorted(options, key=lambda option: option[1]):
        shapes.setdefault(shape(option), []).append(option)

    with worker_pool() as pool:

        def find_playable(tried):
            arrangements = pool.map(partial(arrange_option, song), tried)
            return [(a, o) for a, o in zip(arrangements, tried, strict=True) if a]

        ranking = by_cost(find_playable([capos[0] for capos in shapes.values()]))
        settled = {shape(option) for _, option in ranking[COMPARED_SHAPES:]}
        others = [capos[1:] for key, capos in shapes.items() if key not in settled]
        return easiest_first(ranking + find_playable(list(chain.from_iterable(others))))


def closest_to_recording(ranking):
    best_of_shape = {}
    for choice in within_cost(ranking, REASONABLE_EXTRA_COST):
        best_of_shape.setdefault(shape(choice[1]), choice)
    closest = min(best_of_shape.values(), key=lambda choice: abs(choice[1][2]))
    return None if closest is ranking[0] else closest


def highest_fret(arrangement):
    return max(note.fret for note in arrangement.notes)


def count_shifts(arrangement):
    hands = [grip.position for _, grip in arrangement.hands]
    return sum(before != after for before, after in pairwise(hands))


def within_cost(ranking, extra):
    lowest = min(arrangement.cost for arrangement, _ in ranking)
    return [choice for choice in ranking if choice[0].cost <= lowest + extra * abs(lowest)]


def is_easier(choice, other):
    fret, other_fret = highest_fret(choice[0]), highest_fret(other[0])
    shifts, other_shifts = count_shifts(choice[0]), count_shifts(other[0])
    is_as_easy = fret <= other_fret and shifts <= other_shifts
    return is_as_easy and (fret, shifts) != (other_fret, other_shifts)


def has_lower_hand(choice, other):
    return highest_fret(choice[0]) < highest_fret(other[0]) and is_easier(choice, other)


def easiest_first(ranking):
    if not ranking:
        return []
    ranking = by_cost(ranking)
    lower = [c for c in within_cost(ranking, NEARLY_SAME_COST) if has_lower_hand(c, ranking[0])]
    chosen = next(
        (c for c in lower if not any(has_lower_hand(other, c) for other in lower)), ranking[0]
    )
    return [chosen, *(choice for choice in ranking if choice is not chosen)]


def climbs(ranking):
    return highest_fret(ranking[0][0]) > HIGH_FRET


def easier_than(recorded, ranking):
    if not recorded:
        return ranking
    return easiest_first([choice for choice in ranking if has_lower_hand(choice, recorded[0])])


def version_frets(ranking):
    easiest = ranking[0]
    closest = closest_to_recording(ranking) or easiest
    return [highest_fret(easiest[0]), highest_fret(closest[0])]


def search_moved_song(song, options, recorded):
    ranking = by_cost(rank_options(song, options))
    easier = easier_than(recorded, ranking)
    if not easier:
        return []
    highest = highest_fret(recorded[0][0])
    lower = [choice for choice in ranking if highest_fret(choice[0]) < highest]
    return [easier[0], *(choice for choice in lower if choice is not easier[0])]


def easier_steps(songs, options, ranking):
    for song in songs:
        found = easier_than(ranking, rank_options(song, options))
        if found:
            yield song, found


def lower_refused_song(songs, options, ranking):
    *songs, lowest = until_narrowest(songs)
    best = easier_than(ranking, rank_options(lowest, options))
    if not best:
        return ranking

    closest = closest_to_recording(best)
    chosen = best[:WRITTEN_OPTIONS] + ([closest] if closest else [])
    tried = list(dict.fromkeys(option for _, option in chosen))
    enough = [max(HIGH_FRET, fret) for fret in version_frets(best)]

    for _, found in easier_steps(songs, tried, ranking):
        if all(fret <= most for fret, most in zip(version_frets(found), enough, strict=True)):
            return found
    return best


def lower_climbing_song(songs, options, tried, ranking):
    lowest, best = None, ranking
    for song, found in easier_steps(songs, tried, ranking):
        if highest_fret(found[0][0]) < highest_fret(best[0][0]):
            lowest, best = song, found
        if not climbs(found):
            break

    if lowest is None:
        return ranking
    return search_moved_song(lowest, options, ranking) or best


def lower_high_phrases(song, recorded, options, lines):
    ranking = recorded
    tried = [option for _, option in recorded[:WRITTEN_OPTIONS]]
    for songs in lowerings(song, lines):
        if ranking and not climbs(ranking):
            break
        if recorded:
            ranking = lower_climbing_song(songs, options, tried, ranking)
        else:
            ranking = lower_refused_song(songs, options, ranking)
    return ranking


def choose_versions(recorded, ranking):
    closest = closest_to_recording(ranking)
    if not closest and recorded and ranking is not recorded:
        closest = closest_to_recording(recorded) or recorded[0]
    if closest and is_easier(closest, ranking[0]):
        return [closest, *(choice for choice in ranking if choice is not closest)], None
    return ranking, closest


def by_cost(ranking):
    return sorted(ranking, key=lambda pair: pair[0].cost)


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

    render_tab_pdf(arrangement, musicxml)
    for name, speed in ((stem, 1.0), (f"{stem}_slow", SLOW_SPEED)):
        midi = folder / f"{name}.mid"
        write_midi(arrangement, midi, speed)
        render_audio(arrangement, midi, midi.with_suffix(".mp3"), speed)


def recorded_notes(arrangement, grid):
    first = arrangement.song.recording_step
    return [
        (
            grid.seconds(note.start + first),
            grid.seconds(note.end + first),
            note.pitch,
            VELOCITIES[note.role],
        )
        for note in arrangement.notes
        if note.role != HIT
    ]


def automatic_lines(transcription):
    report = read_report(transcription)
    return [
        line for line in LINES if report.get(line, {}).get("source", "automatic") == "automatic"
    ]


def list_moves(song, choice, grid):
    arrangement, (_, _, transpose) = choice
    first = song.recording_step
    return [
        {
            "line": line,
            "start": round(grid.seconds(phrase[0].start + first), 2),
            "end": round(grid.seconds(phrase[-1].end + first), 2),
            "notes": len(phrase),
            "octaves": octaves,
        }
        for line, phrase, octaves in moved_phrases(song.transposed(transpose), arrangement.song)
    ]


def describe_moves(moves):
    if not moves:
        return "no phrase was moved, every note is at the octave of the transcription"
    parts = []
    for line, octaves in dict.fromkeys((move["line"], move["octaves"]) for move in moves):
        places = [
            f"{clock(move['start'])}-{clock(move['end'])}"
            for move in moves
            if (move["line"], move["octaves"]) == (line, octaves)
        ]
        distance = "one octave" if octaves == -1 else f"{-octaves} octaves"
        whole = "whole " if line == VOCAL else ""
        parts.append(f"{whole}{line} line {distance} down at {', '.join(places)}")
    return f"moved to stay within reach: {'; '.join(parts)}"


def write_recording(choice, transcription, folder):
    arrangement, (_, _, transpose) = choice
    grid = read_grid(transcription)
    first = arrangement.song.recording_step
    hits = [grid.seconds(note.start + first) for note in arrangement.notes if note.role == HIT]
    content = {
        "transpose": transpose,
        "notes": recorded_notes(arrangement, grid),
        "hits": hits,
    }
    (folder / "recording.json").write_text(json.dumps(content), encoding="utf-8")


def bar_range(text):
    first, last = map(int, text.split("-"))
    if not 1 <= first <= last:
        raise ValueError(text)
    return first, last


def describe(arrangement, option, sheet):
    hits = count_hits(arrangement)
    stray_hits = 0 if hits else count_hits(with_every_hit(arrangement))
    shifted_hits = hits_on_hand_shifts(arrangement)
    notes = tuple(note for note in arrangement.notes if note.role != HIT)
    arrangement = replace(arrangement, notes=notes)
    limits = ArrangerSettings().limits
    violations = find_violations(arrangement, limits)
    song = arrangement.song
    tuning, capo, transpose = option
    sections = [section for section in sheet.sections if section[0] < song.end]
    starts = [start for start, _ in sections]
    spans = zip(sections, [*starts[1:], song.end], strict=True)

    return {
        "tuning": TUNING_NAMES[tuning],
        "capo": capo,
        "transpose": transpose,
        "capo_matching_recording": capo - transpose if capo - transpose in CAPOS else None,
        "shapes": sheet.shape_statement(0),
        "cost": round(arrangement.cost, 1),
        "hits": hits,
        "hits_on_hand_shifts": shifted_hits,
        "stray_hits_left_out": stray_hits,
        **measure(arrangement, violations, min(0, song.melody[0].start), song.end, hardest=5),
        "sections": [
            {"name": name, **measure(arrangement, violations, start, end)}
            for (start, name), end in spans
        ],
    }


def describe_tab(name, summary):
    distance, matching = summary["transpose"], summary["capo_matching_recording"]
    side = "above" if distance > 0 else "below"
    match = "no capo" if matching is None else f"capo {matching}"
    unit = "semitone" if abs(distance) == 1 else "semitones"
    place = f"{abs(distance)} {unit} {side} the recording ({match} matches it)"
    if distance == 0:
        place = "at the pitch of the recording"
    hits, moving = summary["hits"], summary["hits_on_hand_shifts"]
    percussion = f"percussive hits: {hits}" + (f" ({moving} on a hand shift)" if hits else "")
    if stray := summary["stray_hits_left_out"]:
        percussion += f" ({stray} left out, fewer than one per {BARS_PER_HIT} bars)"
    return (
        f"{name}: {summary['tuning']}, capo {summary['capo']}, {summary['shapes']}, {place}, "
        f"highest fret {summary['highest_fret']}, "
        f"{sum(summary['position_shifts_per_bar'])} position shifts, "
        f"{percussion}"
    )


def make_parser():
    parser = argparse.ArgumentParser(prog="fingerstyle_transcriber.arrange")
    parser.add_argument("transcription", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--bars", type=bar_range, default=(1, None), metavar="FIRST-LAST")
    parser.add_argument("--title", default="Fingerstyle arrangement")
    parser.add_argument("--artist", default="")
    parser.add_argument("--tuning", choices=TUNINGS)
    parser.add_argument("--capo", type=int, choices=CAPOS)
    parser.add_argument("--no-hits", action="store_true", help="leave out the percussive hits")
    parser.add_argument("--transpose", type=int, choices=TRANSPOSITIONS)
    return parser


def main():
    parser = make_parser()
    args = parser.parse_args()

    try:
        run(args)
    except (SetupError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")


def run(args, before_writing=lambda: None):
    if not (args.transcription / "notation/song_beats.txt").is_file():
        raise SetupError(f"no transcription in {args.transcription}; transcribe the song first")
    song, keys, sections = read_song(args.transcription, *args.bars)
    if not song.melody:
        raise ValueError("these bars have no melody")
    if args.no_hits:
        song = replace(song, hits=())
    require_musescore()
    require_ffmpeg()

    tunings = TUNINGS.values() if args.tuning is None else [TUNINGS[args.tuning]]
    capos = CAPOS if args.capo is None else [args.capo]
    transpositions = TRANSPOSITIONS if args.transpose is None else [args.transpose]
    options = list(product(tunings, capos, transpositions))
    if len(options) > 1:
        print(f"comparing {len(set(map(shape, options)))} hand shapes, please wait", flush=True)
    recorded = rank_options(song, options)
    if recorded:
        print(f"{len({shape(option) for _, option in recorded})} hand shapes can be played")
    lines = automatic_lines(args.transcription)
    ranking = lower_high_phrases(song, recorded, options, lines)
    if not ranking:
        *_, lowest = [song, *(until_narrowest(songs)[-1] for songs in lowerings(song, lines))]
        reason = explain_failure(lowest, options)
        if lowest is not song:
            reason += "\nThis is the closest attempt, with the high phrases already moved down."
        raise NoArrangementError(reason)

    before_writing()
    grid = read_grid(args.transcription)

    def write_tab(choices, folder):
        arrangements = [(with_hits(without_empty_end(a)), option) for a, option in choices]
        sheets = [
            Sheet(
                args.title,
                arrangement.guitar,
                tuple(key.transposed(transpose) for key in keys),
                sections,
                args.artist,
            )
            for arrangement, (_, _, transpose) in arrangements
        ]
        export(arrangements[0][0], sheets[0], folder)
        write_recording(arrangements[0], args.transcription, folder)
        summaries = [
            describe(*pair, sheet) | {"moved_phrases": list_moves(song, pair, grid)}
            for pair, sheet in zip(arrangements, sheets, strict=True)
        ]
        numbers = folder / "numbers.json"
        numbers.write_text(json.dumps(summaries, indent=2), encoding="utf-8")
        write_tab_data(arrangements[0][0], sheets[0], summaries[0], grid, folder)
        return summaries[0]

    ranking, closest = choose_versions(recorded, ranking)
    easiest = write_tab(ranking[:WRITTEN_OPTIONS], args.output)
    print(describe_tab("easiest", easiest))
    if easiest["moved_phrases"]:
        print(describe_moves(easiest["moved_phrases"]))
    print(args.output.resolve())

    folder = args.output / "closest"
    if closest:
        summary = write_tab([closest], folder)
        print(describe_tab("closest to the recording", summary))
        if easiest["moved_phrases"]:
            print(describe_moves(summary["moved_phrases"]))
        print(folder.resolve())
    elif len(options) > 1:
        print("no other hand shape is closer to the recording and still about as easy")
    if not closest and folder.is_dir():
        print(f"{folder.resolve()} is from an earlier run, not from this one")


if __name__ == "__main__":
    main()
