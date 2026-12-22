# Fingerstyle Transcriber

Fingerstyle Transcriber converts recorded songs into solo guitar arrangements, written as tablature and standard notation.

It identifies the melody, chords and rhythm of a recording, then arranges them for a single guitar: melody on top, bass below, and fingerings that a guitarist can play. Arrangements are exported as MusicXML, MIDI, Guitar Pro and PDF files.

> Status: early development.

## Stack

- Python
- [SheetSage2](https://huggingface.co/m-a-p/SheetSage2) for melody, chord and beat transcription
- MuseScore for score rendering
- FFmpeg for audio decoding

## Getting Started

Requirements:

- [uv](https://docs.astral.sh/uv/) and FFmpeg on the PATH
- An NVIDIA GPU with CUDA 12.6 support and about 4 GB of free VRAM
- Windows with MuseScore 4 in its default location

```sh
uv sync
uv run python -m fingerstyle_transcriber song.m4a output/song
```

The first run downloads about 2.8 GB of model weights. The output folder receives the lead sheet as `lead_sheet.musicxml` and `lead_sheet.pdf`, with the MIDI, ABC and annotation files.

To arrange the song for one guitar as a tab in MusicXML, PDF, Guitar Pro, MIDI, text and MP3, run `uv run python -m fingerstyle_transcriber.arrange output/song output/song/tab`. Add `--bars 1-8` for a part of it, and `--tuning`, `--capo` and `--transpose` to choose them instead of comparing every option.

## License

The source code is released under the [MIT License](LICENSE).

The SheetSage2 model weights are licensed separately under CC BY-NC 4.0 and are limited to non-commercial use. This repository does not include audio recordings, scores or tablature of copyrighted songs.
