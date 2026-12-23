from dataclasses import dataclass, replace
from itertools import pairwise

from fingerstyle_transcriber.arrangement import HIT, MELODY, NO_CHORD, STEPS_PER_BEAT
from fingerstyle_transcriber.fretboard import DROP_D_TUNING, STANDARD_TUNING, STRING_COUNT, Guitar

TUNING_NAMES = {STANDARD_TUNING: "standard tuning", DROP_D_TUNING: "drop D tuning"}
STRING_NAMES = {38: "D", 40: "E", 45: "A", 50: "D", 55: "G", 59: "B", 64: "e"}
SHARP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FLAT_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

CHORD_SUFFIXES = {
    "maj": "",
    "min": "m",
    "min7": "m7",
    "hdim7": "m7b5",
    "minmaj7": "m(maj7)",
    "sus4(b7)": "7sus4",
    "maj6": "6",
    "min6": "m6",
}
NOTE_VALUES = {
    1: ("16th", False),
    2: ("eighth", False),
    3: ("eighth", True),
    4: ("quarter", False),
    6: ("quarter", True),
    8: ("half", False),
    12: ("half", True),
    16: ("whole", False),
}


@dataclass(frozen=True)
class Item:
    start: int
    length: int
    notes: tuple
    tied_from: bool = False
    tied_to: bool = False


@dataclass(frozen=True)
class Key:
    start: int
    root: int
    mode: str

    def transposed(self, semitones):
        return replace(self, root=(self.root + semitones) % 12)

    @property
    def fifths(self):
        major_root = self.root if self.mode == "major" else self.root + 3
        fifths = major_root * 7 % 12
        return fifths - 12 if fifths > 6 else fifths

    @property
    def name(self):
        return f"{pitch_name(self.root, self.fifths)} {self.mode}"


@dataclass(frozen=True)
class Sheet:
    title: str
    guitar: Guitar
    keys: tuple
    sections: tuple = ()
    artist: str = ""

    @property
    def instructions(self):
        return f"Capo {self.guitar.capo}, {TUNING_NAMES[self.guitar.tuning]}. Let ring."

    def sounding_key(self, step):
        return next((key for key in reversed(self.keys) if key.start <= step), self.keys[0])

    def shape_key(self, step):
        return self.sounding_key(step).transposed(-self.guitar.capo)

    def shape_statement(self, step):
        return f"{self.shape_key(step).name} shapes, sounds in {self.sounding_key(step).name}"

    @property
    def headings(self):
        names = dict(self.sections)
        headings, stated = {}, None
        for step in sorted({*names, *(key.start for key in self.keys)}):
            statement = self.shape_statement(step)
            headings[step] = (names.get(step), statement if statement != stated else None)
            stated = statement
        return {step: heading for step, heading in headings.items() if any(heading)}

    def chord_name(self, chord):
        if chord.kind == NO_CHORD:
            return "N.C."
        shape = chord.transposed(-self.guitar.capo)
        fifths = self.shape_key(chord.start).fifths
        name = pitch_name(shape.root, fifths) + chord_suffix(chord.kind)
        return name if shape.bass == shape.root else f"{name}/{pitch_name(shape.bass, fifths)}"


def chord_suffix(kind):
    return CHORD_SUFFIXES.get(kind, kind)


def pitch_name(pitch_class, fifths):
    return (FLAT_NAMES if fifths < 0 else SHARP_NAMES)[pitch_class % 12]


def bar_lines(song):
    pickup = min(0, song.melody[0].start)
    return ([pickup] if pickup else []) + list(song.bar_edges)


def system_starts(bars, sections, bars_per_system=3):
    cuts = [0]
    for index, (left, _) in enumerate(bars):
        if left in sections and index - cuts[-1] > 1:
            cuts.append(index)

    starts = set()
    for first, last in pairwise([*cuts, len(bars)]):
        count = last - first
        systems = 1 if count == bars_per_system + 1 else -(-count // bars_per_system)
        starts |= {bars[first + -(-count * i // systems)][0] for i in range(systems)}
    return starts


def split_length(position, length, is_rest=False):
    parts = []

    while length:
        part = max(v for v in NOTE_VALUES if v <= length and fits_beat(position, v, is_rest))
        parts.append(part)
        position += part
        length -= part

    return parts


def fits_beat(position, length, is_rest):
    beat_position = position % STEPS_PER_BEAT
    half_bar_position = position % (2 * STEPS_PER_BEAT)
    if beat_position + length <= STEPS_PER_BEAT:
        return True
    if beat_position:
        return not is_rest and length == STEPS_PER_BEAT and half_bar_position == 2
    return half_bar_position == 0 or half_bar_position + length <= 2 * STEPS_PER_BEAT


def voice_notes(arrangement, is_melody):
    notes = [note for note in arrangement.notes if (note.role == MELODY) == is_melody]
    onsets = sorted({note.start for note in notes})
    following = [*onsets[1:], arrangement.song.end]
    groups = []

    for onset, limit in zip(onsets, following, strict=True):
        group = tuple(sorted((n for n in notes if n.start == onset), key=lambda n: n.string))
        groups.append((onset, min(limit, max(note.end for note in group)), group))

    return groups


def split_span(start, end, bars, song, is_rest):
    cuts = [start, *(bar for bar in bars if start < bar < end), end]
    pieces = []

    for left, right in pairwise(cuts):
        position = left
        for length in split_length(song.bar_position(left), right - left, is_rest):
            pieces.append((position, length))
            position += length

    return pieces


def voice_items(arrangement, is_melody):
    song = arrangement.song
    bars = bar_lines(song)
    spans, position = [], bars[0]

    for start, end, notes in voice_notes(arrangement, is_melody):
        if start > position:
            spans.append((position, start, ()))
        spans.append((start, end, notes))
        position = end
    if position < song.end:
        spans.append((position, song.end, ()))

    items = []
    for start, end, notes in spans:
        pieces = split_span(start, end, bars, song, not notes)
        for index, (left, length) in enumerate(pieces):
            tied_from = bool(notes) and index > 0
            tied_to = bool(notes) and index < len(pieces) - 1
            items.append(Item(left, length, notes, tied_from, tied_to))

    return [
        [item for item in items if left <= item.start < right] for left, right in pairwise(bars)
    ]


def chord_names(song, sheet):
    first = bar_lines(song)[0]
    return {max(chord.start, first): sheet.chord_name(chord) for chord in song.chords}


def ascii_tab(arrangement, sheet, bars_per_line=2):
    song, guitar = arrangement.song, arrangement.guitar
    bars = list(pairwise(bar_lines(song)))
    headings = sheet.headings
    frets = {
        (note.start, note.string): "X" if note.role == HIT else str(note.fret)
        for note in arrangement.notes
    }
    names = chord_names(song, sheet)
    blocks = [
        "\n".join(filter(None, (sheet.title, sheet.artist)))
        + f"\n{sheet.instructions} {round(song.bpm)} BPM.\n"
        "Frets count from the capo. One column is a sixteenth note."
    ]

    lines = []
    for bar in bars:
        is_full = not lines or lines[-1][0][0] < 0 or len(lines[-1]) == bars_per_line
        if is_full or bar[0] in headings:
            lines.append([])
        lines[-1].append(bar)

    for line in lines:
        rows = []
        if line[0][0] in headings:
            name, statement = headings[line[0][0]]
            rows.append(" ".join(filter(None, (name and f"[{name}]", statement))) + "\n")
        numbers = chords = beats = "   "
        for left, right in line:
            width = (right - left) * 3 + 2
            numbers += f"Bar {song.first_bar + song.bar_index(left)}".ljust(width)
            chord_cells, beat_cells = "", ""
            for step in range(left, right):
                column = (step - left) * 3
                if step in names:
                    chord_cells = chord_cells.ljust(column) + names[step]
                beat, rest = divmod(song.bar_position(step), STEPS_PER_BEAT)
                if rest == 0:
                    beat_cells = beat_cells.ljust(column) + str(beat + 1)
            chords += chord_cells.ljust(width)
            beats += beat_cells.ljust(width)
        rows += [row.rstrip() for row in (numbers, chords, beats)]

        for string in reversed(range(STRING_COUNT)):
            cells = ""
            for left, right in line:
                played = [frets.get((step, string), "") for step in range(left, right)]
                cells += "|-" + "".join(fret.ljust(3, "-") for fret in played)
            rows.append(f"{STRING_NAMES[guitar.tuning[string]]}{cells}|")
        blocks.append("\n".join(rows))

    return "\n\n".join(blocks) + "\n"


def expected_notes(arrangement):
    origin = bar_lines(arrangement.song)[0]
    expected = set()
    for is_melody in (True, False):
        for start, end, group in voice_notes(arrangement, is_melody):
            voice = 1 if is_melody else 2
            expected |= {
                (start - origin, end - start, voice, n.string, n.fret, n.pitch) for n in group
            }
    return expected
