import re
import tempfile
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree

import guitarpro
import pretty_midi
from guitarpro import models as gp
from music21 import pitch
from scipy.io import wavfile

from fingerstyle_transcriber.arrangement import BASS, HIT, INNER, MELODY, NO_CHORD, STEPS_PER_BEAT
from fingerstyle_transcriber.fretboard import STRING_COUNT
from fingerstyle_transcriber.lead_sheet import CHORD_KINDS, render_pdf, spell
from fingerstyle_transcriber.notation import (
    NOTE_VALUES,
    bar_lines,
    chord_names,
    chord_suffix,
    pitch_name,
    system_starts,
    voice_items,
)
from fingerstyle_transcriber.percussion import add_hits
from fingerstyle_transcriber.tools import load_audio, run_ffmpeg, run_musescore

STEEL_GUITAR = 25
AUDIO_RATE = 44100
VELOCITIES = {MELODY: 104, BASS: 80, INNER: 58}
MUSICXML_KINDS = {
    "dominant-seventh": "dominant",
    "half-diminished-seventh": "half-diminished",
    "minor-major-seventh": "major-minor",
    "suspended-fourth-seventh": "suspended-fourth",
}
MARKED_HIT = re.compile(
    r"<head>cross</head>\s*<fret>\d+</fret>\s*<string>\d+</string>(?!\s*<dead>)"
)
GP_VALUES = {"16th": 16, "eighth": 8, "quarter": 4, "half": 2, "whole": 1}


def write_midi(arrangement, path, speed=1.0):
    song = arrangement.song
    origin = bar_lines(song)[0]
    midi = pretty_midi.PrettyMIDI(initial_tempo=song.bpm * speed, resolution=960)

    for role, velocity in VELOCITIES.items():
        track = pretty_midi.Instrument(STEEL_GUITAR, name=role)
        track.notes = [
            pretty_midi.Note(
                velocity,
                note.pitch,
                song.seconds(note.start - origin) / speed,
                song.seconds(note.end - origin) / speed,
            )
            for note in arrangement.notes
            if note.role == role
        ]
        midi.instruments.append(track)

    if len(set(song.meters)) > 1:
        midi.time_signature_changes = [
            pretty_midi.TimeSignature(*song.meter(bar), song.seconds(bar - origin) / speed)
            for bar in song.bar_edges[:-1]
        ]
    midi.write(str(path))


def render_audio(arrangement, midi, target, speed=1.0):
    raw = target.with_suffix(".raw.wav")
    run_musescore("-o", raw, midi)
    song = arrangement.song
    origin = bar_lines(song)[0]
    hits, melody = (
        [song.seconds(n.start - origin) / speed for n in arrangement.notes if n.role == role]
        for role in (HIT, MELODY)
    )
    if hits:
        track = load_audio(raw, AUDIO_RATE)
        wavfile.write(raw, AUDIO_RATE, add_hits(track, hits, melody, AUDIO_RATE))
    loudness = ["-af", "loudnorm=I=-18:TP=-3"]
    run_ffmpeg("-i", raw, "-ac", 1, "-ar", AUDIO_RATE, *loudness, "-b:a", "192k", target)
    raw.unlink()


def render_tab_pdf(arrangement, musicxml):
    count = sum(note.role == HIT for note in arrangement.notes)
    if not count:
        render_pdf(musicxml)
        return

    with tempfile.TemporaryDirectory() as folder:
        score = Path(folder) / "tab.mscx"
        run_musescore("-o", score, musicxml)
        content = score.read_text(encoding="utf-8")
        content, marked = MARKED_HIT.subn(r"\g<0><dead>1</dead>", content)
        if marked != count:
            raise ValueError(f"MuseScore kept {marked} of the {count} percussive hits")
        score.write_text(content, encoding="utf-8")
        run_musescore("-o", musicxml.with_suffix(".pdf"), score)


def write_gp5(arrangement, sheet, path):
    song, guitar = arrangement.song, arrangement.guitar
    document = gp.Song(title=sheet.title, tempo=round(song.bpm))
    document.artist = sheet.artist
    document.subtitle = sheet.instructions
    track = document.tracks[0]
    track.name = "Guitar"
    track.offset = guitar.capo
    track.channel.instrument = STEEL_GUITAR
    track.strings = [
        gp.GuitarString(number, pitch) for number, pitch in enumerate(reversed(guitar.tuning), 1)
    ]

    names = chord_names(song, sheet)
    bars = bar_lines(song)
    voices = [voice_items(arrangement, is_melody) for is_melody in (True, False)]
    signatures = {signature.value: signature for signature in gp.KeySignature}
    headings = sheet.headings
    start = gp.Duration.quarterTime
    document.measureHeaders, track.measures = [], []

    for index, (left, right) in enumerate(pairwise(bars)):
        count, unit = song.meter(left)
        signature = gp.TimeSignature(count, gp.Duration(unit))
        if left < 0:
            signature = gp.TimeSignature(right - left, gp.Duration(16))
        header = gp.MeasureHeader(
            number=index + 1,
            start=start,
            timeSignature=signature,
            keySignature=signatures[sheet.shape_key(left).fifths, 0],
        )
        if left in headings:
            header.marker = gp.Marker(": ".join(filter(None, headings[left])))
        measure = gp.Measure(track, header)
        for voice, items in reversed(list(zip(measure.voices, voices, strict=True))):
            for item in items[index]:
                beat = gp_beat(voice, item)
                if item.notes and not item.tied_from:
                    beat.text = names.pop(item.start, None)
                voice.beats.append(beat)
        document.measureHeaders.append(header)
        track.measures.append(measure)
        start += header.length

    with open(path, "wb") as stream:
        guitarpro.write(document, stream, version=(5, 1, 0))


def gp_beat(voice, item):
    name, dotted = NOTE_VALUES[item.length]
    status = gp.BeatStatus.normal if item.notes else gp.BeatStatus.rest
    beat = gp.Beat(voice, duration=gp.Duration(GP_VALUES[name], isDotted=dotted), status=status)

    for note in item.notes:
        loudness = gp.Velocities.forte if note.role == MELODY else gp.Velocities.mezzoForte
        kind = gp.NoteType.tie if item.tied_from else gp.NoteType.normal
        if note.role == HIT:
            kind = gp.NoteType.dead
        written = gp.Note(
            beat,
            value=note.fret,
            velocity=loudness,
            string=STRING_COUNT - note.string,
            type=kind,
        )
        written.effect.letRing = note.role in (BASS, INNER)
        beat.notes.append(written)

    return beat


def element(parent, tag, content=None, **attributes):
    child = ElementTree.SubElement(parent, tag, attributes)
    if content is not None:
        child.text = str(content)
    return child


def write_musicxml(arrangement, sheet, path):
    song = arrangement.song
    headings = sheet.headings
    root = ElementTree.Element("score-partwise", version="4.0")
    element(element(root, "work"), "work-title", sheet.title)
    if sheet.artist:
        element(element(root, "identification"), "creator", sheet.artist, type="composer")
    part_list = element(root, "part-list")
    part_name = element(part_list, "score-part", id="P1")
    element(part_name, "part-name", "Guitar")
    part = element(root, "part", id="P1")
    voices = [voice_items(arrangement, is_melody) for is_melody in (True, False)]
    bars = bar_lines(song)
    new_systems = system_starts(list(pairwise(bars)), headings)

    for index, (left, right) in enumerate(pairwise(bars)):
        number = song.first_bar + song.bar_index(left)
        measure = element(part, "measure", number=str(number))
        if left < 0:
            measure.set("implicit", "yes")
        if index == 0:
            add_attributes(measure, arrangement, sheet)
            add_tempo(measure, song.bpm)
            add_words(measure, sheet.instructions)
        else:
            add_changes(measure, song, sheet, bars[index - 1], left)
        if index > 0 and left in new_systems:
            element(measure, "print").set("new-system", "yes")
        if left in headings:
            add_heading(measure, *headings[left])
        for chord in song.chords:
            if left <= chord.start < right or (index == 0 and chord.start < left < chord.end):
                add_harmony(measure, chord, max(0, chord.start - left), sheet)
        for staff in (1, 2):
            for voice in (1, 2):
                if (staff, voice) != (1, 1):
                    element(element(measure, "backup"), "duration", right - left)
                for item in voices[voice - 1][index]:
                    add_item(measure, item, staff, voice, sheet)

    ElementTree.indent(root)
    ElementTree.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def add_attributes(measure, arrangement, sheet):
    guitar = arrangement.guitar
    attributes = element(measure, "attributes")
    element(attributes, "divisions", STEPS_PER_BEAT)
    element(element(attributes, "key"), "fifths", sheet.shape_key(0).fifths)
    add_time(attributes, arrangement.song.meter(0))
    element(attributes, "staves", 2)

    notation = element(attributes, "clef", number="1")
    element(notation, "sign", "G")
    element(notation, "line", 2)
    element(notation, "clef-octave-change", -1)
    tablature = element(attributes, "clef", number="2")
    element(tablature, "sign", "TAB")
    element(tablature, "line", 5)

    details = element(attributes, "staff-details", number="2")
    element(details, "staff-lines", STRING_COUNT)
    for line, open_pitch in enumerate(guitar.tuning, 1):
        tuning = element(details, "staff-tuning", line=str(line))
        step = spell(open_pitch, 0)
        element(tuning, "tuning-step", step.step)
        element(tuning, "tuning-octave", step.octave)
    element(details, "capo", guitar.capo)
    if guitar.capo:
        element(element(attributes, "transpose"), "chromatic", guitar.capo)


def add_changes(measure, song, sheet, before, left):
    has_new_key = sheet.shape_key(left) != sheet.shape_key(before)
    has_new_meter = song.meter(left) != song.meter(before)
    if not has_new_key and not has_new_meter:
        return

    attributes = element(measure, "attributes")
    if has_new_key:
        element(element(attributes, "key"), "fifths", sheet.shape_key(left).fifths)
    if has_new_meter:
        add_time(attributes, song.meter(left))


def add_time(attributes, meter):
    time = element(attributes, "time")
    element(time, "beats", meter[0])
    element(time, "beat-type", meter[1])


def add_direction(measure):
    direction = element(measure, "direction", placement="above")
    kind = element(direction, "direction-type")
    element(direction, "staff", 1)
    return direction, kind


def add_words(measure, text):
    _, kind = add_direction(measure)
    element(kind, "words", text)


def add_heading(measure, name, statement):
    if name:
        _, kind = add_direction(measure)
        element(kind, "rehearsal", name)
    if statement:
        add_words(measure, statement)


def add_tempo(measure, bpm):
    direction, kind = add_direction(measure)
    metronome = element(kind, "metronome")
    element(metronome, "beat-unit", "quarter")
    element(metronome, "per-minute", round(bpm))
    element(direction, "sound", tempo=str(round(bpm)))


def add_harmony(measure, chord, offset, sheet):
    shape = chord.transposed(-sheet.guitar.capo)
    fifths = sheet.shape_key(chord.start).fifths
    harmony = element(measure, "harmony", placement="above")

    def add_pitch(tag, pitch_class):
        name = pitch_name(pitch_class, fifths)
        parent = element(harmony, tag)
        element(parent, f"{tag}-step", name[0])
        if len(name) > 1:
            element(parent, f"{tag}-alter", 1 if name[1] == "#" else -1)

    add_pitch("root", shape.root)
    if chord.kind == NO_CHORD:
        element(harmony, "kind", "none", text="N.C.")
    else:
        kind = CHORD_KINDS[chord.kind]
        element(harmony, "kind", MUSICXML_KINDS.get(kind, kind), text=chord_suffix(chord.kind))
    if shape.bass != shape.root:
        add_pitch("bass", shape.bass)
    element(harmony, "offset", offset)
    element(harmony, "staff", 1)


def add_item(measure, item, staff, voice, sheet):
    name, dotted = NOTE_VALUES[item.length]
    voice_number = voice + 4 * (staff - 1)

    for index, note in enumerate(item.notes or (None,)):
        entry = element(measure, "note")
        if note is None:
            if staff == 2:
                entry.set("print-object", "no")
            element(entry, "rest")
        else:
            if index:
                element(entry, "chord")
            written = spell(note.pitch - sheet.guitar.capo, sheet.shape_key(item.start).fifths)
            pitch = element(entry, "pitch")
            element(pitch, "step", written.step)
            if written.alter:
                element(pitch, "alter", int(written.alter))
            element(pitch, "octave", written.octave)
        element(entry, "duration", item.length)
        ties = [("stop", item.tied_from), ("start", item.tied_to)]
        for kind, present in ties:
            if present:
                element(entry, "tie", type=kind)
        element(entry, "voice", voice_number)
        element(entry, "type", name)
        if dotted:
            element(entry, "dot")
        if note is not None and item.length < 16:
            element(entry, "stem", "up" if voice == 1 else "down")
        if note is not None and note.role == HIT:
            element(entry, "notehead", "x")
        element(entry, "staff", staff)
        if note is None:
            continue

        notations = element(entry, "notations")
        for kind, present in ties:
            if present:
                element(notations, "tied", type=kind)
        if staff == 2:
            technical = element(notations, "technical")
            element(technical, "string", STRING_COUNT - note.string)
            element(technical, "fret", note.fret)


def merge_ties(entries):
    merged = {}
    for start, length, voice, string, fret, midi, is_tied in sorted(entries):
        key = (voice, string, fret, midi)
        if is_tied:
            first, total = merged[key][-1]
            merged[key][-1] = (first, total + length)
        else:
            merged.setdefault(key, []).append((start, length))
    return {(start, length, *key) for key, spans in merged.items() for start, length in spans}


def read_gp5(path):
    with open(path, "rb") as stream:
        document = guitarpro.parse(stream)
    track = document.tracks[0]
    tuning = [string.value for string in reversed(track.strings)]
    step_ticks = gp.Duration.quarterTime // STEPS_PER_BEAT
    entries, frets, bar_start = [], {}, 0

    for measure in track.measures:
        for voice_number, voice in enumerate(measure.voices, 1):
            position = bar_start
            for beat in voice.beats:
                length = beat.duration.time // step_ticks
                for note in beat.notes:
                    string = STRING_COUNT - note.string
                    is_tied = note.type == gp.NoteType.tie
                    place = (voice_number, string)
                    fret = frets[place] if is_tied else note.value
                    frets[place] = fret
                    pitch = tuning[string] + track.offset + fret
                    entry = (position, length, *place, fret, pitch, is_tied)
                    entries.append(entry)
                position += length
        bar_start += measure.header.length // step_ticks

    return merge_ties(entries)


def read_musicxml(path, capo):
    entries, bar_start = [], 0

    for measure in ElementTree.parse(path).iter("measure"):
        position = start = bar_length = 0
        for entry in measure:
            if entry.tag not in ("note", "backup"):
                continue
            length = int(entry.findtext("duration"))
            if entry.tag == "backup":
                position -= length
                continue
            if entry.find("chord") is None:
                start = position
                position += length
                bar_length = max(bar_length, position)
            technical = entry.find("notations/technical")
            if technical is None:
                continue

            name = entry.findtext("pitch/step") + entry.findtext("pitch/octave")
            midi = pitch.Pitch(name).midi + int(entry.findtext("pitch/alter", "0")) + capo
            string = STRING_COUNT - int(technical.findtext("string"))
            fret = int(technical.findtext("fret"))
            voice_number = int(entry.findtext("voice")) - 4
            is_tied = any(tie.get("type") == "stop" for tie in entry.findall("tie"))
            place = (voice_number, string, fret, midi)
            entries.append((bar_start + start, length, *place, is_tied))
        bar_start += bar_length

    return merge_ties(entries)
