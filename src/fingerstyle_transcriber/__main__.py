import argparse
import json
from pathlib import Path

from fingerstyle_transcriber.lead_sheet import render_pdf, write_lead_sheet
from fingerstyle_transcriber.transcription import transcribe


def main():
    parser = argparse.ArgumentParser(prog="fingerstyle_transcriber")
    parser.add_argument("audio", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--score-only", action="store_true", help="reuse the saved transcription")
    args = parser.parse_args()

    if not args.score_only:
        if not args.audio.is_file():
            parser.error(f"audio file not found: {args.audio}")

        args.output.mkdir(parents=True, exist_ok=True)
        stats = transcribe(args.audio, args.output)
        print(json.dumps(stats, indent=2))

    render_pdf(write_lead_sheet(args.output, args.audio.stem))


if __name__ == "__main__":
    main()
