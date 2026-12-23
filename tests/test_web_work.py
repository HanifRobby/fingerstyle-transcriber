import pytest

from fingerstyle_transcriber import corrections, lead_sheet, tools, transcription
from fingerstyle_transcriber.web.lead_sheet_work import make_lead_sheet


@pytest.fixture
def told(monkeypatch):
    told = []

    def record(name, result=None):
        return lambda *arguments: told.append((name, *arguments)) or result

    monkeypatch.setattr(tools, "load_audio", record("load", "samples"))
    monkeypatch.setattr(transcription, "load_model", lambda: "model")
    monkeypatch.setattr(transcription, "transcribe", record("transcribe"))
    monkeypatch.setattr(corrections, "write_corrections", record("correct"))
    monkeypatch.setattr(lead_sheet, "write_lead_sheet", record("write", "score"))
    monkeypatch.setattr(lead_sheet, "render_pdf", record("render"))
    return told


def test_each_step_is_told_before_its_work(tmp_path, told):
    make_lead_sheet(lambda *message: told.append(message), tmp_path, "source", "Title")

    assert told == [
        ("step", 0),
        ("load", "source"),
        ("step", 1),
        ("transcribe", "model", "source", tmp_path / "model"),
        ("step", 2),
        ("correct", tmp_path, "samples"),
        ("step", 3),
        ("write", tmp_path, "Title"),
        ("render", "score"),
    ]


def test_a_card_without_enough_memory_is_not_a_failure(monkeypatch, tmp_path, told):
    def refuse():
        raise transcription.GpuBusyError("only 1024 MiB")

    monkeypatch.setattr(transcription, "load_model", refuse)

    make_lead_sheet(lambda *message: told.append(message), tmp_path, "source", "Title")

    assert told[-1] == ("busy",)
