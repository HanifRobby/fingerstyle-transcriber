from dataclasses import dataclass
from functools import cache
from itertools import combinations, product

STRING_COUNT = 6
UNUSED = -1
STANDARD_TUNING = (40, 45, 50, 55, 59, 64)
DROP_D_TUNING = (38, 45, 50, 55, 59, 64)

OPEN_SHAPES = (
    "022100 022000 020100 022200 020000 022030 021100 "
    "x02220 x02210 x02020 x02120 x02010 x02230 x02200 "
    "xx0232 xx0231 xx0212 xx0211 xx0222 xx0233 xx0230 "
    "320003 320033 320001 320002 330013 x20003 x20033 "
    "x32010 x32000 x32030 x32033 x32310 332010 032010 "
    "200232 2x0232 xx3210 xx3211 x21202 x20202 4x2100 "
    "x42220 000232 000220 000231 000222"
)
OPEN_SHAPE, BARRE_SHAPE, UNFAMILIAR_SHAPE = "open", "barre", "unfamiliar"
BARRE_SHAPES = "022100 022000 020100 020000 021100 x02220 x02210 x02020 x02010 x02120"


@dataclass(frozen=True)
class Guitar:
    tuning: tuple = STANDARD_TUNING
    capo: int = 0

    def pitch(self, string, fret):
        return self.tuning[string] + self.capo + fret


@dataclass(frozen=True)
class PlayabilityLimits:
    last_fret: int = 19
    wide_stretch_from_fret: int = 5
    low_position_span: int = 3
    high_position_span: int = 4
    fretting_fingers: int = 4
    plucked_strings: int = 4
    shift_settle_seconds: float = 0.1
    shift_frets_per_second: float = 12.0

    def fits_span(self, frets, capo):
        if not frets:
            return True

        lowest, highest = min(frets) + capo, max(frets) + capo
        low_position = lowest < self.wide_stretch_from_fret
        span = self.low_position_span if low_position else self.high_position_span
        return highest <= self.last_fret and highest - lowest <= span

    def largest_shift(self, seconds):
        return round(max(0, seconds - self.shift_settle_seconds) * self.shift_frets_per_second)


@dataclass(frozen=True)
class Grip:
    frets: tuple
    fingers: tuple
    position: int
    bass: int = UNUSED
    melody: int = UNUSED

    @property
    def inner(self):
        return [
            string
            for string, fret in enumerate(self.frets)
            if fret != UNUSED and string not in (self.bass, self.melody)
        ]

    @property
    def is_barre(self):
        return self.fingers.count(1) > 1


@cache
def _shapes_by_note():
    shapes = {}

    def add(shape_id, frets):
        for string, fret in enumerate(frets):
            if fret is not None:
                shapes.setdefault((string, fret), set()).add(shape_id)

    def parse(text):
        return [None if mark == "x" else int(mark) for mark in text]

    for text in OPEN_SHAPES.split():
        add((OPEN_SHAPE, text), parse(text))
    for text, barre in product(BARRE_SHAPES.split(), range(1, 13)):
        add((BARRE_SHAPE, text, barre), [None if f is None else f + barre for f in parse(text)])

    return shapes


@cache
def shape_kind(notes):
    if not notes:
        return OPEN_SHAPE

    matches = set.intersection(*(_shapes_by_note().get(note, set()) for note in notes))
    kinds = {kind for kind, *_ in matches}
    return next((kind for kind in (OPEN_SHAPE, BARRE_SHAPE) if kind in kinds), UNFAMILIAR_SHAPE)


def _fits_hand(fretted, fingers):
    pairs = zip(fretted, fretted[1:], fingers, fingers[1:], strict=False)
    return all(
        finger_b - finger_a - 2 <= fret_b - fret_a <= finger_b - finger_a + 1
        for (fret_a, _), (fret_b, _), finger_a, finger_b in pairs
    )


@cache
def fingerings(frets):
    fretted = sorted((fret, string) for string, fret in enumerate(frets) if fret > 0)
    if not fretted:
        return [((0,) * STRING_COUNT, None)]

    results = []

    def add(barred, others):
        for chosen in combinations(range(2 if barred else 1, 5), len(others)):
            hand = [(fretted[0][0], 0), *others] if barred else others
            if not _fits_hand(hand, ([1] if barred else []) + list(chosen)):
                continue

            fingers = [0] * STRING_COUNT
            for _, string in barred:
                fingers[string] = 1
            for (_, string), finger in zip(others, chosen, strict=True):
                fingers[string] = finger
            lowest_finger = 1 if barred else chosen[0]
            results.append((tuple(fingers), max(1, fretted[0][0] - lowest_finger + 1)))

    add([], fretted)

    barred = [(fret, string) for fret, string in fretted if fret == fretted[0][0]]
    first_string, last_string = barred[0][1], barred[-1][1]
    if len(barred) > 1 and 0 not in frets[first_string : last_string + 1]:
        add(barred, fretted[len(barred) :])

    return results
