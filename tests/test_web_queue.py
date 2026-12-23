import io
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest
from web_help import make_old_song, wait_for, write_mute_video, write_wave

from fingerstyle_transcriber.tools import SetupError
from fingerstyle_transcriber.web import computer, song_queue
from fingerstyle_transcriber.web.computer import Card
from fingerstyle_transcriber.web.results import finished_songs
from fingerstyle_transcriber.web.song_queue import QueueError, SongQueue
from fingerstyle_transcriber.web.songs import Songs
from fingerstyle_transcriber.web.tab_work import HALF_TAB

FREE_CARD = Card("RTX 3070 Ti", 8192, 6144)
BUSY_CARD = Card("RTX 3070 Ti", 8192, 1300)


class ReadyDownload:
    def state(self):
        return {"ready": True}


def finish(tell, folder, source, title):
    for step in range(4):
        tell("step", step)
    (folder / "notation").mkdir()
    (folder / "notation/song_beats.txt").write_text(title)


def wait_forever(tell, folder, source, title):
    helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    (folder / "processes.txt").write_text(f"{os.getpid()} {helper.pid}")
    tell("step", 1)
    time.sleep(600)


def fail_first(tell, folder, source, title):
    if title == "first":
        raise SetupError("the model found no beats")
    finish(tell, folder, source, title)


def crash(tell, folder, source, title):
    os._exit(3)


def find_busy_card(tell, folder, source, title):
    tell("busy")


def finish_tab(tell, folder, source, title, artist):
    tell("step", 2)
    (folder / "tab").mkdir(exist_ok=True)
    (folder / "tab/tab.pdf").write_text(f"{title} by {artist}")


def refuse_tab(tell, folder, source, title, artist):
    (folder / HALF_TAB).mkdir()
    raise SetupError("the melody is too high")


def use_a_pool(tell, folder, source, title, artist):
    (folder / HALF_TAB).mkdir()
    with ProcessPoolExecutor(2) as pool:
        helpers = {pool.submit(find_process).result() for _ in range(20)}
        (folder / "processes.txt").write_text(" ".join(map(str, [os.getpid(), *helpers])))
        tell("step", 1)
        pool.submit(time.sleep, 600).result()


def find_process():
    time.sleep(0.05)
    return os.getpid()


def is_running(process):
    listing = subprocess.run(
        ["tasklist", "/FI", f"PID eq {process}", "/NH"], capture_output=True, text=True
    )
    return str(process) in listing.stdout


@pytest.fixture
def songs(monkeypatch, tmp_path):
    monkeypatch.setattr(song_queue, "TICK_SECONDS", 0.02)
    monkeypatch.setattr(song_queue, "CHECK_SECONDS", 0)
    monkeypatch.setattr(computer, "read_card", lambda: FREE_CARD)
    monkeypatch.setattr(computer, "has_musescore", lambda: True)
    return Songs(tmp_path / "output")


@pytest.fixture
def open_queue(monkeypatch, songs):
    opened = []

    def start(work, tab_work=finish_tab):
        monkeypatch.setattr(song_queue, "make_lead_sheet", work)
        monkeypatch.setattr(song_queue, "make_tab", tab_work)
        opened.append(SongQueue(songs, ReadyDownload()))
        opened[-1].open()
        return opened[-1]

    yield start
    for queue in opened:
        queue.close()


def add(songs, path):
    content = path.read_bytes()
    songs.add(path.name, io.BytesIO(content), len(content))


def states(queue):
    return [(row["title"], row["state"]) for row in queue.rows()]


def test_a_bad_file_or_a_failed_song_stops_no_other(songs, open_queue, tmp_path):
    text = tmp_path / "words.mp3"
    text.write_text("only words")
    for path in (
        write_wave(tmp_path / "first.wav"),
        text,
        write_mute_video(tmp_path / "mute.mp4"),
        write_wave(tmp_path / "last.wav"),
    ):
        add(songs, path)

    queue = open_queue(fail_first)

    wait_for(lambda: finished_songs(songs) and all(row["title"] != "last" for row in queue.rows()))
    assert [(row["title"], row["problem"][0]) for row in queue.rows()] == [
        ("first", "This song could not be finished"),
        ("words.mp3", "This file cannot be read"),
        ("mute.mp4", "No sound in this video"),
    ]
    assert queue.rows()[0]["problem"][1] == "The model found no beats"
    assert queue.rows()[2]["note"] == "Video, 0:02"
    assert [row["title"] for row in finished_songs(songs)] == ["last"]


def test_stop_ends_the_song_and_every_program_it_started(songs, open_queue, tmp_path):
    add(songs, write_wave(tmp_path / "first.wav"))
    queue = open_queue(wait_forever)
    row = wait_for(lambda: next((r for r in queue.rows() if r.get("step") == 1), None))
    folder = songs.folders()[row["id"]]
    processes = (folder / "processes.txt").read_text().split()
    assert all(map(is_running, processes))

    queue.stop(row["id"])

    assert not any(map(is_running, processes))
    assert states(queue) == [("first", "stopped")]
    queue.start(row["id"])
    assert wait_for(lambda: states(queue) == [("first", "running")])


def test_one_song_runs_at_a_time(songs, open_queue, tmp_path):
    for name in ("first.wav", "second.wav"):
        add(songs, write_wave(tmp_path / name))

    queue = open_queue(wait_forever)

    wait_for(lambda: ("first", "running") in states(queue) and queue.rows()[1]["note"] != "File")
    assert states(queue) == [("first", "running"), ("second", "waiting")]
    assert queue.rows()[1]["problem"][0] == "Waiting for its turn"


def test_a_closed_server_leaves_a_waiting_song(songs, open_queue, tmp_path):
    add(songs, write_wave(tmp_path / "first.wav"))
    queue = open_queue(wait_forever)
    row = wait_for(lambda: next((r for r in queue.rows() if r.get("step") == 1), None))
    processes = (songs.folders()[row["id"]] / "processes.txt").read_text().split()

    queue.close()

    assert not any(map(is_running, processes))
    again = SongQueue(Songs(songs.output), ReadyDownload())
    assert states(again) == [("first", "waiting")]
    assert finished_songs(songs) == []


def test_a_song_waits_for_the_graphics_card_and_starts_by_itself(
    monkeypatch, songs, open_queue, tmp_path
):
    monkeypatch.setattr(computer, "read_card", lambda: BUSY_CARD)
    add(songs, write_wave(tmp_path / "first.wav"))
    queue = open_queue(finish)

    wait_for(lambda: queue.rows()[0]["problem"][0] == "Waiting for the graphics card")
    assert "when 4 GB is free (now 1.2 GB)" in queue.rows()[0]["problem"][1]

    monkeypatch.setattr(computer, "read_card", lambda: FREE_CARD)
    assert wait_for(lambda: finished_songs(songs))


def test_a_card_that_fills_up_during_the_start_sends_the_song_back(songs, open_queue, tmp_path):
    add(songs, write_wave(tmp_path / "first.wav"))
    queue = open_queue(find_busy_card)

    wait_for(lambda: queue.next_check > time.monotonic() + 5)

    assert states(queue) == [("first", "waiting")]


def test_a_song_waits_for_a_missing_program(monkeypatch, songs, open_queue, tmp_path):
    monkeypatch.setattr(computer, "has_ffmpeg", lambda: False)
    add(songs, write_wave(tmp_path / "first.wav"))
    queue = open_queue(finish)

    time.sleep(0.2)
    assert states(queue) == [("first", "waiting")]
    assert queue.rows()[0]["problem"][0] == "Waiting for FFmpeg"

    monkeypatch.setattr(computer, "has_ffmpeg", lambda: True)
    assert wait_for(lambda: finished_songs(songs))


def test_a_process_that_dies_gives_a_failed_song(songs, open_queue, tmp_path):
    add(songs, write_wave(tmp_path / "first.wav"))
    queue = open_queue(crash)

    assert wait_for(lambda: states(queue) == [("first", "failed")])


def test_only_a_waiting_song_can_be_removed(songs, open_queue, tmp_path):
    add(songs, write_wave(tmp_path / "first.wav"))
    queue = open_queue(wait_forever)
    song = wait_for(lambda: next((r for r in queue.rows() if r["state"] == "running"), None))["id"]

    with pytest.raises(QueueError):
        queue.remove(song)

    queue.stop(song)
    queue.remove(song)
    assert list(songs.output.iterdir()) == []


def finished_song(songs, tmp_path):
    add(songs, write_wave(tmp_path / "first.wav"))
    ((song, (folder, _)),) = songs.unfinished().items()
    (folder / "notation").mkdir()
    (folder / "notation/song_beats.txt").write_text("")
    songs.update(folder, state="done", artist="Someone")
    return song, folder


def test_a_tab_is_made_while_a_transcription_waits_for_the_card(
    monkeypatch, songs, open_queue, tmp_path
):
    monkeypatch.setattr(computer, "read_card", lambda: BUSY_CARD)
    song, folder = finished_song(songs, tmp_path)
    add(songs, write_wave(tmp_path / "waiting.wav"))
    queue = open_queue(finish)
    wait_for(lambda: "graphics card" in queue.rows()[0]["problem"][0])

    queue.add_tab(song)

    (row,) = wait_for(lambda: finished_songs(songs))
    assert (row["id"], row["pdf"]) == (song, "tab")
    assert (folder / "tab/tab.pdf").read_text() == "first by Someone"
    assert states(queue) == [("waiting", "waiting")]


def test_a_refused_tab_keeps_the_song_and_says_why(songs, open_queue, tmp_path):
    song, folder = finished_song(songs, tmp_path)
    queue = open_queue(finish, refuse_tab)

    queue.add_tab(song)

    (row,) = wait_for(lambda: finished_songs(songs))
    assert (row["line"], row["more"]) == ("The tab could not be made", "The melody is too high")
    assert row["can_make_tab"]
    assert not (folder / HALF_TAB).exists()


def test_stop_ends_the_tab_and_its_helpers_and_keeps_the_song(songs, open_queue, tmp_path):
    song, folder = finished_song(songs, tmp_path)
    queue = open_queue(finish, use_a_pool)
    queue.add_tab(song)
    (row,) = wait_for(lambda: [r for r in queue.rows() if r.get("step") == 1])
    assert row["steps"][1] == "Write the tab"
    processes = (folder / "processes.txt").read_text().split()
    assert len(processes) >= 2
    assert all(map(is_running, processes))

    queue.stop(song)

    assert not any(map(is_running, processes))
    assert not (folder / HALF_TAB).exists()
    assert [row["can_make_tab"] for row in finished_songs(songs)] == [True]


def test_a_waiting_tab_can_be_cancelled_but_its_song_never_removed(songs, tmp_path):
    song, folder = finished_song(songs, tmp_path)
    queue = SongQueue(songs, ReadyDownload())
    queue.add_tab(song)
    assert queue.rows()[0]["can_cancel"]

    with pytest.raises(QueueError):
        queue.remove(song)
    with pytest.raises(QueueError):
        queue.add_tab(song)
    queue.cancel_tab(song)

    assert (folder / "source").is_file()
    assert [row["id"] for row in finished_songs(songs)] == [song]


def test_a_song_without_its_recording_gets_no_tab_here(songs, tmp_path):
    make_old_song(songs.output, "older")
    (row,) = finished_songs(songs)
    queue = SongQueue(songs, ReadyDownload())

    assert not row["can_make_tab"]
    for song in (row["id"], "unknown"):
        with pytest.raises(QueueError):
            queue.add_tab(song)


def test_a_killed_server_leaves_no_helper_of_the_tab(tmp_path):
    code = """
import sys, time
from pathlib import Path
from test_web_queue import use_a_pool
from fingerstyle_transcriber.web.child import Child
if __name__ == "__main__":
    child = Child(use_a_pool, Path(sys.argv[1]), "", "", "")
    time.sleep(600)
"""
    script = tmp_path / "server.py"
    script.write_text(code)
    paths = os.pathsep.join([str(Path(__file__).parent), *sys.path])
    environment = os.environ | {"PYTHONPATH": paths}
    server = subprocess.Popen([sys.executable, script, tmp_path], env=environment)
    written = tmp_path / "processes.txt"
    try:
        processes = wait_for(lambda: written.is_file() and written.read_text().split())
        assert all(map(is_running, processes))
    finally:
        server.kill()
        server.wait()

    wait_for(lambda: not any(map(is_running, processes)))
