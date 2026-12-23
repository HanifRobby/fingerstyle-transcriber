import json
from itertools import pairwise

from fingerstyle_transcriber.arrangement import BASS, HIT, INNER, MELODY
from fingerstyle_transcriber.fretboard import STRING_COUNT
from fingerstyle_transcriber.lead_sheet import STEPS_PER_BEAT
from fingerstyle_transcriber.notation import STRING_NAMES, bar_lines, chord_names, voice_notes

TAB_DATA = "tab_data.json"
ROLES = {MELODY: "melody", BASS: "bass", INNER: "accompaniment", HIT: "hit"}


def write_tab_data(arrangement, sheet, summary, grid, folder):
    facts = ("shapes", "tuning", "capo", "transpose", "capo_matching_recording", "highest_fret")
    content = {
        **{name: summary[name] for name in facts},
        "hand_moves": sum(summary["position_shifts_per_bar"]),
        "hits": summary["hits"],
        "moved_phrases": summary["moved_phrases"],
        "strings": [STRING_NAMES[pitch] for pitch in reversed(sheet.guitar.tuning)],
        "hardest_bars": list(dict.fromkeys(m["bar"] for m in summary["hardest_moments"])),
        "bars": describe_bars(arrangement, sheet, grid),
    }
    (folder / TAB_DATA).write_text(json.dumps(content), encoding="utf-8")


def describe_bars(arrangement, sheet, grid):
    song = arrangement.song
    sections = dict(sheet.sections)
    names = sorted(chord_names(song, sheet).items())
    written = [
        (start, end, note)
        for is_melody in (True, False)
        for start, end, group in voice_notes(arrangement, is_melody)
        for note in group
    ]

    bars = []
    for left, right in pairwise(bar_lines(song)):
        notes = sorted(
            (describe_note(*note, left, right) for note in written if is_inside(note, left, right)),
            key=lambda note: (note["at"], note["string"]),
        )
        frets = [note["fret"] for note in notes if note["fret"]]
        count, unit = song.meter(left)
        frame = frame_bar(
            grid,
            song.first_bar + song.bar_index(left),
            left + song.recording_step,
            right + song.recording_step,
            f"{count}/{unit}",
            sections.get(left),
        )
        bars.append(
            frame
            | {
                "chords": describe_chords(names, left, right),
                "lowest_fret": min(frets, default=None),
                "highest_fret": max(frets, default=None),
                "notes": notes,
            }
        )
    return bars


def frame_bar(grid, number, left, right, meter, section):
    beats = [round(offset * STEPS_PER_BEAT) for offset in grid.beat_offsets]
    times = [left, *(beat for beat in beats if left < beat < right)]
    return {
        "number": number,
        "start": round(grid.seconds(left), 3),
        "end": round(grid.seconds(right), 3),
        "length": right - left,
        "meter": meter,
        "beats": [{"at": step - left, "time": round(grid.seconds(step), 3)} for step in times],
        "section": section,
    }


def is_inside(note, left, right):
    start, end, _ = note
    return start < right and end > left


def describe_note(start, end, note, left, right):
    first = max(start, left)
    return {
        "at": first - left,
        "length": min(end, right) - first,
        "string": STRING_COUNT - note.string,
        "fret": None if note.role == HIT else note.fret,
        "role": ROLES[note.role],
        "tied": start < left,
    }


def describe_chords(names, left, right):
    earlier = [name for start, name in names if start < left]
    chords = [
        {"at": start - left, "name": name, "continues": False}
        for start, name in names
        if left <= start < right
    ]
    if earlier and not (chords and chords[0]["at"] == 0):
        chords.insert(0, {"at": 0, "name": earlier[-1], "continues": True})
    return chords
