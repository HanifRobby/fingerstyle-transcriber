# Fingerstyle Transcriber

Fingerstyle Transcriber converts recorded songs into solo guitar arrangements, written as tablature and standard notation.

It identifies the melody, chords and rhythm of a recording, then arranges them for a single guitar: melody on top, bass below, and fingerings that a guitarist can play. Arrangements are exported as MusicXML, MIDI, Guitar Pro, PDF and MP3 files. A local web page guides you from the recording to the finished tab.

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

Install the packages once, which takes about 7 GB of disk space, then start the app:

```sh
uv sync
uv run python -m fingerstyle_transcriber.web
```

The app opens in your browser. It runs on your computer, and no other computer can reach it. Keep the terminal open while you use it, and press Ctrl+C there to close the app.

1. **This computer** shows what is still missing. Download the transcription model here once; it is about 2.8 GB.
2. **Songs** takes your audio and video files. The app writes down the melody, chords and beats of each song, one song at a time.
3. **Check** plays the recording with the melody on top. Correct the octave of a part, a chord or the key where it sounds wrong, then choose "Make the tab".
4. **Versions** and **Tab** show the result. Some songs get two versions to choose from. The tab plays along with the recording or the guitar, slower if you like, and "Save files" gives you the PDF, Guitar Pro, MusicXML, MIDI and MP3 files.

On a computer with a recent NVIDIA card, songs of two to five minutes took 40 to 75 seconds to transcribe and one to six minutes to arrange.

Each song has its own folder in `output`, inside the folder where you start the app. The folder name is the date and a short code. It holds a copy of the recording, the lead sheet and, in `tab`, the finished tab. Use `--output` for another location, and `--port` when port 8421 is already in use:

```sh
uv run python -m fingerstyle_transcriber.web --output D:/Songs --port 8500
```

## Command Line

The same steps work without the web page.

1. **Transcribe.** The first run downloads the model.

   ```sh
   uv run python -m fingerstyle_transcriber song.m4a output/song
   ```

   The folder receives the lead sheet as MusicXML and PDF, a MIDI file and `corrections.json`. The program corrects octaves and key labels that do not fit the recording and prints each decision. Notes it leaves out because two lines overlap are listed in `corrections.json`. The unchanged model output stays in `output/song/model`.

   Several songs can share one run, for example `first.m4a second.m4a output`. Each song gets its own folder, such as `output/first`, and a song that fails does not stop the others.

2. **Listen.** This mixes the song with the transcribed melody in `output/song/melody_check.mp3`.

   ```sh
   uv run python -m fingerstyle_transcriber.compare song.m4a output/song
   ```

3. **Correct if needed.** `--score-only` reuses the saved transcription. Octaves count from the model output, so `0` keeps it as written. Keys are given by the bar numbers of the lead sheet.

   ```sh
   uv run python -m fingerstyle_transcriber song.m4a output/song --score-only --vocal-octaves -1 --instrumental-octaves 0 --keys 1=B,18=F#m
   ```

4. **Arrange.** The easiest tab is written to `output/song/tab` as MusicXML, PDF, Guitar Pro, MIDI, text and MP3.

   ```sh
   uv run python -m fingerstyle_transcriber.arrange output/song output/song/tab
   ```

   - When another set of hand shapes is closer to the pitch of the recording and at most 25% harder by the program's own measure, a second tab is written to `output/song/tab/closest`.
   - `--tuning`, `--capo` and `--transpose` choose one version yourself. `--title` and `--artist` set the heading, and `--bars 1-8` arranges a part of the song.
   - When the melody is too high to play or climbs far up the neck, the program moves the highest instrumental phrases down by octaves, and the whole vocal line only as a last resort. It prints what was moved and lists it in `numbers.json`. The second tab can then be the one without moved phrases. Lines whose octave you set with an option in step 3 are never moved.
   - When the drums of a song in 4/4 or 2/4 have a clear backbeat, the tab gets percussive hits, written as X, on beats 2 and 4. They follow the recording and are left out where a low string is played. A tab that would get fewer than one hit per 8 bars gets none. `--no-hits` turns them off.

5. **Compare.** This mixes the song, moved to the key of the tab, with the guitar in `output/song/tab/compare.mp3`. Give `output/song/tab/closest` to hear the second tab.

   ```sh
   uv run python -m fingerstyle_transcriber.compare song.m4a output/song output/song/tab
   ```

## Limits

- The arranger needs a song that is mostly in quarter notes, such as 4/4 or 3/4. Single irregular bars are kept, but a song in 6/8 is refused.
- The transcription makes mistakes. Listen to the melody, chords and key on the Check page before using a tab.
- Percussive hits can appear in a song without drums, when other instruments accent beats 2 and 4. The MIDI file leaves them out, and MuseScore shows them as 0 on the tab staff of the MusicXML file.
- Playability is checked by rules for hand position, stretch and speed, not by a guitarist.

## License

The source code is released under the [MIT License](LICENSE).

The SheetSage2 model weights are licensed separately under CC BY-NC 4.0 and are limited to non-commercial use. This repository does not include audio recordings, scores or tablature of copyrighted songs.
