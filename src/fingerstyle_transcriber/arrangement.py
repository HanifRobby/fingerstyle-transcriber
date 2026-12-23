from bisect import bisect_right
from dataclasses import dataclass, field, replace
from itertools import pairwise, product

import numpy as np

from fingerstyle_transcriber.fretboard import (
    BARRE_SHAPE,
    STRING_COUNT,
    UNFAMILIAR_SHAPE,
    UNUSED,
    Grip,
    Guitar,
    PlayabilityLimits,
    fingerings,
    shape_kind,
)

STEPS_PER_BEAT = 4
STEPS_PER_EIGHTH = 2
MELODY, BASS, INNER, HIT = "melody", "bass", "inner", "hit"
THUMB_STRINGS = (1, 0, 2)
NO_CHORD = "N"
NO_FINGERING = "no fingering"
SHIFT_TOO_FAST = "the hand cannot move fast enough"
UNHURRIED_SECONDS = 60
BARS_PER_HIT = 8


@dataclass(frozen=True)
class ArrangerSettings:
    limits: PlayabilityLimits = field(default_factory=PlayabilityLimits)

    shift_cost_per_fret: float = 1.0
    finger_cost: float = 0.2
    placement_cost: float = 0.2
    stretch_cost_per_fret: float = 0.4
    comfortable_span: int = 2
    barre_cost: float = 0.5
    barre_shape_cost: float = 1.0
    unfamiliar_shape_cost: float = 2.0
    high_position_cost_per_fret: float = 0.15
    comfortable_fret: int = 7
    open_string_bonus: float = 0.3
    kept_shape_bonus: float = 0.5

    missing_inner_note_cost: float = 1.5
    missing_chord_tone_cost: float = 1.0
    repeated_fill_cost: float = 0.8
    changed_repeat_cost: float = 2.0
    split_melody_step_cost: float = 1.5
    melody_step_interval: int = 2
    shortened_note_cost: float = 3.0
    silent_bass_cost_per_step: float = 0.7
    high_bass_cost_per_semitone: float = 0.08
    lowest_open_pitch: int = 40
    muddy_interval_cost: float = 1.0
    muddy_below_pitch: int = 52
    muddy_interval: int = 5

    bass_strings: int = 4
    lowest_inner_string: int = 2
    lowest_fill_ceiling: int = 57
    downbeat_inner_notes: int = 2
    chord_change_inner_notes: int = 1
    closing_inner_notes: int = 3
    busy_melody_onsets_per_beat: int = 3
    grips_per_position: int = 3
    grips_per_event: int = 300


@dataclass(frozen=True)
class MelodyNote:
    start: int
    end: int
    pitch: int
    line: str = "vocal"


@dataclass(frozen=True)
class Chord:
    start: int
    end: int
    root: int
    kind: str
    tones: frozenset
    bass: int

    def transposed(self, semitones):
        return replace(
            self,
            root=(self.root + semitones) % 12,
            tones=frozenset((tone + semitones) % 12 for tone in self.tones),
            bass=(self.bass + semitones) % 12,
        )


@dataclass(frozen=True)
class Song:
    melody: tuple
    chords: tuple
    end: int
    bpm: float
    first_bar: int = 1
    recording_step: int = 0
    bars: tuple = ()
    meters: tuple = ()
    hits: tuple = ()

    @property
    def bar_edges(self):
        return self.bars or tuple(range(0, self.end + 1, 4 * STEPS_PER_BEAT))

    def bar_index(self, step):
        return bisect_right(self.bar_edges, step) - 1

    def bar_position(self, step):
        index = self.bar_index(step)
        edges = self.bar_edges
        return step - edges[index] if index >= 0 else step + edges[1] - edges[0]

    def bar_length(self, step):
        index = min(max(0, self.bar_index(step)), len(self.bar_edges) - 2)
        return self.bar_edges[index + 1] - self.bar_edges[index]

    def meter(self, step):
        index = min(max(0, self.bar_index(step)), len(self.bar_edges) - 2)
        count, unit = (self.meters[index] if self.meters else "4/4").split("/")
        return int(count), int(unit)

    def seconds(self, steps):
        return steps * 60 / self.bpm / STEPS_PER_BEAT

    def transposed(self, semitones):
        return replace(
            self,
            melody=tuple(replace(n, pitch=n.pitch + semitones) for n in self.melody),
            chords=tuple(chord.transposed(semitones) for chord in self.chords),
        )


@dataclass(frozen=True)
class Event:
    step: int
    chord: Chord
    melody: MelodyNote | None
    ceiling: int
    bass_onset: bool
    inner_notes: int
    slot: int

    @property
    def melody_onset(self):
        return self.melody is not None and self.melody.start == self.step

    @property
    def is_accompanied(self):
        return self.bass_onset or self.inner_notes > 0

    @property
    def melody_pitch(self):
        return self.melody.pitch if self.melody else None


@dataclass(frozen=True)
class GuitarNote:
    start: int
    end: int
    string: int
    fret: int
    finger: int
    pitch: int
    role: str


@dataclass(frozen=True)
class Arrangement:
    song: Song
    guitar: Guitar
    notes: tuple
    hands: tuple
    cost: float
    shortened: tuple


def without_empty_end(arrangement):
    song = arrangement.song
    last = max(note.end for note in arrangement.notes)
    end = next(edge for edge in song.bar_edges if edge >= last)
    bars = tuple(edge for edge in song.bar_edges if edge <= end)
    chords = tuple(replace(c, end=min(c.end, end)) for c in song.chords if c.start < end)
    trimmed = replace(song, chords=chords, end=end, bars=bars, meters=song.meters[: len(bars) - 1])
    return replace(arrangement, song=trimmed)


def count_hits(arrangement):
    return sum(note.role == HIT for note in arrangement.notes)


def with_hits(arrangement):
    played = with_every_hit(arrangement)
    bars = len(arrangement.song.bar_edges) - 1
    return arrangement if count_hits(played) * BARS_PER_HIT < bars else played


def with_every_hit(arrangement):
    guitar, notes = arrangement.guitar, list(arrangement.notes)

    for step in arrangement.song.hits:
        is_taken = any(note.start == step and note.string in THUMB_STRINGS for note in notes)
        if is_taken or step >= arrangement.song.end:
            continue
        ringing = [note for note in notes if note.start < step < note.end]
        held = {note.string for note in ringing if note.role == MELODY}
        bass = [note.string for note in notes if note.role == BASS and note.start < step][-1:]
        string = next(
            (s for s in (*bass, *THUMB_STRINGS) if s in THUMB_STRINGS and s not in held), None
        )
        if string is None:
            continue

        stopped = {note for note in ringing if note.string in THUMB_STRINGS and note.role != MELODY}
        notes = [replace(note, end=step) if note in stopped else note for note in notes]
        later = [note.start for note in notes if note.string == string and note.start > step]
        end = min([step + STEPS_PER_EIGHTH, *later])
        notes.append(GuitarNote(step, end, string, 0, 0, guitar.pitch(string, 0), HIT))

    return replace(arrangement, notes=tuple(notes))


def hits_on_hand_shifts(arrangement):
    shifts = {
        step
        for (_, before), (step, after) in pairwise(arrangement.hands)
        if before.position != after.position
    }
    return sum(note.role == HIT and note.start in shifts for note in arrangement.notes)


def strong_steps(bar_length):
    half = bar_length // 2
    return half if half % STEPS_PER_BEAT == 0 else bar_length


def plan_events(song, settings):
    onsets = [n.start for n in song.melody]
    last_bar = song.bar_edges[-2]
    closing_step = last_bar if max(onsets) < last_bar else song.end
    steps = sorted({*onsets, *range(0, min(song.end, closing_step + 1), STEPS_PER_EIGHTH)})
    changes = {chord.start for chord in song.chords}
    events = []

    for step in steps:
        chord = next(c for c in song.chords if c.start <= step < c.end)
        melody = next((n for n in song.melody if n.start <= step < n.end), None)
        previous = [n for n in song.melody if n.start <= step]
        ceiling = (previous or song.melody)[-1 if previous else 0].pitch
        if melody is None:
            ceiling = max(ceiling, settings.lowest_fill_ceiling)
        has_accompaniment = step >= 0 and step % STEPS_PER_EIGHTH == 0 and len(chord.tones) > 0
        bass_onset = has_accompaniment and (
            step in changes or song.bar_position(step) % strong_steps(song.bar_length(step)) == 0
        )

        beat = step - song.bar_position(step) % STEPS_PER_BEAT
        busy = (
            sum(beat <= onset < beat + STEPS_PER_BEAT for onset in onsets)
            >= settings.busy_melody_onsets_per_beat
        )
        inner_notes = 0
        if has_accompaniment:
            if step == closing_step:
                inner_notes = settings.closing_inner_notes
            elif song.bar_position(step) == 0:
                inner_notes = settings.downbeat_inner_notes
            elif step in changes:
                inner_notes = settings.chord_change_inner_notes
            elif not bass_onset and step not in onsets:
                inner_notes = 1
            inner_notes = max(0, inner_notes - busy)

        slot = (step - chord.start) // STEPS_PER_EIGHTH
        events.append(Event(step, chord, melody, ceiling, bass_onset, inner_notes, slot))

    return events


def candidate_grips(event, with_bass, guitar, settings):
    chord, melody_pitch, ceiling = event.chord, event.melody_pitch, event.ceiling
    limits = settings.limits
    open_pitches = [guitar.pitch(string, 0) for string in range(STRING_COUNT)]
    last_fret = limits.last_fret - guitar.capo

    bass_places = [(UNUSED, 0)]
    if with_bass:
        bass_places = [
            (string, fret)
            for string in range(settings.bass_strings)
            for fret in range(last_fret + 1)
            if (open_pitches[string] + fret) % 12 == chord.bass
        ]
    melody_places = [(UNUSED, 0)]
    if melody_pitch is not None:
        melody_places = [
            (string, melody_pitch - open_pitch)
            for string, open_pitch in enumerate(open_pitches)
            if 0 <= melody_pitch - open_pitch <= last_fret
        ]

    grips = []
    for (bass, bass_fret), (top, top_fret) in product(bass_places, melody_places):
        outer = [fret for fret in (bass_fret, top_fret) if fret]
        if not limits.fits_span(outer, guitar.capo):
            continue
        if bass != UNUSED and top != UNUSED and bass >= top:
            continue

        floor = open_pitches[bass] + bass_fret if bass != UNUSED else 0
        if floor >= ceiling:
            continue

        first = max(bass + 1, 0 if bass != UNUSED else settings.lowest_inner_string)
        last = top if top != UNUSED else STRING_COUNT
        choices = [
            [UNUSED]
            + [
                fret
                for fret in range(last_fret + 1)
                if (open_pitches[string] + fret) % 12 in chord.tones
                and floor < open_pitches[string] + fret < ceiling
                and (fret == 0 or limits.fits_span([*outer, fret], guitar.capo))
            ]
            for string in range(first, last)
        ]
        for inner in product(*choices):
            pitches = [
                open_pitches[string] + fret
                for string, fret in enumerate(inner, first)
                if fret != UNUSED
            ]
            if pitches != sorted(set(pitches)):
                continue
            if not limits.fits_span([*outer, *(f for f in inner if f > 0)], guitar.capo):
                continue

            frets = [UNUSED] * STRING_COUNT
            frets[first : first + len(inner)] = inner
            if bass != UNUSED:
                frets[bass] = bass_fret
            if top != UNUSED:
                frets[top] = top_fret

            for fingers, position in fingerings(tuple(frets)):
                positions = range(1, last_fret + 1) if position is None else [position]
                grips += [Grip(tuple(frets), fingers, p, bass, top) for p in positions]

    return grips


def grip_cost(grip, event, guitar, settings):
    fretted = [fret for fret in grip.frets if fret > 0]
    pitches = [guitar.pitch(s, fret) for s, fret in enumerate(grip.frets) if fret != UNUSED]
    accompaniment = tuple(
        (string, fret)
        for string, fret in enumerate(grip.frets)
        if fret != UNUSED and string != grip.melody
    )

    cost = settings.finger_cost * len(set(grip.fingers) - {0})
    cost += settings.barre_cost * grip.is_barre
    if fretted:
        span = max(fretted) - min(fretted)
        cost += settings.stretch_cost_per_fret * max(0, span - settings.comfortable_span)
        height = max(fretted) + guitar.capo - settings.comfortable_fret
        cost += settings.high_position_cost_per_fret * max(0, height)
    kind = shape_kind(accompaniment)
    cost += settings.barre_shape_cost * (kind == BARRE_SHAPE)
    cost += settings.unfamiliar_shape_cost * (kind == UNFAMILIAR_SHAPE)

    if event.is_accompanied:
        covered = {pitch % 12 for pitch in pitches}
        cost += settings.missing_chord_tone_cost * len(event.chord.tones - covered)
    if event.bass_onset:
        height = pitches[0] - settings.lowest_open_pitch
        cost += settings.high_bass_cost_per_semitone * max(0, height)
    crowded = (
        low < settings.muddy_below_pitch and high - low < settings.muddy_interval
        for low, high in zip(pitches, pitches[1:], strict=False)
    )
    return cost + settings.muddy_interval_cost * sum(crowded)


def rank_grips(event, with_bass, guitar, settings):
    scored = sorted(
        (
            (grip_cost(grip, event, guitar, settings), grip)
            for grip in candidate_grips(event, with_bass, guitar, settings)
        ),
        key=lambda scored_grip: scored_grip[0],
    )
    kept, seen = [], {}

    for cost, grip in scored:
        outline = tuple(
            (string, grip.frets[string], grip.fingers[string]) if string != UNUSED else None
            for string in (grip.bass, grip.melody)
        )
        key = (*outline, grip.position)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] <= settings.grips_per_position:
            kept.append((cost, grip))

    return kept[: settings.grips_per_event]


def plucked_inner(grip, event):
    inner = grip.inner
    if event.inner_notes >= len(inner):
        return inner
    if event.inner_notes == 1:
        return [inner[event.slot % len(inner)]]
    return inner[len(inner) - event.inner_notes :]


class Candidates:
    def __init__(self, event, guitar, settings, cache):
        self.event = event
        scored = []
        bass_choices = (True, False) if event.chord.tones else (False,)
        for with_bass in (True,) if event.bass_onset else bass_choices:
            chord = (event.chord.tones, event.chord.bass)
            kind = (event.bass_onset, event.is_accompanied, with_bass)
            key = (*chord, event.melody_pitch, event.ceiling, *kind)
            if key not in cache:
                cache[key] = rank_grips(event, with_bass, guitar, settings)
            scored += cache[key]

        self.grips = [grip for _, grip in scored]
        self.plucked = [plucked_inner(grip, event) for grip in self.grips]
        missing = [event.inner_notes - len(strings) for strings in self.plucked]
        self.costs = np.array([cost for cost, _ in scored], dtype=float)
        self.costs += settings.missing_inner_note_cost * np.array(missing)

        self.frets = np.array([g.frets for g in self.grips]).reshape(-1, STRING_COUNT)
        self.fingers = np.array([g.fingers for g in self.grips]).reshape(-1, STRING_COUNT)
        self.positions = np.array([g.position for g in self.grips])
        self.bass = self._mask([[g.bass] if g.bass != UNUSED else [] for g in self.grips])
        self.melody = self._mask([[g.melody] if g.melody != UNUSED else [] for g in self.grips])
        self.inner = self._mask(self.plucked)

        sounding = self.bass * event.bass_onset | self.melody * event.melody_onset | self.inner
        self.costs -= settings.open_string_bonus * (sounding & (self.frets == 0)).sum(axis=1)

    def _mask(self, strings_per_grip):
        mask = np.zeros((len(self.grips), STRING_COUNT), dtype=bool)
        for row, strings in enumerate(strings_per_grip):
            mask[row, strings] = True
        return mask


def transition_costs(before, after, seconds, settings):
    kept = (before.frets[:, None] == after.frets[None]) & (
        before.fingers[:, None] == after.fingers[None]
    )
    shift = np.abs(before.positions[:, None] - after.positions[None])
    placed = (~kept & (after.fingers[None] > 0)).sum(axis=2)
    costs = settings.shift_cost_per_fret * shift + settings.placement_cost * placed
    costs -= settings.kept_shape_bonus * kept.all(axis=2)
    costs[shift > settings.limits.largest_shift(seconds)] = np.inf

    if before.event.melody and before.event.melody is after.event.melody:
        costs[(before.melody[:, None] & ~(kept & after.melody[None])).any(axis=2)] = np.inf

    if after.event.melody_onset and before.event.melody:
        interval = abs(before.event.melody_pitch - after.event.melody_pitch)
        if interval <= settings.melody_step_interval:
            same_string = (before.melody[:, None] & after.melody[None]).any(axis=2)
            costs += settings.split_melody_step_cost * ~same_string
    costs += settings.repeated_fill_cost * (before.inner[:, None] & after.inner[None]).sum(axis=2)

    shortened = np.zeros(costs.shape)
    if not after.event.bass_onset:
        had_bass, has_bass = before.bass.any(axis=1), after.bass.any(axis=1)
        moved = (before.bass[:, None] & ~(kept & after.bass[None])).any(axis=2)
        costs[moved & has_bass[None]] = np.inf
        costs[~had_bass[:, None] & has_bass[None]] = np.inf
        shortened += had_bass[:, None] & ~has_bass[None]
    if after.event.step - before.event.step < STEPS_PER_EIGHTH:
        still_free = kept & ~after.melody[None]
        shortened += (before.inner[:, None] & ~still_free).sum(axis=2)

    steps = after.event.step - before.event.step
    if before.event.step >= 0 and before.event.chord.tones:
        silent = settings.silent_bass_cost_per_step * steps
        costs += np.where(before.bass.any(axis=1), 0, silent)[:, None]

    return costs + settings.shortened_note_cost * shortened


def repeated_events(events, song):
    bars = {}
    for index, event in enumerate(events):
        bars.setdefault(song.bar_index(event.step), []).append(index)

    first_bars, repeats = {}, []
    for indexes in bars.values():
        content = tuple(
            replace(
                events[index],
                step=song.bar_position(events[index].step),
                chord=replace(events[index].chord, start=0, end=0),
                melody=(events[index].melody_pitch, events[index].melody_onset),
            )
            for index in indexes
        )
        repeats += zip(first_bars.setdefault(content, indexes), indexes, strict=True)

    return [(first, later) for first, later in repeats if first != later]


def melody_is_lowest_bass(event, guitar):
    lowest = guitar.pitch(0, 0)
    return event.melody_pitch == lowest + (event.chord.bass - lowest) % 12


def guitar_events(song, guitar, settings):
    return [
        replace(event, bass_onset=False, inner_notes=0)
        if event.bass_onset and melody_is_lowest_bass(event, guitar)
        else event
        for event in plan_events(song, settings)
    ]


def list_candidates(events, guitar, settings):
    pitches = [event.melody_pitch for event in events if event.melody]
    middle = (min(pitches) + max(pitches)) / 2
    extremes_first = sorted(
        range(len(events)), key=lambda i: -abs((events[i].melody_pitch or middle) - middle)
    )
    grips_cache, columns = {}, [None] * len(events)
    for index in extremes_first:
        columns[index] = Candidates(events[index], guitar, settings, grips_cache)
        if not columns[index].grips:
            return None
    return columns


def blocked_events(song, guitar, settings):
    events, grips_cache = guitar_events(song, guitar, settings), {}
    columns = [Candidates(event, guitar, settings, grips_cache) for event in events]
    blocked = [event for event, column in zip(events, columns, strict=True) if not column.grips]
    if blocked:
        return NO_FINGERING, blocked

    totals = columns[0].costs
    for before, after in pairwise(columns):
        seconds = song.seconds(after.event.step - before.event.step)
        paths = totals[:, None] + transition_costs(before, after, seconds, settings)
        if not np.isfinite(paths).any():
            unhurried = transition_costs(before, after, UNHURRIED_SECONDS, settings)
            is_too_fast = np.isfinite(totals[:, None] + unhurried).any()
            return SHIFT_TOO_FAST if is_too_fast else NO_FINGERING, [after.event]
        totals = paths.min(axis=0) + after.costs
    return None, []


def find_grips(song, guitar, settings):
    events = guitar_events(song, guitar, settings)
    columns = list_candidates(events, guitar, settings)
    if columns is None:
        return None

    chosen, cost = cheapest_path(columns, song, settings)
    repeats = repeated_events(events, song)
    if np.isfinite(cost) and repeats:
        for first, later in repeats:
            preferred = columns[first].grips[chosen[first]]
            differs = np.array([grip != preferred for grip in columns[later].grips])
            columns[later].costs += settings.changed_repeat_cost * differs
        chosen, cost = cheapest_path(columns, song, settings)
    if not np.isfinite(cost):
        return None

    path = [
        (column.event, column.grips[index], column.plucked[index])
        for column, index in zip(columns, chosen, strict=True)
    ]
    return path, cost


def cheapest_path(columns, song, settings):
    totals, trail = columns[0].costs, []
    for before, after in pairwise(columns):
        seconds = song.seconds(after.event.step - before.event.step)
        paths = totals[:, None] + transition_costs(before, after, seconds, settings)
        best = paths.argmin(axis=0)
        trail.append(best)
        totals = paths[best, np.arange(len(best))] + after.costs

    chosen = [int(totals.argmin())]
    for best in reversed(trail):
        chosen.append(int(best[chosen[-1]]))
    return chosen[::-1], float(totals.min())


def ring_end(path, index, string, limit):
    _, grip, _ = path[index]
    held = (grip.frets[string], grip.fingers[string])

    for event, later, plucked in path[index + 1 :]:
        if event.step >= limit:
            break
        plays_melody = event.melody_onset and later.melody == string
        plays_bass = event.bass_onset and later.bass == string
        moved = (later.frets[string], later.fingers[string]) != held
        if moved or plays_melody or plays_bass or string in plucked:
            return event.step

    return limit


def arrange(song, guitar, settings):
    found = find_grips(song, guitar, settings)
    if found is None:
        return None

    path, cost = found
    bass_onsets = [event.step for event, _, _ in path if event.bass_onset] + [song.end]
    notes, shortened = [], []

    def add(event, grip, string, end, role):
        fret = grip.frets[string]
        pitch = guitar.pitch(string, fret)
        notes.append(GuitarNote(event.step, end, string, fret, grip.fingers[string], pitch, role))

    for index, (event, grip, plucked) in enumerate(path):
        if event.melody_onset:
            add(event, grip, grip.melody, event.melody.end, MELODY)
        if event.bass_onset:
            nominal = bass_onsets[bisect_right(bass_onsets, event.step)]
            end = ring_end(path, index, grip.bass, nominal)
            shortened += [event.step] * (end < nominal)
            add(event, grip, grip.bass, end, BASS)
        for string in plucked:
            end = ring_end(path, index, string, event.chord.end)
            is_cut = end < min(event.step + STEPS_PER_EIGHTH, event.chord.end)
            shortened += [event.step] * is_cut
            add(event, grip, string, end, INNER)

    hands = tuple((event.step, grip) for event, grip, _ in path)
    return Arrangement(song, guitar, tuple(notes), hands, cost, tuple(shortened))
