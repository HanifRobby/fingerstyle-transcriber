# Fingerstyle Transcriber

Fingerstyle Transcriber turns a recorded song into a solo guitar arrangement, written as tablature and standard notation.

It finds the melody, chords and rhythm of a recording, then arranges them for one guitar: melody on top, bass below, and fingerings that a guitarist can play. The result is saved as PDF, Guitar Pro, MusicXML, MIDI and MP3 files. A local web page guides you from the recording to the finished tab.

![A song is added and transcribed, a chord is checked, and the finished tab plays along with the recording](docs/images/song-to-tab.gif)

The song is "I'm Letting Go" by [Josh Woodward](https://www.joshwoodward.com/song/ImLettingGo), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), arranged for guitar by the app. The waiting time is cut.

> Status: early development.

## How it works

![App flow: FFmpeg reads the sound of a song or video, and the SheetSage2 model hears the notes. The program corrects octaves and key and finds the drum hits. You listen, and change a chord, an octave or the key until it sounds right. The program then compares 54 hand shapes and moves the highest phrases down an octave while the tab is too high for the hand. It picks the easiest version, and a second one closer to the recording when there is one, and writes PDF, Guitar Pro, MusicXML, MIDI and MP3 files.](docs/images/app-flow.svg)

- The model often writes a melody one octave too high. The app moves the voice down one octave, and moves an instrumental part down when the recording shows that it is too high. It marks the parts that it is not sure about.
- The app changes a key when the chords and the melody clearly fit another key better.
- The app stops after the transcription, so that you can listen and correct it on the Check page. A correction does not run the model again.
- The arranger compares 54 hand shapes, which come from two tunings, capo 0 to 7 and 20 transpositions. For each shape it searches the whole song for the sequence of grips with the lowest cost.
- A grip must fit four fingers and the reach of a hand, with at most four strings plucked at once, and there must be time to move to it. Position changes, barres, stretches and missing chord notes make a grip more expensive. Open strings make it cheaper.
- The Guitar Pro and MusicXML files are read again and compared with the arrangement before you see them.

| Check the transcription | Choose a version |
| --- | --- |
| ![Check page: the chords of eight bars, the melody notes under them, and buttons to change the height of a part or a chord](docs/images/check.png) | ![Versions page: an easier version up to fret 10 and a version closer to the recording up to fret 14, each with a map of the frets in every bar](docs/images/versions.png) |
| Play the recording with the melody on top, and correct a chord, an octave or the key. | The blocks show the frets that your left hand covers in each bar. |

## Model

The app downloads the model once, from Hugging Face, at a fixed revision. It has two parts:

| Part | What it does | Size | License |
| --- | --- | --- | --- |
| [SheetSage2](https://huggingface.co/m-a-p/SheetSage2) | Writes the melody, chords, beats, key and sections of a song | 0.2 GB | CC BY-NC 4.0 |
| [MERT-v2-FullSong](https://huggingface.co/m-a-p/MERT-v2-FullSong) | The music encoder that SheetSage2 is built on, with 632 million parameters | 2.5 GB | CC BY-NC 4.0 |

- The authors of SheetSage2 report an F1 score of 82.5% for vocal melodies on the RWC-Pop dataset. This score ignores octaves and note ends.
- The model runs on the GPU. Its Python code comes from the same Hugging Face repository.
- Only the transcription uses a model. The arrangement is made with rules and a search, so the same transcription gives the same tab.

## Libraries and tools

| Name | Used for |
| --- | --- |
| [PyTorch](https://pytorch.org), [Transformers](https://github.com/huggingface/transformers), [Hugging Face Hub](https://github.com/huggingface/huggingface_hub) | Download and run the model |
| [NumPy](https://numpy.org), [SciPy](https://scipy.org) | Octave check, drum detection and the search for grips |
| [music21](https://github.com/cuthbertLab/music21), [mir_eval](https://github.com/mir-evaluation/mir_eval) | Lead sheet, key and chord names |
| [pretty_midi](https://github.com/craffel/pretty-midi), [PyGuitarPro](https://github.com/Perlence/PyGuitarPro) | MIDI and Guitar Pro files |
| [MuseScore 4](https://musescore.org) | PDF files and the sound of the guitar |
| [FFmpeg](https://ffmpeg.org) | Reads recordings, changes their pitch, and mixes and writes MP3 files |
| Python standard library, HTML, CSS and JavaScript | The local web server and its pages, without a framework |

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

## Development

The browser tests open the pages in Microsoft Edge and need MuseScore 4 and FFmpeg, but no GPU. The commands run all tests, only the browser tests, and the code check.

```sh
uv run pytest
uv run pytest tests/e2e
uv run ruff check
```

## Limits

- The arranger needs a song that is mostly in quarter notes, such as 4/4 or 3/4. Single irregular bars are kept, but a song in 6/8 is refused.
- The transcription makes mistakes. Listen to the melody, chords and key on the Check page before using a tab.
- Percussive hits can appear in a song without drums, when other instruments accent beats 2 and 4. The MIDI file leaves them out, and MuseScore shows them as 0 on the tab staff of the MusicXML file.
- Playability is checked by rules for hand position, stretch and speed, not by a guitarist.

## License

The source code is released under the [MIT License](LICENSE).

The model weights are licensed separately under CC BY-NC 4.0 and are limited to non-commercial use.

The images show a few bars arranged from "I'm Letting Go" by Josh Woodward (CC BY 4.0). This repository contains no recordings, and no scores or tablature of other songs.
