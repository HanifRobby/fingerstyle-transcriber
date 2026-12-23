import json
from bisect import bisect_right
from dataclasses import dataclass, replace

from fingerstyle_transcriber.chord_names import KEYS, parse_chord, same_root_names
from fingerstyle_transcriber.lead_sheet import STEPS_PER_BEAT

CHOICES = "choices.json"
NO_CHOICES = {"octaves": [], "chords": [], "key": None}
OCTAVES = (-2, -1, 0, 1)
SAME_START_SECONDS = 0.01
FIELDS = {
    "octaves": {"line": str, "start": (int, float), "octaves": int},
    "chords": {"bar": int, "at": int, "name": str},
}


class ChoiceError(ValueError):
    pass


@dataclass(frozen=True)
class ChordPiece:
    start: int
    end: int
    start_time: str
    end_time: str
    label: str
    heard: str
    is_changed: bool = False
    is_chosen: bool = False


def read_choices(folder):
    try:
        return json.loads((folder / CHOICES).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return NO_CHOICES


def save_choices(folder, choices):
    if choices == read_choices(folder):
        return
    fresh = folder / f"{CHOICES}.new"
    fresh.write_text(json.dumps(choices, indent=2), encoding="utf-8")
    fresh.replace(folder / CHOICES)


def check_choices(sent, grid, chord_rows, phrases):
    if not has_right_fields(sent):
        raise ChoiceError("The changes could not be read. Load the page again.")

    places = chord_places(grid, chord_rows)
    chords = {}
    for choice in sent["chords"]:
        label = parse_chord(choice["name"])
        step = places.get((choice["bar"], choice["at"]))
        if step is None:
            raise ChoiceError("A change does not fit this song. Load the page again.")
        chords[step] = label

    octaves = {}
    for choice in sent["octaves"]:
        line = phrases.get(choice["line"], ())
        phrase = next((phrase for phrase in line if starts_at(phrase, choice)), None)
        if phrase is None or choice["octaves"] not in OCTAVES:
            raise ChoiceError("A change does not fit this song. Load the page again.")
        octaves[choice["line"], phrase["start"]] = choice["octaves"], phrase["octaves"]

    kept = {piece.start for piece in split_chords(grid, chord_rows, chords) if piece.is_chosen}
    return {
        "octaves": [
            {"line": line, "start": start, "octaves": chosen}
            for (line, start), (chosen, found) in sorted(octaves.items())
            if chosen != found
        ],
        "chords": [
            {"bar": bar, "at": at, "chord": chords[step]}
            for (bar, at), step in places.items()
            if step in kept
        ],
        "key": sent["key"],
    }


def has_right_fields(sent):
    return (
        isinstance(sent, dict)
        and sent.keys() == NO_CHOICES.keys()
        and (sent["key"] is None or sent["key"] in KEYS)
        and all(
            isinstance(sent[name], list) and all(is_filled(item, fields) for item in sent[name])
            for name, fields in FIELDS.items()
        )
    )


def is_filled(item, fields):
    return (
        isinstance(item, dict)
        and item.keys() == fields.keys()
        and all(
            isinstance(item[name], kind) and not isinstance(item[name], bool)
            for name, kind in fields.items()
        )
    )


def starts_at(phrase, choice):
    return abs(phrase["start"] - choice["start"]) <= SAME_START_SECONDS


def bar_edges(grid):
    return [round(line * STEPS_PER_BEAT) for line in grid.barlines]


def chord_spans(grid, chord_rows):
    spans = [[grid.sixteenth(float(time)) for time in row[:2]] for row in chord_rows]
    if spans:
        spans[-1][1] = bar_edges(grid)[-1]
    return spans


def chord_places(grid, chord_rows):
    edges = bar_edges(grid)
    heard = {step for start, end in chord_spans(grid, chord_rows) for step in range(start, end)}
    beats = {round(offset * STEPS_PER_BEAT) for offset in grid.beat_offsets} & heard
    bars = ((bisect_right(edges, step), step) for step in sorted(beats))
    return {(bar, step - edges[bar - 1]): step for bar, step in bars}


def change_chords(grid, chord_rows, choices):
    places = chord_places(grid, chord_rows)
    chosen = {places.get((c["bar"], c["at"])): c["chord"] for c in choices["chords"]}
    chosen.pop(None, None)
    return split_chords(grid, chord_rows, chosen)


def fitting_choices(choices, grid, chord_rows, phrases):
    places = chord_places(grid, chord_rows)
    return choices | {
        "octaves": [
            choice
            for choice in choices["octaves"]
            if any(starts_at(phrase, choice) for phrase in phrases[choice["line"]])
        ],
        "chords": [c for c in choices["chords"] if (c["bar"], c["at"]) in places],
    }


def split_chords(grid, chord_rows, places):
    edges = bar_edges(grid)
    pieces = []

    spans = chord_spans(grid, chord_rows)
    for (start_time, end_time, heard), (start, end) in zip(chord_rows, spans, strict=True):
        last = ChordPiece(start, end, start_time, end_time, heard, heard)
        chosen = {step for step in places if start <= step < end}
        next_bars = {edges[bisect_right(edges, step)] for step in chosen}

        for step in sorted(chosen | {edge for edge in next_bars if edge < end}):
            usual = heard if step in edges or step == start else last.label
            label = places.get(step, usual)
            is_chosen = same_root_names(label) != same_root_names(usual)
            if not is_chosen:
                label = usual
                if label == last.label:
                    continue

            is_changed = same_root_names(label) != same_root_names(heard)
            piece = replace(last, label=label, is_changed=is_changed, is_chosen=is_chosen)
            if step > last.start:
                time = str(grid.seconds(step))
                pieces.append(replace(last, end=step, end_time=time))
                piece_end = max(end_time, time, key=float)
                piece = replace(piece, start=step, start_time=time, end_time=piece_end)
            last = piece
        pieces.append(last)
    return pieces


def chosen_octaves(choices, line, phrase):
    return next(
        (
            choice["octaves"]
            for choice in choices["octaves"]
            if choice["line"] == line and starts_at(phrase, choice)
        ),
        phrase["octaves"],
    )


def describe_choices(choices):
    counts = [f"{len(choices[name])} {name}" for name in ("chords", "octaves") if choices[name]]
    return ", ".join([*counts, *(["the key"] if choices["key"] else [])])
