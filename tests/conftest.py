from concurrent.futures import ThreadPoolExecutor

import pytest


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
