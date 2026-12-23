import json

import numpy as np
import pytest
from web_help import write_wave

from fingerstyle_transcriber import compare
from fingerstyle_transcriber.arrange import read_song, recorded_notes
from fingerstyle_transcriber.arrangement import (
    ArrangerSettings,
    arrange,
)
from fingerstyle_transcriber.compare import (
    RATE,
    busiest_window,
    compare_tab,
    join_excerpts,
    place_notes,
    write_sounds,
)
from fingerstyle_transcriber.fretboard import Guitar
from fingerstyle_transcriber.lead_sheet import BeatGrid
from fingerstyle_transcriber.tools import load_audio

MP3_START_DELAY = 1105


def test_guitar_notes_start_at_the_recorded_times():
    samples = {60: np.ones(RATE, dtype=np.float32), 64: np.ones(RATE, dtype=np.float32)}
    notes = [(0.5, 0.7, 60, 100), (299.123, 299.5, 64, 50), (-1, 0.2, 60, 100)]

    track = place_notes(notes, samples, 300)

    onsets = np.flatnonzero((track[1:] > 0) & (track[:-1] == 0)) + 1
    assert onsets.tolist() == [round(0.5 * RATE), round(299.123 * RATE)]
    assert track[onsets[1]] == pytest.approx(0.25)
    assert len(track) == 300 * RATE


def test_arrangement_follows_uneven_recorded_beats(tmp_path):
    (tmp_path / "notation").mkdir()
    times = [0.2, 0.7, 1.3, 1.8, 2.2, 2.8, 3.5, 4.0, 4.4]
    files = {
        "notation/song_beats.txt": [(t, i % 4 + 1, 4, 4) for i, t in enumerate(times)],
        "notation/song_keys.txt": [(0.2, 4.4, "C:major")],
        "notation/song_structures.txt": [(0.2, 4.4, "verse")],
        "notation/song_chords.txt": [(0.2, 4.4, "C:maj")],
        "melody_vocal.lab": [(0.2, 1.3, 64), (2.2, 3.5, 67)],
        "melody_instrumental.lab": [],
    }
    for name, rows in files.items():
        text = "\n".join("\t".join(map(str, row)) for row in rows)
        (tmp_path / name).write_text(text, encoding="utf-8")
    song, _, _ = read_song(tmp_path, 2, 2)
    arrangement = arrange(song, Guitar(), ArrangerSettings())

    notes = recorded_notes(
        arrangement, BeatGrid([tuple(map(str, row)) for row in files["notation/song_beats.txt"]])
    )

    assert min(start for start, *_ in notes) == pytest.approx(2.2)
    assert (2.2, 3.5) in [(start, end) for start, end, pitch, _ in notes if pitch == 67]


def test_seconds_continue_past_the_last_beat():
    grid = BeatGrid([[i / 2, i % 4 + 1, 4, 4] for i in range(9)])

    assert [grid.seconds(step) for step in (-4, 2, 40)] == [-0.5, 0.25, 5]


def test_excerpts_are_joined_with_a_pause():
    track = np.ones(10 * RATE, dtype=np.float32)

    assert len(join_excerpts(track, [(0, 2), (5, 6)])) == 4 * RATE
    assert busiest_window([1, 10, 10.5, 11, 30], 5) == (9.5, 14.5)


def test_the_recording_plays_in_the_nearest_octave_of_the_tab(monkeypatch, tmp_path, capsys):
    sound = np.ones(RATE, dtype=np.float32)
    commands = []
    monkeypatch.setattr(compare, "require_ffmpeg", lambda *_: None)
    monkeypatch.setattr(compare, "load_audio", lambda *_: sound)
    monkeypatch.setattr(compare, "render_pitches", lambda pitches, _: dict.fromkeys(pitches, sound))
    monkeypatch.setattr(compare, "run_ffmpeg", lambda *command: commands.append(command))
    recording = {"transpose": 11, "notes": [(0, 0.5, 60, 100)]}
    (tmp_path / "recording.json").write_text(json.dumps(recording), encoding="utf-8")

    compare_tab(tmp_path / "song.wav", tmp_path)

    (command,) = commands
    graph = command[command.index("-filter_complex") + 1]
    assert graph.startswith(f"[0]rubberband=pitch={2 ** (-1 / 12)},")
    assert "song moved by -1 semitones" in capsys.readouterr().out


def test_the_three_sound_files_have_one_length_and_one_timing(monkeypatch, tmp_path):
    def plucks(pitches, _):
        fade = np.exp(-np.arange(RATE) / 4000, dtype=np.float32)
        tone = np.sin(np.arange(RATE, dtype=np.float32) * 0.06) * fade
        return dict.fromkeys(pitches, tone)

    monkeypatch.setattr(compare, "render_pitches", plucks)
    recording = {"transpose": 3, "notes": [(1.5, 2, 60, 100)], "hits": []}
    (tmp_path / "recording.json").write_text(json.dumps(recording), encoding="utf-8")

    write_sounds(write_wave(tmp_path / "song.wav", seconds=4), tmp_path)

    names = ("recording.mp3", "guitar.mp3", "both.mp3")
    sounds = {name: load_audio(tmp_path / name, RATE) for name in names}
    assert {len(sound) for sound in sounds.values()} == {len(sounds["both.mp3"])}
    assert len(sounds["both.mp3"]) == pytest.approx(4 * RATE, abs=0.05 * RATE)
    assert not any(b"Info" in (tmp_path / name).read_bytes()[:2000] for name in names)
    guitar = np.abs(sounds["guitar.mp3"])
    onset = np.argmax(guitar > guitar.max() / 4) - MP3_START_DELAY
    assert onset == pytest.approx(1.5 * RATE, abs=0.02 * RATE)
