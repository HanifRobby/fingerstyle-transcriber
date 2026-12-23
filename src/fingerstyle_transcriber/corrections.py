import json
import re
from dataclasses import asdict, dataclass, replace
from itertools import pairwise

import numpy as np
import pretty_midi
from mir_eval import chord as chord_labels

from fingerstyle_transcriber.choices import (
    NO_CHOICES,
    change_chords,
    chosen_octaves,
    describe_choices,
    read_choices,
)
from fingerstyle_transcriber.chord_names import chord_pitches, read_key, respell
from fingerstyle_transcriber.lead_sheet import read_grid, read_melody, read_rows
from fingerstyle_transcriber.percussion import describe_hits, find_hits
from fingerstyle_transcriber.tools import SAMPLE_RATE, clock

VOCAL_OCTAVES = -1
CHORD_VELOCITY = 48

SPECTRUM_SIZE = 1 << 15
PHRASE_GAP_SECONDS = 1.0
SHORTEST_PHRASE = 4
SURE_AGREEMENT = 0.7
LISTED_TIMES = 8
LINE_AGREEMENT = 0.6

MAJOR_SCALE = (0, 2, 4, 5, 7, 9, 11)
KEY_MARGIN = 0.15
SHORTEST_KEY_SECONDS = 8
KEY_PATTERN = re.compile(r"(\d+)=([A-G][#b]?)(m?)")


@dataclass(frozen=True)
class Phrase:
    start: float
    end: float
    count: int
    octaves: int
    agreement: float | None


def is_sure(phrase, line):
    needed = {"vocal": 0.5, "instrumental": SURE_AGREEMENT}[line]
    return phrase.agreement is not None and phrase.agreement >= needed


def shift_melody(notes, octaves):
    return [(start, end, pitch + 12 * octaves) for start, end, pitch in notes]


def octave_evidence(samples, notes):
    def level(start, end, frequency):
        window = samples[max(0, int(start * SAMPLE_RATE)) : int(end * SAMPLE_RATE)]
        if len(window) < SAMPLE_RATE // 25:
            return np.nan
        size = SPECTRUM_SIZE / SAMPLE_RATE
        spectrum = np.abs(np.fft.rfft(window * np.hanning(len(window)), SPECTRUM_SIZE))
        peak = spectrum[int(frequency * 0.98 * size) : int(frequency * 1.02 * size) + 2].max()
        return 20 * np.log10(peak / len(window) + 1e-9)

    evidence = []
    for start, end, pitch in notes:
        written = pretty_midi.note_number_to_hz(pitch)
        sounding = (start + 0.02, min(max(end, start + 0.15), start + 0.5))
        at_pitch = level(*sounding, written)
        half, one_and_half = (level(*sounding, written * ratio) for ratio in (0.5, 1.5))
        before = level(start - 0.15, start - 0.01, written * 1.5)
        rise = np.clip(one_and_half - before, -10, 20)
        evidence.append(half - at_pitch + 0.3 * (one_and_half - at_pitch) + 0.8 * rise + 4)

    return np.array(evidence)


def split_phrases(notes):
    breaks = [
        index
        for index, (before, after) in enumerate(pairwise(notes), 1)
        if after[0] - before[1] > PHRASE_GAP_SECONDS
    ]
    return [slice(a, b) for a, b in pairwise([0, *breaks, len(notes)])]


def share_written_high(evidence):
    usable = evidence[np.isfinite(evidence)]
    return float((usable > 0).mean()) if len(usable) else None


def decide_octaves(notes, evidence):
    line_share = share_written_high(evidence)
    usual = -1 if line_share is not None and line_share >= LINE_AGREEMENT else 0
    phrases = []

    for part in split_phrases(notes):
        votes = evidence[part]
        share = share_written_high(votes)
        octaves = usual
        if np.isfinite(votes).sum() >= SHORTEST_PHRASE:
            if share >= SURE_AGREEMENT:
                octaves = -1
            elif share <= 1 - SURE_AGREEMENT:
                octaves = 0
        agreement = None if share is None else share if octaves else 1 - share
        start, end = notes[part][0][0], notes[part][-1][1]
        phrases.append(Phrase(start, end, part.stop - part.start, octaves, agreement))

    return merge_phrases(phrases)


def merge_phrases(phrases):
    merged = []
    for phrase in phrases:
        last = merged[-1] if merged else None
        if last is None or last.octaves != phrase.octaves:
            merged.append(phrase)
            continue

        count = last.count + phrase.count
        known = [p for p in (last, phrase) if p.agreement is not None]
        agreement = (
            sum(p.agreement * p.count for p in known) / sum(p.count for p in known)
            if known
            else None
        )
        merged[-1] = replace(last, end=phrase.end, count=count, agreement=agreement)
    return merged


def pitch_class_shares(rows, start, end, classes_of):
    weights = np.zeros(12)
    for left, right, value in rows:
        overlap = min(end, right) - max(start, left)
        if overlap > 0:
            weights[classes_of(value)] += overlap
    return weights / weights.sum() if weights.any() else None


def chord_classes(label):
    if label == "N":
        return []
    root, intervals, _ = chord_labels.encode(label)
    return [(root + int(step)) % 12 for step in np.flatnonzero(intervals)]


def scale_fit(shares, tonic):
    return sum(shares[(tonic + step) % 12] for step in MAJOR_SCALE)


def major_tonic(label):
    tonic, mode = label.split(":")
    return (chord_labels.pitch_class_to_semitone(tonic) + 3 * (mode == "minor")) % 12


def label_key(tonic, mode):
    names = ("C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
    minor_names = ("A", "Bb", "B", "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#")
    return f"{(minor_names if mode == 'minor' else names)[tonic]}:{mode}"


def correct_keys(keys, sections, chords, melody):
    edges = sorted({edge for start, end, _ in [*keys, *sections] for edge in (start, end)})
    edges = [edge for edge in edges if keys[0][0] <= edge <= keys[-1][1]]
    used = {major_tonic(label) for _, _, label in keys}
    corrected, changes = [], []

    for start, end in pairwise(edges):
        label = next(name for left, _, name in reversed(keys) if left <= start)
        harmony = pitch_class_shares(chords, start, end, chord_classes)
        line = pitch_class_shares(melody, start, end, lambda pitch: pitch % 12)
        now = label

        if harmony is not None and line is not None and end - start >= SHORTEST_KEY_SECONDS:

            def fits(tonic, harmony=harmony, line=line):
                return np.array([scale_fit(harmony, tonic), scale_fit(line, tonic)])

            best = max(range(12), key=lambda t, fits=fits: (round(fits(t).sum(), 2), t in used))
            before, after = fits(major_tonic(label)), fits(best)
            if (after - before).min() >= KEY_MARGIN:
                now = label_key(best, label.split(":")[1])
                change = {"start": start, "end": end, "was": label, "now": now}
                for index, name in enumerate(("chord_notes_in_key", "melody_notes_in_key")):
                    change[name] = [round(float(fit[index]), 2) for fit in (before, after)]
                changes.append(change)

        if corrected and corrected[-1][2] == now:
            corrected[-1] = (corrected[-1][0], end, now)
        else:
            corrected.append((start, end, now))

    return corrected, changes


def parse_keys(text):
    keys = []
    for item in text.split(","):
        match = KEY_PATTERN.fullmatch(item.strip())
        if match is None:
            keys = []
            break
        bar, tonic, minor = match.groups()
        keys.append((int(bar), f"{tonic}:{'minor' if minor else 'major'}"))

    bars = [bar for bar, _ in keys]
    if not keys or bars[0] != 1 or bars != sorted(set(bars)):
        raise ValueError("write keys as bar=key from bar 1 on, for example 1=B,18=F#m,30=B")
    return keys


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join("\t".join(map(str, row)) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def describe_line(line, report):
    source, phrases = report[line]["source"], report[line]["phrases"]
    if not phrases:
        return [f"{line}: no notes"]

    lines = []
    for phrase in phrases:
        moved = {0: "kept as written", -1: "moved one octave down"}.get(
            phrase["octaves"], f"moved {phrase['octaves']:+d} octaves"
        )
        text = f"{line} {clock(phrase['start'])}-{clock(phrase['end'])}: {moved}"
        if source != "automatic":
            text += f", {source}"
        elif phrase["agreement"] is None:
            text += ", not checked against the audio"
        else:
            text += f", the audio agrees for {phrase['agreement']:.0%} of the notes"
            text += "" if phrase["sure"] else " - NOT SURE, please listen"
        lines.append(text)
    return lines


def describe_corrections(report):
    lines = [*describe_line("vocal", report), *describe_line("instrumental", report)]
    keys = report["keys"]
    names = ", ".join(f"{name.replace(':', ' ')} from {clock(a)}" for a, _, name in keys["keys"])
    lines.append(f"keys: {names} ({keys['source']})")
    for change in keys["changes"]:
        lines.append(
            f"key {clock(change['start'])}-{clock(change['end'])}: "
            f"{change['was']} changed to {change['now']}, chord notes in the key "
            "{:.0%} -> {:.0%}, melody {:.0%} -> {:.0%}".format(
                *change["chord_notes_in_key"], *change["melody_notes_in_key"]
            )
        )
    if "choices" in report:
        lines.append(f"changed on the Check page: {describe_choices(report['choices'])}")
    if "hits" in report:
        lines.append(describe_hits(report["hits"]))
    for line in ("instrumental", "vocal"):
        times = [clock(n["start"]) for n in report["left_out_notes"] if n["line"] == line]
        if times:
            listed = ", ".join(list(dict.fromkeys(times))[:LISTED_TIMES])
            lines.append(
                f"left out {len(times)} {line} notes that overlap the melody, at {listed}"
                + (", ... (all in corrections.json)" if len(set(times)) > LISTED_TIMES else "")
            )
    return "\n".join(lines)


def settings_by_hand(folder):
    report = json.loads((folder / "corrections.json").read_text(encoding="utf-8"))
    settings = {
        line: report[line]["phrases"][0]["octaves"]
        for line in ("vocal", "instrumental")
        if report[line]["source"] != "automatic" and report[line]["phrases"]
    }
    if report["keys"]["source"] != "automatic":
        grid = read_grid(folder / "model")
        bars = {grid.times[beat]: bar for bar, beat in enumerate(grid.bar_starts, 1)}
        settings["keys"] = [(bars[start], name) for start, _, name in report["keys"]["keys"]]
    return settings


def spell_chord(piece, keys):
    if not piece.is_chosen:
        return piece.label
    names = [name for start, _, name in keys if start <= float(piece.start_time) + 0.01]
    return respell(piece.label, read_key(names[-1] if names else keys[0][2]))


def change_chord_notes(track, piece):
    start, end = float(piece.start_time), float(piece.end_time)
    kept = []
    for note in track.notes:
        for left, right in ((note.start, min(note.end, start)), (max(note.start, end), note.end)):
            if right - left > 0.01:
                kept.append(pretty_midi.Note(note.velocity, note.pitch, left, right))
    pitches = chord_pitches(piece.label)
    if end > start:
        kept += [pretty_midi.Note(CHORD_VELOCITY, pitch, start, end) for pitch in pitches]
    track.notes = kept


def write_corrections(folder, samples, vocal=None, instrumental=None, keys=None):
    model = folder / "model"
    grid = read_grid(model)
    choices = read_choices(folder)

    def read_spans(name, kind=str):
        return [(float(a), float(b), kind(value)) for a, b, value in read_rows(model / name)]

    report, shifts = {}, {}
    chosen = {"vocal": vocal, "instrumental": instrumental}
    for line, octaves in chosen.items():
        notes = read_spans(f"melody_{line}.lab", int)
        evidence = octave_evidence(samples, notes) if samples is not None and notes else None
        if not notes:
            phrases = []
        elif octaves is not None:
            phrases = [Phrase(notes[0][0], notes[-1][1], len(notes), octaves, None)]
        elif line == "vocal":
            share = None if evidence is None else share_written_high(evidence)
            phrases = [Phrase(notes[0][0], notes[-1][1], len(notes), VOCAL_OCTAVES, share)]
        else:
            phrases = decide_octaves(notes, evidence)

        moves = [(p.start, chosen_octaves(choices, line, asdict(p))) for p in phrases]
        shifts[line] = lambda start, moves=tuple(moves): next(
            (octaves for first, octaves in reversed(moves) if first <= start + 0.01), 0
        )
        report[line] = {
            "source": "automatic" if octaves is None else "set by hand",
            "phrases": [asdict(phrase) | {"sure": is_sure(phrase, line)} for phrase in phrases],
        }
        moved = [shift_melody([note], shifts[line](note[0]))[0] for note in notes]
        write_rows(folder / f"melody_{line}.lab", moved)

    raw_keys = read_spans("notation/song_keys.txt")
    if keys is None and not raw_keys:
        raise ValueError("the model found no key; set it by hand, for example --keys 1=C")
    if keys is None:
        melody = read_spans("melody_vocal.lab", int) + read_spans("melody_instrumental.lab", int)
        sections = read_spans("notation/song_structures.txt")
        chords = read_spans("notation/song_chords.txt")
        final_keys, changes = correct_keys(raw_keys, sections, chords, melody)
    else:
        if keys[-1][0] > len(grid.bar_starts):
            raise ValueError(f"the song has {len(grid.bar_starts)} bars")
        starts = [grid.times[grid.bar_starts[bar - 1]] for bar, _ in keys]
        ends = [*starts[1:], grid.times[-1]]
        final_keys = [(a, b, name) for a, b, (_, name) in zip(starts, ends, keys, strict=True)]
        changes = []
    report["keys"] = {
        "source": "automatic" if keys is None else "set by hand",
        "keys": [list(key) for key in final_keys],
        "changes": changes,
    }

    if choices != NO_CHOICES:
        report["choices"] = choices
    if choices["key"]:
        final_keys = [(final_keys[0][0], final_keys[-1][1], choices["key"])]
    write_rows(folder / "notation/song_keys.txt", final_keys)
    for name in ("song_beats.txt", "song_structures.txt"):
        write_rows(folder / "notation" / name, read_rows(model / "notation" / name))
    chords = change_chords(grid, read_rows(model / "notation/song_chords.txt"), choices)
    write_rows(
        folder / "notation/song_chords.txt",
        [(chord.start_time, chord.end_time, spell_chord(chord, final_keys)) for chord in chords],
    )

    _, left_out = read_melody(folder, grid.sixteenth)
    report["left_out_notes"] = [
        {"start": round(grid.seconds(start), 2), "pitch": pitch, "line": line}
        for start, _, pitch, line in left_out
    ]

    if samples is not None:
        report["hits"] = find_hits(samples, read_grid(folder))

    midi = pretty_midi.PrettyMIDI(str(model / "transcription.mid"))
    for track in midi.instruments:
        line = {"Vocal": "vocal", "Ins": "instrumental"}.get(track.name)
        for note in track.notes if line else ():
            note.pitch += 12 * shifts[line](note.start)
        for chord in chords if track.name == "Chords" else ():
            if chord.is_changed:
                change_chord_notes(track, chord)
    midi.write(str(folder / "transcription.mid"))

    (folder / "corrections.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
