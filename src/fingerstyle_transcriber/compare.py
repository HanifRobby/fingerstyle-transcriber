import argparse
import json
import tempfile
from pathlib import Path

import numpy as np
import pretty_midi

from fingerstyle_transcriber.arrangement import MELODY
from fingerstyle_transcriber.lead_sheet import read_grid, read_melody
from fingerstyle_transcriber.percussion import add_hits
from fingerstyle_transcriber.tab_export import STEEL_GUITAR, VELOCITIES
from fingerstyle_transcriber.tools import (
    SetupError,
    clock,
    load_audio,
    nearest_octave,
    require_ffmpeg,
    run_ffmpeg,
    run_musescore,
)

RATE = 44100
SAMPLE_SPACING = 5.0
SAMPLE_VELOCITY = 100
RELEASE_SECONDS = 0.08
MELODY_VELOCITY = 100
EXCERPT_SECONDS = {"vocal": 30.0, "instrumental": 15.0}
PAUSE_SECONDS = 1.0


def render_pitches(pitches, folder):
    midi = pretty_midi.PrettyMIDI(initial_tempo=120)
    guitar = pretty_midi.Instrument(STEEL_GUITAR)
    guitar.notes = [
        pretty_midi.Note(SAMPLE_VELOCITY, pitch, i * SAMPLE_SPACING, (i + 1) * SAMPLE_SPACING - 0.5)
        for i, pitch in enumerate(pitches)
    ]
    midi.instruments.append(guitar)
    midi.write(str(folder / "pitches.mid"))
    run_musescore("-o", folder / "pitches.wav", folder / "pitches.mid")

    samples = load_audio(folder / "pitches.wav", RATE)
    starts = [round(i * SAMPLE_SPACING * RATE) for i in range(len(pitches))]
    length = round(SAMPLE_SPACING * RATE)
    return {
        pitch: samples[start : start + length] for pitch, start in zip(pitches, starts, strict=True)
    }


def place_notes(notes, samples, seconds):
    track = np.zeros(round(seconds * RATE), dtype=np.float32)
    release = np.linspace(1, 0, round(RELEASE_SECONDS * RATE), dtype=np.float32)

    for start, end, pitch, velocity in notes:
        first = max(0, round(start * RATE))
        length = min(round((end - start) * RATE) + len(release), len(samples[pitch]))
        sound = samples[pitch][: max(0, min(length, len(track) - first))].copy()
        tail = min(len(release), len(sound))
        if start < 0 or tail == 0:
            continue
        sound[-tail:] *= release[-tail:]
        track[first : first + len(sound)] += sound * (velocity / SAMPLE_VELOCITY) ** 2

    return track


def write_mix(audio, notes, transpose, target, excerpts=None, hits=(), parts=()):
    shift, _ = nearest_octave(transpose)
    filters = ["loudnorm", "amix", "alimiter"] + ["rubberband"] * (shift != 0)
    require_ffmpeg(*filters)
    pitch_filter = f"rubberband=pitch={2 ** (shift / 12)}," if shift else ""
    song_filter = f"[0]{pitch_filter}loudnorm=I=-20:TP=-3,aresample={RATE}[song]"
    guitar_filter = f"[1]loudnorm=I=-19:TP=-3,aresample={RATE}[guitar]"
    mix = "amix=2:normalize=0:duration=first,alimiter=limit=0.9:level=0"
    encoding = ["-ac", 1, "-b:a", "192k"]
    if parts:
        graph = (
            f"{song_filter};{guitar_filter};[song]asplit[a][song];[guitar]asplit[b][guitar];"
            f"[a][b]{mix}[mix]"
        )
        encoding += ["-write_xing", 0]
        labels = {"[mix]": target, "[song]": parts[0], "[guitar]": parts[1]}
        outputs = [x for label, path in labels.items() for x in ("-map", label, *encoding, path)]
    else:
        graph = f"{song_filter};{guitar_filter};[song][guitar]{mix}"
        outputs = [*encoding, target]

    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        song = load_audio(audio, RATE)
        samples = render_pitches(sorted({note[2] for note in notes}), folder)
        guitar = place_notes(notes, samples, len(song) / RATE)
        melody = [start for start, _, _, velocity in notes if velocity == VELOCITIES[MELODY]]
        guitar = add_hits(guitar, hits, melody, RATE)
        if excerpts:
            song, guitar = (join_excerpts(track, excerpts) for track in (song, guitar))
        for file_name, track in (("song", song), ("guitar", guitar)):
            (folder / file_name).write_bytes(track.astype("<f4").tobytes())

        inputs = []
        for file_name in ("song", "guitar"):
            inputs += ["-f", "f32le", "-ar", RATE, "-ac", 1, "-i", folder / file_name]
        run_ffmpeg(*inputs, "-filter_complex", graph, *outputs)


def join_excerpts(track, excerpts):
    pause = np.zeros(round(PAUSE_SECONDS * RATE), dtype=np.float32)
    parts = []
    for start, end in excerpts:
        parts += [track[round(start * RATE) : round(end * RATE)], pause]
    return np.concatenate(parts[:-1])


def busiest_window(starts, seconds):
    first = max(starts, key=lambda a: sum(a <= start < a + seconds for start in starts))
    return max(0.0, first - 0.5), first - 0.5 + seconds


def recorded_melody(folder):
    grid = read_grid(folder)
    melody, _ = read_melody(folder, grid.sixteenth)
    return [
        (line, (grid.seconds(start), grid.seconds(end), pitch, MELODY_VELOCITY))
        for start, end, pitch, line in melody
    ]


def compare_melody(audio, transcription):
    melody = recorded_melody(transcription)
    if not melody:
        raise ValueError(f"no melody in {transcription}")
    target = transcription / "melody_check.mp3"

    excerpts = {}
    for line, seconds in EXCERPT_SECONDS.items():
        starts = [note[0] for name, note in melody if name == line]
        if starts:
            excerpts[busiest_window(starts, seconds)] = line
    ordered = sorted(excerpts)
    write_mix(audio, [note for _, note in melody], 0, target, ordered)

    position = 0.0
    for start, end in ordered:
        print(
            f"from {clock(position)}: {excerpts[start, end]} melody, "
            f"{clock(start)}-{clock(end)} of the song"
        )
        position += end - start + PAUSE_SECONDS
    return target


def read_recording(tab):
    source = tab / "recording.json"
    if not source.is_file():
        raise SetupError(f"no arrangement in {tab}; run fingerstyle_transcriber.arrange first")
    return json.loads(source.read_text(encoding="utf-8"))


def write_sounds(audio, tab):
    recording = read_recording(tab)
    write_mix(
        audio,
        recording["notes"],
        recording["transpose"],
        tab / "both.mp3",
        hits=recording["hits"],
        parts=(tab / "recording.mp3", tab / "guitar.mp3"),
    )


def compare_tab(audio, tab):
    recording = read_recording(tab)
    target = tab / "compare.mp3"
    write_mix(
        audio, recording["notes"], recording["transpose"], target, hits=recording.get("hits", ())
    )
    shift, _ = nearest_octave(recording["transpose"])
    print(f"song moved by {shift:+d} semitones, guitar on the recorded beats")
    return target


def main():
    parser = argparse.ArgumentParser(
        prog="fingerstyle_transcriber.compare",
        description="Mix the song with its melody, or with an arrangement when TAB is given.",
    )
    parser.add_argument("audio", type=Path)
    parser.add_argument("transcription", type=Path)
    parser.add_argument("tab", type=Path, nargs="?")
    args = parser.parse_args()

    try:
        if not (args.transcription / "notation/song_beats.txt").is_file():
            raise SetupError(f"no transcription in {args.transcription}; transcribe the song first")
        if args.tab:
            target = compare_tab(args.audio, args.tab)
        else:
            target = compare_melody(args.audio, args.transcription)
    except (SetupError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(target.resolve())


if __name__ == "__main__":
    main()
