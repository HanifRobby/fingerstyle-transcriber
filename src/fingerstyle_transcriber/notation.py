from dataclasses import dataclass
from itertools import pairwise

from fingerstyle_transcriber.arrangement import MELODY, STEPS_PER_BEAT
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
class Sheet:
    title: str
    guitar: Guitar
    root: int
    mode: str

    @property
    def tuning_name(self):
        return TUNING_NAMES[self.guitar.tuning]

    @property
    def key_name(self):
        return f"{pitch_name(self.root, key_fifths(self.root, self.mode))} {self.mode}"

    @property
    def shape_root(self):
        return (self.root - self.guitar.capo) % 12

    @property
    def fifths(self):
        return key_fifths(self.shape_root, self.mode)

    @property
    def shape_key_name(self):
        return f"{pitch_name(self.shape_root, self.fifths)} {self.mode}"

    @property
    def instructions(self):
        return (
            f"Capo {self.guitar.capo}, {self.tuning_name}. "
            f"{self.shape_key_name} shapes sound in {self.key_name}. Let ring."
        )

    def chord_name(self, chord):
        shape = chord.transposed(-self.guitar.capo)
        name = pitch_name(shape.root, self.fifths) + chord_suffix(chord.kind)
        if shape.bass == shape.root:
            return name
        return f"{name}/{pitch_name(shape.bass, self.fifths)}"


def chord_suffix(kind):
    return CHORD_SUFFIXES.get(kind, kind)


def key_fifths(root, mode):
    major_root = root if mode == "major" else root + 3
    fifths = major_root * 7 % 12
    return fifths - 12 if fifths > 6 else fifths


def pitch_name(pitch_class, fifths):
    return (FLAT_NAMES if fifths < 0 else SHARP_NAMES)[pitch_class % 12]


def bar_lines(song):
    pickup = min(0, song.melody[0].start)
    return ([pickup] if pickup else []) + list(range(0, song.end + 1, song.steps_per_bar))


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


def split_span(start, end, bars, steps_per_bar, is_rest):
    cuts = [start, *(bar for bar in bars if start < bar < end), end]
    pieces = []

    for left, right in pairwise(cuts):
        position = left
        for length in split_length(left % steps_per_bar, right - left, is_rest):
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
        pieces = split_span(start, end, bars, song.steps_per_bar, not notes)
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
    header = (
        f"{sheet.title}\n{sheet.instructions} {round(song.bpm)} BPM.\n"
        "Frets count from the capo. One column is a sixteenth note.\n"
    )
    bars = list(pairwise(bar_lines(song)))
    pickup = 1 if bars[0][0] < 0 else 0
    lines = [bars[:pickup]] if pickup else []
    lines += [bars[i : i + bars_per_line] for i in range(pickup, len(bars), bars_per_line)]
    frets = {(note.start, note.string): str(note.fret) for note in arrangement.notes}
    names = chord_names(song, sheet)
    blocks = [header]

    for line in lines:
        chord_row = beat_row = "   "
        for left, right in line:
            chord_cells, beat_cells = "", ""
            for step in range(left, right):
                width = (step - left) * 3
                if step in names:
                    chord_cells = chord_cells.ljust(width) + names[step]
                if step % STEPS_PER_BEAT == 0:
                    beat = step % song.steps_per_bar // STEPS_PER_BEAT + 1
                    beat_cells = beat_cells.ljust(width) + str(beat)
            chord_row += chord_cells.ljust((right - left) * 3 + 2)
            beat_row += beat_cells.ljust((right - left) * 3 + 2)
        rows = [chord_row.rstrip(), beat_row.rstrip()]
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
