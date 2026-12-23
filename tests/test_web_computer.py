import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import numpy as np
import pytest
from huggingface_hub import constants
from web_help import wait_for

from fingerstyle_transcriber import model_files, tools
from fingerstyle_transcriber.web import computer
from fingerstyle_transcriber.web.computer import Card
from fingerstyle_transcriber.web.download import Download
from fingerstyle_transcriber.web.parts import describe_computer
from fingerstyle_transcriber.web.song_queue import describe_card

WEIGHTS = np.random.default_rng(11).bytes(60_000_000)
HASH = "a" * 64
REVISION = "b" * 40


class NoDownload:
    def state(self):
        return {"ready": False, "bytes": 0, "total": 10, "running": False, "problem": None}


def test_missing_parts_come_first_with_the_way_to_get_them(monkeypatch, tmp_path):
    monkeypatch.setattr(tools, "MUSESCORE", tmp_path / "missing.exe")
    monkeypatch.setattr(computer, "has_ffmpeg", lambda: True)
    monkeypatch.setattr(computer, "read_card", lambda: Card("RTX 3070 Ti", 8192, 1300))

    found = describe_computer(NoDownload())

    names = [(part["name"], part["ready"]) for part in found["parts"]]
    assert names == [
        ("Transcription model", False),
        ("MuseScore 4", False),
        ("Graphics card", True),
        ("FFmpeg", True),
    ]
    assert found["heading"] == "Two things left before the first song"
    assert found["parts"][1]["command"] == "winget install MuseScore.MuseScore"
    assert "non-commercial use only" in found["parts"][0]["note"]
    assert found["parts"][2]["note"] == "RTX 3070 Ti with 1.2 of 8 GB free. A song needs 4 GB."


def test_a_card_is_missing_too_small_busy_or_free():
    assert describe_card(None)[0] == "Waiting for a graphics card"
    assert describe_card(Card("GTX 1050", 2048, 2048))[0] == "Waiting for a larger graphics card"
    assert "(now 3.9 GB)" in describe_card(Card("RTX 3070 Ti", 8192, 4095))[1]
    assert describe_card(Card("RTX 3070 Ti", 8192, 4096)) is None


def test_the_card_is_read_from_the_driver(monkeypatch):
    answer = type("Answer", (), {"stdout": "NVIDIA GeForce RTX 3070 Ti, 8192, 6317\n"})
    monkeypatch.setattr(computer.subprocess, "run", lambda *_, **__: answer)
    assert computer.read_card() == Card("RTX 3070 Ti", 8192, 6317)

    answer.stdout = "NVIDIA-SMI has failed\n"
    assert computer.read_card() is None


def test_a_program_installed_after_the_start_is_found(monkeypatch, tmp_path):
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setenv("PATH", "C:\\nothing")
    monkeypatch.setattr(computer.winreg, "QueryValueEx", lambda *_: (f"C:\\more;{tmp_path}", 1))

    assert computer.has_ffmpeg()


class SlowHub(BaseHTTPRequestHandler):
    starts = []

    def do_HEAD(self):
        self.send_head(0)

    def do_GET(self):
        start = int(re.match(r"bytes=(\d+)-", self.headers.get("Range", "bytes=0-"))[1])
        self.starts.append(start)
        self.send_head(start)
        try:
            for at in range(start, len(WEIGHTS), 1_000_000):
                self.wfile.write(WEIGHTS[at : at + 1_000_000])
                time.sleep(0.02)
        except OSError:
            pass

    def send_head(self, start):
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(WEIGHTS) - start))
        self.send_header("Content-Range", f"bytes {start}-{len(WEIGHTS) - 1}/{len(WEIGHTS)}")
        self.send_header("ETag", f'"{HASH}"')
        self.send_header("X-Repo-Commit", REVISION)
        self.end_headers()

    def log_message(self, *_):
        pass


@pytest.fixture
def hub(monkeypatch, tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHub)
    Thread(target=server.serve_forever, daemon=True).start()
    SlowHub.starts.clear()
    monkeypatch.setenv("HF_ENDPOINT", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    sizes = {("some/model", REVISION): {"model.safetensors": len(WEIGHTS)}}
    monkeypatch.setattr(model_files, "FILE_SIZES", sizes)
    monkeypatch.setattr(model_files, "WEIGHT_HASHES", {"some/model": HASH})
    yield server
    server.shutdown()
    server.server_close()


def test_a_paused_download_continues_where_it_was(hub, tmp_path):
    download = Download()
    download.start()
    wait_for(lambda: download.state()["bytes"] > 0)
    download.pause()
    paused = download.state()
    time.sleep(0.3)
    assert download.state() == paused
    assert 0 < paused["bytes"] < paused["total"]
    assert not paused["running"]

    again = Download()
    assert again.state()["bytes"] == paused["bytes"]
    again.start()
    wait_for(lambda: again.state()["ready"] and not again.state()["running"])

    assert SlowHub.starts == [0, paused["bytes"]]
    (file,) = Path(tmp_path).glob("models--some--model/snapshots/*/model.safetensors")
    assert file.read_bytes() == WEIGHTS


def test_a_download_that_fails_says_so(hub, monkeypatch):
    monkeypatch.setattr(SlowHub, "do_HEAD", lambda self: self.send_error(404))
    download = Download()
    download.start()

    problem = wait_for(lambda: download.state()["problem"])

    assert problem.startswith("The download stopped. Check the internet connection")
    assert not download.state()["running"]
