import argparse
from functools import partial
from pathlib import Path

from fingerstyle_transcriber.corrections import (
    describe_corrections,
    parse_keys,
    write_corrections,
)
from fingerstyle_transcriber.lead_sheet import render_pdf, write_lead_sheet
from fingerstyle_transcriber.tools import SetupError, load_audio, require_musescore

OCTAVES = range(-2, 3)


def key_list(text):
    try:
        return parse_keys(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def main():
    parser = argparse.ArgumentParser(prog="fingerstyle_transcriber")
    parser.add_argument("audio", type=Path, nargs="+", help="one or more songs")
    parser.add_argument(
        "output", type=Path, help="folder of the song, or of the song folders when there are more"
    )
    parser.add_argument("--score-only", action="store_true", help="reuse the saved transcription")
    octave_help = "octaves to move the {} line of the model, instead of the automatic choice"
    for line in ("vocal", "instrumental"):
        parser.add_argument(
            f"--{line}-octaves", type=int, choices=OCTAVES, help=octave_help.format(line)
        )
    parser.add_argument(
        "--keys",
        type=key_list,
        metavar="BAR=KEY,...",
        help="keys to use instead of the automatic ones, for example 1=B,18=F#m",
    )
    args = parser.parse_args()

    try:
        failures = run(args)
    except (SetupError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    if failures:
        parser.exit(1, "".join(f"error: {song}: {reason}\n" for song, reason in failures.items()))


def song_folders(audio, output):
    if len(audio) == 1:
        return {audio[0]: output}
    folders = {song: output / song.stem for song in audio}
    if len({folder.name.casefold() for folder in folders.values()}) < len(audio):
        raise ValueError("two songs have the same file name, so their folders would be the same")
    return folders


def for_each_song(step, folders, failures):
    for song, folder in folders.items():
        if song in failures:
            continue
        try:
            step(song, folder)
        except (SetupError, ValueError) as error:
            failures[song] = str(error)
        except Exception as error:
            failures[song] = f"{type(error).__name__}: {error}"


def transcribe_songs(folders, failures):
    from fingerstyle_transcriber.transcription import load_model, release_gpu, transcribe

    def transcribe_song(model, song, folder):
        (folder / "model").mkdir(parents=True, exist_ok=True)
        stats = transcribe(model, song, folder / "model")
        print(f"{song.name}: transcribed in {stats['transcribe_seconds']} s", flush=True)

    for_each_song(partial(transcribe_song, load_model()), folders, failures)
    release_gpu()


def run(args):
    folders = song_folders(args.audio, args.output)
    corrections = (args.vocal_octaves, args.instrumental_octaves, args.keys)
    if len(folders) > 1 and any(value is not None for value in corrections):
        raise ValueError("octaves and keys can be set for one song at a time")
    require_musescore()
    failures = {}

    if not args.score_only:
        for_each_song(lambda song, _: load_audio(song), folders, failures)
        if len(failures) < len(folders):
            transcribe_songs(folders, failures)

    def write_song(song, folder):
        if not (folder / "model/notation/song_beats.txt").is_file():
            raise SetupError(
                f"no usable transcription in {folder / 'model'}; run without --score-only"
            )
        print(f"{song.name}:")
        print(describe_corrections(write_corrections(folder, load_audio(song), *corrections)))
        render_pdf(write_lead_sheet(folder, song.stem))
        print(folder.resolve(), flush=True)

    for_each_song(write_song, folders, failures)
    return failures


if __name__ == "__main__":
    main()
