import json
from concurrent.futures import ThreadPoolExecutor
from threading import Thread

import pytest
from web_help import make_old_song

from fingerstyle_transcriber import model_files
from fingerstyle_transcriber.arrange import main
from fingerstyle_transcriber.tab_data import TAB_DATA
from fingerstyle_transcriber.web import computer, song_queue
from fingerstyle_transcriber.web.computer import Card
from fingerstyle_transcriber.web.server import WebServer


@pytest.fixture
def one_thread(monkeypatch):
    monkeypatch.setattr(
        "fingerstyle_transcriber.arrange.worker_pool", lambda: ThreadPoolExecutor(1)
    )


@pytest.fixture
def transcription(tmp_path):
    def write(name, rows):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("\n".join("\t".join(map(str, row)) for row in rows), encoding="utf-8")

    beats = [1, 2, *[1, 2, 3, 4] * 2, 1]
    write("notation/song_beats.txt", [(i / 2, beat, 4, 4) for i, beat in enumerate(beats)])
    write("notation/song_keys.txt", [(0, 3, "D:major"), (3, 5, "Bb:major")])
    write("notation/song_structures.txt", [(0, 3, "intro"), (3, 5, "verse")])
    write("notation/song_chords.txt", [(0, 1, "N"), (1, 3, "D:maj/3"), (3, 5, "Bb:maj")])
    write("melody_vocal.lab", [(0.5, 1, 62), (2.75, 3, 65)])
    write("melody_instrumental.lab", [(1, 1.5, 74), (2.5, 3, 77), (3, 4, 70)])
    return tmp_path


@pytest.fixture
def arranged(monkeypatch, one_thread, tmp_path):
    for name in ("require_musescore", "require_ffmpeg", "render_tab_pdf", "render_audio"):
        monkeypatch.setattr(f"fingerstyle_transcriber.arrange.{name}", lambda *_: None)

    def run(source, *more):
        options = ["--tuning", "standard", "--capo", "0", "--transpose", "0", *more]
        monkeypatch.setattr("sys.argv", ["arrange", str(source), str(tmp_path / "tab"), *options])
        main()
        return json.loads((tmp_path / "tab" / TAB_DATA).read_text(encoding="utf-8"))

    return run


def finish(tell, folder, source, title):
    (folder / "notation").mkdir()
    (folder / "notation/song_beats.txt").write_text(title)


@pytest.fixture
def web(monkeypatch, tmp_path):
    monkeypatch.setattr(song_queue, "TICK_SECONDS", 0.02)
    monkeypatch.setattr(song_queue, "CHECK_SECONDS", 0)
    monkeypatch.setattr(song_queue, "make_lead_sheet", finish)
    monkeypatch.setattr(computer, "read_card", lambda: Card("RTX 3070 Ti", 8192, 6300))
    monkeypatch.setattr(computer, "has_musescore", lambda: True)
    monkeypatch.setattr(model_files, "missing_files", list)
    make_old_song(tmp_path / "output", "older")
    (tmp_path / "secret.pdf").write_text("secret")
    web = WebServer(0, tmp_path / "output")
    Thread(target=web.serve_forever, args=(0.02,), daemon=True).start()
    yield web
    web.shutdown()
    web.close()
