import sys
from types import SimpleNamespace

import pytest

from fingerstyle_transcriber import __main__ as command
from fingerstyle_transcriber import transcription
from fingerstyle_transcriber.tools import SetupError


class FakeModel:
    def to(self, device):
        return self

    def transcribe(self, audio, output_dir):
        if "broken" in audio:
            raise RuntimeError("no beats")
        (output_dir / "notation").mkdir()
        (output_dir / "notation/song_beats.txt").write_text("")
        return dict.fromkeys(("dtype", "warnings", "abc_error")) | {"peak_gpu_mib": 0}


@pytest.fixture
def steps(monkeypatch):
    steps = []

    def load(*_, **__):
        steps.append("load")
        return FakeModel()

    def load_audio(song):
        if "missing" in song.name:
            raise SetupError("audio file not found")

    free_memory = iter([2**32])
    cuda = SimpleNamespace(
        is_available=lambda: True,
        mem_get_info=lambda: (next(free_memory), 2**33),
        max_memory_reserved=lambda: 0,
        empty_cache=lambda: steps.append("release"),
        OutOfMemoryError=MemoryError,
    )
    monkeypatch.setattr(transcription, "torch", SimpleNamespace(cuda=cuda))
    monkeypatch.setattr(transcription.AutoModel, "from_pretrained", load)
    monkeypatch.setattr(command, "require_musescore", lambda: None)
    monkeypatch.setattr(command, "load_audio", load_audio)
    monkeypatch.setattr(command, "describe_corrections", str)
    monkeypatch.setattr(command, "write_corrections", lambda folder, *_: steps.append(folder.name))
    monkeypatch.setattr(command, "write_lead_sheet", lambda *_: None)
    monkeypatch.setattr(command, "render_pdf", lambda _: None)
    return steps


def test_songs_share_one_model_and_a_failed_song_stops_no_other(
    monkeypatch, capsys, tmp_path, steps
):
    songs = ["first.mp3", "missing.mp3", "broken.mp3", "last.mp3"]
    monkeypatch.setattr(sys, "argv", ["fingerstyle_transcriber", *songs, str(tmp_path)])

    with pytest.raises(SystemExit) as stopped:
        command.main()

    assert stopped.value.code == 1
    assert steps == ["load", "release", "first", "last"]
    assert capsys.readouterr().err.splitlines() == [
        "error: missing.mp3: audio file not found",
        "error: broken.mp3: RuntimeError: no beats",
    ]


def test_one_song_uses_the_output_folder_itself(monkeypatch, tmp_path, steps):
    folder = tmp_path / "song"
    monkeypatch.setattr(sys, "argv", ["fingerstyle_transcriber", "first.mp3", str(folder)])

    command.main()

    assert steps == ["load", "release", "song"]


def test_songs_that_would_share_a_folder_are_refused(tmp_path):
    with pytest.raises(ValueError, match="same file name"):
        command.song_folders([tmp_path / "a.mp3", tmp_path / "a.m4a"], tmp_path)
