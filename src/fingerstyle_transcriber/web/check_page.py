from dataclasses import dataclass
from itertools import groupby, pairwise
from threading import Lock

from fingerstyle_transcriber.choices import (
    bar_edges,
    change_chords,
    check_choices,
    chosen_octaves,
    fitting_choices,
    read_choices,
    save_choices,
)
from fingerstyle_transcriber.chord_names import (
    KEYS,
    chord_name,
    chord_pitches,
    fitting_chords,
    key_name,
    read_key,
)
from fingerstyle_transcriber.lead_sheet import (
    STEPS_PER_BEAT,
    BeatGrid,
    read_grid,
    read_melody,
    read_rows,
)
from fingerstyle_transcriber.tab_data import frame_bar
from fingerstyle_transcriber.tools import clock, run_ffmpeg
from fingerstyle_transcriber.web.results import (
    has_changed_since_tab,
    has_check_page,
    read_about,
    read_facts,
    read_length,
)
from fingerstyle_transcriber.web.songs import SOURCE, read_json

LINES = ("vocal", "instrumental")
RECORDING = "recording.mp3"
RECORDING_LOCK = Lock()


@dataclass(frozen=True)
class Heard:
    grid: BeatGrid
    chord_rows: list
    sections: list
    melody: dict
    left_out: set
    parts: dict
    keys: list


def read_heard(folder):
    try:
        return read_model(folder)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


def read_model(folder):
    model = folder / "model"
    grid = read_grid(model)
    report = read_json(folder / "corrections.json")
    return Heard(
        grid,
        read_rows(model / "notation/song_chords.txt"),
        read_rows(model / "notation/song_structures.txt"),
        {line: read_rows(model / f"melody_{line}.lab") for line in LINES},
        {(start, pitch, line) for start, _, pitch, line in read_melody(model, grid.sixteenth)[1]},
        {
            line: [
                phrase | {"sure": phrase["sure"] or report[line]["source"] != "automatic"}
                for phrase in report[line]["phrases"]
            ]
            for line in LINES
        },
        report["keys"]["keys"],
    )


def save_check(songs, song, sent):
    folder = songs.folders().get(song)
    if folder is None or not has_check_page(folder):
        return None
    heard = read_heard(folder)
    if heard is None:
        return None
    save_choices(folder, check_choices(sent, heard.grid, heard.chord_rows, heard.parts))
    return describe_check(songs, song)


def describe_check(songs, song):
    folder = songs.folders().get(song)
    if folder is None or not has_check_page(folder):
        return None
    about, heard = read_about(songs, folder), read_heard(folder)
    if heard is None:
        return None
    choices = fitting_choices(read_choices(folder), heard.grid, heard.chord_rows, heard.parts)
    keys = place_keys(heard, choices)
    return {
        "id": song,
        "title": about["title"],
        "artist": about["artist"],
        "seconds": about["seconds"] or read_facts(folder / "model/result.json", read_length),
        "recording": f"/song/{song}/{RECORDING}" if (folder / SOURCE).is_file() else None,
        "changed_since_tab": has_changed_since_tab(folder),
        "bars": describe_bars(heard, choices, keys),
        "parts": describe_parts(heard, choices),
        "notes": describe_notes(heard),
        "key": describe_keys(heard, choices, keys),
        "choices": describe_choices(heard, choices, keys),
    }


def nearest_bar(grid, seconds):
    return round(grid.nearest_barline(grid.step(float(seconds))) * STEPS_PER_BEAT)


def place_keys(heard, choices):
    if choices["key"]:
        return [read_key(choices["key"])]
    return [read_key(name, nearest_bar(heard.grid, start)) for start, _, name in heard.keys]


def key_at(keys, step):
    return next((key for key in reversed(keys) if key.start <= step), keys[0])


def describe_bars(heard, choices, keys):
    grid = heard.grid
    edges = bar_edges(grid)
    marks = {nearest_bar(grid, start): name.capitalize() for start, _, name in heard.sections}
    sections = {}
    for name, starts in groupby(sorted(marks), key=marks.get):
        sections[next(starts)] = name

    chords = [c for c in change_chords(grid, heard.chord_rows, choices) if c.start < c.end]
    last = chords[-1] if chords else None
    bars = []
    for number, (left, right) in enumerate(pairwise(edges), 1):
        inside = []
        for chord in chords:
            start, end = max(chord.start, left), edges[-1] if chord is last else chord.end
            if chord.start >= right or end <= left:
                continue
            key = key_at(keys, start)
            inside.append(
                {
                    "at": start - left,
                    "length": min(end, right) - start,
                    "name": chord_name(chord.label, key),
                    "pitches": chord_pitches(chord.label),
                    "continues": chord.start < left,
                    "heard": chord_name(chord.heard, key),
                    "changed": chord.is_changed,
                }
            )
        frame = frame_bar(grid, number, left, right, grid.meters[number - 1], sections.get(left))
        bars.append(frame | {"chords": inside})
    return bars


def describe_parts(heard, choices):
    return [
        {
            "line": line,
            "start": phrase["start"],
            "end": phrase["end"],
            "octaves": chosen_octaves(choices, line, phrase),
            "found_octaves": phrase["octaves"],
            "match": phrase["agreement"],
            "sure": phrase["sure"],
        }
        for line in LINES
        for phrase in heard.parts[line]
    ]


def describe_notes(heard):
    notes = []
    first_part = 0
    for line in LINES:
        starts = [phrase["start"] for phrase in heard.parts[line]]
        for start, end, pitch in heard.melody[line]:
            place = heard.grid.sixteenth(float(start))
            earlier = sum(first <= float(start) + 0.01 for first in starts)
            notes.append(
                {
                    "start": round(float(start), 3),
                    "end": round(float(end), 3),
                    "pitch": int(pitch),
                    "line": line,
                    "part": first_part + max(0, earlier - 1),
                    "left_out": (place, int(pitch), line) in heard.left_out,
                }
            )
        first_part += len(starts)
    return notes


def describe_keys(heard, choices, keys):
    edges = bar_edges(heard.grid)
    found = [
        key_name(name) + (f" from {clock(start)}" if index else "")
        for index, (start, _, name) in enumerate(heard.keys)
    ]
    names = [choices["key"]] if choices["key"] else [name for _, _, name in heard.keys]
    return {
        "chosen": choices["key"],
        "name": key_name(names[0]) if choices["key"] else ", ".join(found),
        "found": ", ".join(found),
        "all": [{"key": key, "name": key_name(key)} for key in KEYS],
        "places": [
            {
                "bar": edges.index(key.start) + 1,
                "name": key_name(name),
                "chords": [
                    {"name": chord_name(label, key), "pitches": chord_pitches(label)}
                    for label in fitting_chords(key)
                ],
            }
            for key, name in zip(keys, names, strict=True)
        ],
    }


def describe_choices(heard, choices, keys):
    edges = bar_edges(heard.grid)
    return choices | {
        "chords": [
            {
                "bar": choice["bar"],
                "at": choice["at"],
                "name": chord_name(
                    choice["chord"], key_at(keys, edges[choice["bar"] - 1] + choice["at"])
                ),
            }
            for choice in choices["chords"]
        ]
    }


def find_recording(songs, song):
    folder = songs.folders().get(song)
    if folder is None or not (folder / SOURCE).is_file():
        return None

    recording = folder / RECORDING
    with RECORDING_LOCK:
        if not recording.is_file():
            half = folder / f"half-{RECORDING}"
            sound = ["-vn", "-map_metadata", -1, "-ac", 1, "-ar", 44100, "-b:a", "192k"]
            run_ffmpeg("-i", folder / SOURCE, *sound, half)
            half.replace(recording)
    return recording
