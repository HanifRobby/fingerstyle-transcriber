import re
from functools import lru_cache

import numpy as np
from mir_eval import chord as chord_labels

from fingerstyle_transcriber.arrangement import NO_CHORD
from fingerstyle_transcriber.notation import Key, chord_suffix

ROOTS = ("C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
MINOR_ROOTS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "Bb", "B")
KEYS = [
    *(f"{root}:major" for root in ROOTS),
    *(f"{root}:minor" for root in MINOR_ROOTS),
]
FITTING_CHORDS = {
    "major": ((0, "maj"), (2, "min"), (4, "min"), (5, "maj"), (7, "maj"), (9, "min")),
    "minor": (
        (0, "min"),
        (3, "maj"),
        (5, "min"),
        (7, "min"),
        (8, "maj"),
        (10, "maj"),
        (7, "maj"),
    ),
}
WRITTEN_KINDS = {
    "maj": ("", "M", "maj", "major"),
    "min": ("m", "min", "-", "minor"),
    "dim": ("dim", "°", "o"),
    "aug": ("aug", "+"),
    "maj7": ("maj7", "M7", "Δ", "Δ7", "major7"),
    "min7": ("m7", "min7", "-7", "minor7"),
    "7": ("7", "dom7"),
    "hdim7": ("m7b5", "min7b5", "-7b5", "ø", "ø7"),
    "dim7": ("dim7", "°7", "o7"),
    "minmaj7": ("mmaj7", "mM7", "minmaj7", "-maj7", "-M7"),
    "sus2": ("sus2",),
    "sus4": ("sus4", "sus"),
    "sus4(b7)": ("7sus4", "7sus"),
    "maj6": ("6", "maj6", "M6"),
    "min6": ("m6", "min6", "-6"),
}
KIND_OF = {written: kind for kind, forms in WRITTEN_KINDS.items() for written in forms}
BASS_DEGREES = ("", "b2", "2", "b3", "3", "4", "b5", "5", "b6", "6", "b7", "7")
WRITTEN_CHORD = re.compile(r"([A-Ga-g][b#]?)([^/]*)(?:/([A-Ga-g][b#]?))?")
SAME_SIGNS = str.maketrans({"♭": "b", "♯": "#", "º": "°", "−": "-", "–": "-", "(": "", ")": ""})
LOWEST_BASS = 43
LOWEST_TONE = 57


class ChordNameError(ValueError):
    pass


def parse_chord(written):
    text = "".join(written.translate(SAME_SIGNS).split())
    if text.upper() in ("N.C.", "NC", "N"):
        return NO_CHORD

    match = WRITTEN_CHORD.fullmatch(text)
    kind = match and (KIND_OF.get(match[2]) or KIND_OF.get(match[2].lower()))
    if not kind:
        raise ChordNameError("This chord is not known. Write it like Bb7, F#m7, Gsus4 or C/E.")

    root = pitch_class(match[1])
    degree = BASS_DEGREES[(pitch_class(match[3] or match[1]) - root) % 12]
    return f"{ROOTS[root]}:{kind}" + (f"/{degree}" if degree else "")


def pitch_class(name):
    return chord_labels.pitch_class_to_semitone(name.capitalize()) % 12


def read_key(label, start=0):
    tonic, mode = label.split(":")
    return Key(start, pitch_class(tonic), mode)


def key_name(label):
    return with_signs(label.replace(":", " "))


def with_signs(name):
    return re.sub(r"(?<=[A-G7])b", "♭", name).replace("#", "♯")


def spell_pitch(pitch, key):
    lowest = min(-1, max(-6, key.fifths - 5 + 3 * (key.mode == "minor")))
    place = lowest + (pitch * 7 - lowest) % 12
    signs, letter = divmod(place + 1, 7)
    return "FCGDAEB"[letter] + ("b" if signs < 0 else "#" * signs)


@lru_cache(maxsize=4096)
def chord_parts(label):
    root_name, quality = label.split(":")
    kind, _, _ = quality.partition("/")
    root, intervals, bass = chord_labels.encode(label)
    _, own_intervals, _ = chord_labels.encode(f"{root_name}:{kind}")
    tones = [(root + int(step)) % 12 for step in np.flatnonzero(own_intervals)]
    return root, kind, (root + bass) % 12, tones


def same_root_names(label):
    if label == NO_CHORD:
        return label
    root, _, rest = label.partition(":")
    return f"{ROOTS[pitch_class(root)]}:{rest}"


def respell(label, key):
    if label == NO_CHORD:
        return label
    root, _, rest = label.partition(":")
    return f"{spell_pitch(pitch_class(root), key)}:{rest}"


def chord_name(label, key):
    if label == NO_CHORD:
        return "N.C."
    root, kind, bass, _ = chord_parts(label)
    name = spell_pitch(root, key) + chord_suffix(kind)
    return with_signs(name if bass == root else f"{name}/{spell_pitch(bass, key)}")


def chord_pitches(label):
    if label == NO_CHORD:
        return []
    _, _, bass, tones = chord_parts(label)
    above = (LOWEST_TONE + (tone - LOWEST_TONE) % 12 for tone in tones)
    return [LOWEST_BASS + (bass - LOWEST_BASS) % 12, *sorted(above)]


def fitting_chords(key):
    return [f"{ROOTS[(key.root + step) % 12]}:{kind}" for step, kind in FITTING_CHORDS[key.mode]]
