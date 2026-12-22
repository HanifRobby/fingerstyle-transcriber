# Fingerstyle Transcriber

Fingerstyle Transcriber converts recorded songs into solo guitar arrangements, written as tablature and standard notation.

It identifies the melody, chords and rhythm of a recording, then arranges them for a single guitar: melody on top, bass below, and fingerings that a guitarist can play. Arrangements are exported as MusicXML, MIDI, Guitar Pro and PDF files.

> Status: early development.

## Stack

- Python
- [SheetSage2](https://huggingface.co/m-a-p/SheetSage2) for melody, chord and beat transcription
- MuseScore for score rendering
- FFmpeg for audio decoding

## License

The source code is released under the [MIT License](LICENSE).

The SheetSage2 model weights are licensed separately under CC BY-NC 4.0 and are limited to non-commercial use. This repository does not include audio recordings, scores or tablature of copyrighted songs.
