import pytest

from fingerstyle_transcriber import tools


def test_missing_programs_and_filters_are_explained(monkeypatch, tmp_path):
    monkeypatch.setattr(tools, "MUSESCORE", tmp_path / "missing.exe")
    with pytest.raises(tools.SetupError, match="MuseScore 4 was not found"):
        tools.run_musescore("-o", "a", "b")

    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    with pytest.raises(tools.SetupError, match="FFmpeg was not found"):
        tools.require_ffmpeg()


def test_a_missing_filter_is_named(monkeypatch):
    listing = " ... loudnorm A->A text\n"
    result = type("Result", (), {"stdout": listing})
    monkeypatch.setattr(tools.shutil, "which", lambda name: "ffmpeg")
    monkeypatch.setattr(tools.subprocess, "run", lambda *_, **__: result)

    with pytest.raises(tools.SetupError, match="lacks the filter rubberband"):
        tools.require_ffmpeg("loudnorm", "rubberband")
