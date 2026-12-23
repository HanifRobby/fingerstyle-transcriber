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

- Windows with [uv](https://docs.astral.sh/uv/) and MuseScore 4 in its default location
- A full build of FFmpeg on the PATH, for example from `winget install Gyan.FFmpeg`
- An NVIDIA GPU with CUDA 12.6 support and about 4 GB of free VRAM

```sh
uv sync
```

1. **Transcribe.** The first run downloads about 2.8 GB of model weights.

   ```sh
   uv run python -m fingerstyle_transcriber song.m4a output/song
   ```

   The folder receives the lead sheet as MusicXML and PDF, a MIDI file and `corrections.json`. The model writes vocals one octave high, and sometimes instrumental melodies too. The program corrects this, along with key labels that contradict both chords and melody, and prints each decision. Notes it leaves out because two lines overlap are listed in `corrections.json`. The unchanged model output stays in `output/song/model`.

   Several songs can share one run, for example `first.m4a second.m4a output`. Each song gets its own folder, such as `output/first`, and a song that fails does not stop the others.

2. **Listen and check.** This mixes the song with the transcribed melody in `output/song/melody_check.mp3`.

   ```sh
   uv run python -m fingerstyle_transcriber.compare song.m4a output/song
   ```

3. **Correct if needed.** `--score-only` reuses the saved transcription. Octaves count from the model output, so `0` keeps it as written. Keys are given by the bar numbers of the lead sheet.

   ```sh
   uv run python -m fingerstyle_transcriber song.m4a output/song --score-only --vocal-octaves -1 --instrumental-octaves 0 --keys 1=B,18=F#m
   ```

4. **Arrange.** The easiest tab is written to `output/song/tab` as MusicXML, PDF, Guitar Pro, MIDI, text and MP3. When another set of hand shapes is closer to the pitch of the recording and at most 25% harder by the program's own measure, a second tab is written to `output/song/tab/closest`. Choose one version yourself with `--tuning`, `--capo` and `--transpose`. Add `--title` and `--artist` for the heading, and `--bars 1-8` for a part of the song. When the melody is too high to play or climbs far up the neck, the command moves the highest instrumental phrases down by octaves, and the whole vocal line only as a last resort. It prints what was moved and lists it in `numbers.json`. Lines whose octave you set yourself are never moved.

   When the drums of a song in 4/4 or 2/4 have a clear backbeat, the tab gets percussive hits, written as X, on beats 2 and 4. They follow the recording and are left out where a low string is played. A tab that would get fewer than one hit per 8 bars gets none. `--no-hits` turns them off.

   ```sh
   uv run python -m fingerstyle_transcriber.arrange output/song output/song/tab
   ```

5. **Compare.** This mixes the song, moved to the key of the tab, with the guitar in `output/song/tab/compare.mp3`. Give `output/song/tab/closest` to hear the second tab.

   ```sh
   uv run python -m fingerstyle_transcriber.compare song.m4a output/song output/song/tab
   ```

## Limits

- The arranger needs a song that is mostly in quarter notes, such as 4/4 or 3/4. Single irregular bars are kept, but a song in 6/8 is refused.
- The transcription makes mistakes. Check the melody, chords and keys by ear before using a tab.
- Percussive hits can appear in a song without drums, when other instruments accent beats 2 and 4. The MIDI file leaves them out, and MuseScore shows them as 0 on the tab staff of the MusicXML file.
- Playability is checked by rules for hand position, stretch and speed, not by a guitarist.

## License

The source code is released under the [MIT License](LICENSE).

The SheetSage2 model weights are licensed separately under CC BY-NC 4.0 and are limited to non-commercial use. This repository does not include audio recordings, scores or tablature of copyrighted songs.
