import argparse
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
    parser.add_argument("audio", type=Path)
    parser.add_argument("output", type=Path)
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
        run(args)
    except (SetupError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")


def run(args):
    require_musescore()
    samples = load_audio(args.audio)
    model_output = args.output / "model"

    if not args.score_only:
        from fingerstyle_transcriber.transcription import transcribe

        model_output.mkdir(parents=True, exist_ok=True)
        stats = transcribe(args.audio, model_output)
        print(f"transcribed in {stats['transcribe_seconds']} s")
    if not (model_output / "notation/song_beats.txt").is_file():
        raise SetupError(f"no usable transcription in {model_output}; run without --score-only")

    report = write_corrections(
        args.output, samples, args.vocal_octaves, args.instrumental_octaves, args.keys
    )
    print(describe_corrections(report))
    render_pdf(write_lead_sheet(args.output, args.audio.stem))
    print(args.output.resolve())


if __name__ == "__main__":
    main()
