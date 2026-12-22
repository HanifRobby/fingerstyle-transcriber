from collections import Counter
from itertools import pairwise

from fingerstyle_transcriber.arrangement import BASS, MELODY, STEPS_PER_BEAT
from fingerstyle_transcriber.fretboard import STRING_COUNT


def sounding_at(notes, step):
    return [note for note in notes if note.start <= step < note.end]


def find_violations(arrangement, limits):
    song, guitar, notes = arrangement.song, arrangement.guitar, arrangement.notes
    violations = []

    def report(rule, step):
        violations.append((rule, step))

    for step in sorted({note.start for note in notes}):
        sounding = sounding_at(notes, step)
        fretted = [note for note in sounding if note.fret > 0]
        plucked = [note for note in notes if note.start == step]
        melody = [note.pitch for note in plucked if note.role == MELODY]

        if len({note.string for note in sounding}) < len(sounding):
            report("two notes on one string", step)
        if len({note.finger for note in fretted}) > limits.fretting_fingers:
            report("too many fingers", step)
        if len(plucked) > limits.plucked_strings:
            report("too many plucked strings", step)
        if not limits.fits_span([note.fret for note in fretted], guitar.capo):
            report("fret span or last fret", step)
        if any(note.pitch != guitar.pitch(note.string, note.fret) for note in sounding):
            report("pitch does not match string and fret", step)
        if melody and any(n.pitch >= melody[0] for n in sounding if n.role != MELODY):
            report("melody is not the highest note", step)

        for finger in {note.finger for note in fretted}:
            held = [note for note in fretted if note.finger == finger]
            strings = [note.string for note in held]
            crosses_open_string = any(
                note.fret == 0 and min(strings) < note.string < max(strings) for note in sounding
            )
            is_barre = finger == 1 and not crosses_open_string
            if finger == 0 or len({note.fret for note in held}) > 1:
                report("one finger on two frets", step)
            elif len(held) > 1 and not is_barre:
                report("one finger on two strings", step)

    for (start, before), (end, after) in pairwise(arrangement.hands):
        shift = abs(after.position - before.position)
        if shift > limits.largest_shift(song.seconds(end - start)):
            report("position shift is too fast", end)
        for note in sounding_at(notes, end):
            if (after.frets[note.string], after.fingers[note.string]) != (note.fret, note.finger):
                report("ringing note is not held", end)

    return violations


def missing_melody(arrangement):
    played = {(n.start, n.end, n.pitch) for n in arrangement.notes if n.role == MELODY}
    return [n for n in arrangement.song.melody if (n.start, n.end, n.pitch) not in played]


def bar_and_beat(song, step):
    bar, position = divmod(step, song.steps_per_bar)
    return bar + 1, 1 + position / STEPS_PER_BEAT


def hardest_moments(arrangement, count=3):
    song = arrangement.song
    moments = []

    for (start, before), (step, after) in pairwise(arrangement.hands):
        shift = abs(after.position - before.position)
        held = set(zip(range(STRING_COUNT), before.frets, before.fingers, strict=True))
        target = set(zip(range(STRING_COUNT), after.frets, after.fingers, strict=True))
        placed = sum(finger > 0 for _, _, finger in target - held)
        fretted = [fret for fret in after.frets if fret > 0]
        span = max(fretted) - min(fretted) if fretted else 0
        effort = (shift + placed) / song.seconds(step - start) + span
        moments.append((round(effort, 1), step, shift, placed, span))

    return sorted(moments, reverse=True)[:count]


def measure(arrangement, limits):
    song, notes = arrangement.song, arrangement.notes
    violations = find_violations(arrangement, limits)
    bass = [note for note in notes if note.role == BASS]
    matching_bass = 0
    for note in bass:
        chord = next(c for c in song.chords if c.start <= note.start < c.end)
        lowest = min(n.pitch for n in sounding_at(notes, note.start))
        matching_bass += note.pitch % 12 == chord.bass and note.pitch == lowest

    coverage = []
    for chord in song.chords:
        if chord.end <= 0:
            continue
        heard = {n.pitch % 12 for n in notes if n.start < chord.end and n.end > chord.start}
        coverage.append(len(chord.tones & heard) / len(chord.tones))

    shifts = [
        (step, abs(after.position - before.position))
        for (_, before), (step, after) in pairwise(arrangement.hands)
    ]
    shifts_per_bar = Counter(step // song.steps_per_bar for step, shift in shifts if shift)
    onsets = Counter(note.start // STEPS_PER_BEAT for note in notes if note.start >= 0)
    beats = song.end // STEPS_PER_BEAT

    return {
        "cost": round(arrangement.cost, 1),
        "melody_notes": len(song.melody),
        "melody_notes_kept": len(song.melody) - len(missing_melody(arrangement)),
        "bass_notes": len(bass),
        "bass_notes_matching": matching_bass,
        "chord_tone_coverage": [round(share, 2) for share in coverage],
        "mean_chord_tone_coverage": round(sum(coverage) / len(coverage), 3),
        "rule_violations": len(violations),
        "shortened_notes": arrangement.shortened,
        "position_shifts_per_bar": [
            shifts_per_bar[bar] for bar in range(song.end // song.steps_per_bar)
        ],
        "largest_shift": max(shift for _, shift in shifts),
        "highest_fret": max(note.fret for note in notes),
        "notes_per_beat_mean": round(sum(onsets.values()) / beats, 2),
        "notes_per_beat_max": max(onsets.values()),
        "melody_range": [min(n.pitch for n in song.melody), max(n.pitch for n in song.melody)],
        "hardest_moments": [
            {
                "bar": bar_and_beat(song, step)[0],
                "beat": bar_and_beat(song, step)[1],
                "effort": effort,
                "shift": shift,
                "placed_fingers": placed,
                "span": span,
            }
            for effort, step, shift, placed, span in hardest_moments(arrangement)
        ],
    }
