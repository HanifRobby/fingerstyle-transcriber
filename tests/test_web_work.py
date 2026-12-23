import json

import pytest
from arrange_help import SOUND, write_heard_song

from fingerstyle_transcriber import (
    arrange,
    compare,
    corrections,
    lead_sheet,
    tools,
    transcription,
)
from fingerstyle_transcriber.choices import CHOICES
from fingerstyle_transcriber.corrections import write_corrections
from fingerstyle_transcriber.web.lead_sheet_work import make_lead_sheet
from fingerstyle_transcriber.web.tab_work import HALF_TAB, make_tab, remove_half_tab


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


@pytest.fixture
def arranger(monkeypatch, told):
    def run(args, before_writing):
        told.append(("arrange", args.title, args.artist))
        before_writing()
        (args.output / "closest").mkdir(parents=True)
        (args.output / "tab.pdf").write_text("new")

    def write_sounds(audio, tab):
        told.append(("play", audio, tab.name))

    monkeypatch.setattr(arrange, "run", run)
    monkeypatch.setattr(compare, "write_sounds", write_sounds)
    return told


def test_each_step_of_the_tab_is_told_before_its_work(tmp_path, arranger):
    make_tab(lambda *message: arranger.append(message), tmp_path, "source", "--Title", "Artist")

    assert arranger == [
        ("step", 0),
        ("arrange", "--Title", "Artist"),
        ("step", 1),
        ("step", 2),
        ("play", "source", "tab"),
        ("play", "source", "closest"),
    ]
    assert (tmp_path / "tab/tab.pdf").read_text() == "new"
    assert [path.name for path in tmp_path.iterdir()] == ["tab"]


def test_the_old_tab_stays_until_the_new_one_is_complete(monkeypatch, tmp_path, arranger):
    def fail(audio, tab):
        raise tools.SetupError("no sound")

    (tmp_path / "tab").mkdir()
    (tmp_path / "tab/tab.pdf").write_text("old")
    monkeypatch.setattr(compare, "write_sounds", fail)

    with pytest.raises(tools.SetupError):
        make_tab(lambda *_: None, tmp_path, "source", "Title", "")

    remove_half_tab(tmp_path)
    assert (tmp_path / "tab/tab.pdf").read_text() == "old"
    assert [path.name for path in tmp_path.iterdir()] == ["tab"]


def test_an_old_tab_that_was_moved_away_comes_back(tmp_path):
    (tmp_path / HALF_TAB / "old").mkdir(parents=True)
    (tmp_path / HALF_TAB / "old/tab.pdf").write_text("old")

    remove_half_tab(tmp_path)

    assert (tmp_path / "tab/tab.pdf").read_text() == "old"


def test_a_song_that_nobody_can_play_is_refused_in_plain_words(monkeypatch, tmp_path, told):
    def refuse(args, before_writing):
        raise arrange.NoArrangementError("bar 3: try --tuning")

    monkeypatch.setattr(arrange, "run", refuse)

    with pytest.raises(tools.SetupError, match="no way to play this song on one guitar") as error:
        make_tab(lambda *_: None, tmp_path, "source", "Title", "")

    assert "--" not in str(error.value)


@pytest.fixture
def heard_song(monkeypatch, tmp_path):
    folder = write_heard_song(tmp_path / "song")
    write_corrections(folder, SOUND, keys=[(1, "Eb:major")])
    choices = {"octaves": [], "chords": [{"bar": 1, "at": 0, "chord": "C:min"}], "key": None}
    (folder / CHOICES).write_text(json.dumps(choices))
    (folder / "tab").mkdir()
    (folder / "tab/tab.pdf").write_text("old")
    monkeypatch.setattr(tools, "load_audio", lambda _: SOUND)
    monkeypatch.setattr(lead_sheet, "render_pdf", lambda score: score.with_suffix(".pdf").touch())
    monkeypatch.setattr(compare, "write_sounds", lambda *_: None)
    return folder


def arrange_and(monkeypatch, work):
    def run(args, before_writing):
        args.output.mkdir(parents=True)
        (args.output / "tab.pdf").write_text("new")
        chords = (args.transcription / "notation/song_chords.txt").read_text()
        assert "C:min" in chords.splitlines()[0]
        work()

    monkeypatch.setattr(arrange, "run", run)


def test_the_choices_reach_the_tab_and_the_files_of_the_song(monkeypatch, heard_song):
    arrange_and(monkeypatch, lambda: None)

    make_tab(lambda *_: None, heard_song, "source", "Title", "")

    assert (heard_song / "tab/tab.pdf").read_text() == "new"
    assert (heard_song / "tab" / CHOICES).read_text() == (heard_song / CHOICES).read_text()
    assert "C:min" in (heard_song / "notation/song_chords.txt").read_text().splitlines()[0]
    report = json.loads((heard_song / "corrections.json").read_text())
    assert report["keys"]["source"] == "set by hand"
    assert (heard_song / "lead_sheet.pdf").is_file()
    assert not (heard_song / HALF_TAB).exists()


def test_a_failed_tab_leaves_the_song_and_its_choices_as_they_were(monkeypatch, heard_song):
    def refuse():
        raise arrange.NoArrangementError("too high")

    def files():
        return {p: p.read_bytes() for p in heard_song.rglob("*") if p.is_file()}

    arrange_and(monkeypatch, refuse)
    before = files()

    with pytest.raises(tools.SetupError):
        make_tab(lambda *_: None, heard_song, "source", "Title", "")

    remove_half_tab(heard_song)
    assert files() == before
