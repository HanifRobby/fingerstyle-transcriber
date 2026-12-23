import http.client
import json
import time
import wave

import numpy as np

from fingerstyle_transcriber.tools import run_ffmpeg

ABOUT = {
    "title": "Song",
    "artist": "Someone",
    "file": "a.mp3",
    "kind": "Audio",
    "seconds": 20,
    "added": "2026-12-24",
    "state": "done",
    "problem": None,
}


def write_wave(path, seconds=1):
    noise = np.random.default_rng(7).integers(-3000, 3000, 8000 * seconds, dtype="<i2")
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 8000, 0, "NONE", ""))
        file.writeframes(noise.tobytes())
    return path


def write_tagged_song(path, **tags):
    source = write_wave(path.with_suffix(".wav"))
    options = [part for name, value in tags.items() for part in ("-metadata", f"{name}={value}")]
    run_ffmpeg("-i", source, *options, path)
    return path


def write_mute_video(path):
    run_ffmpeg("-f", "lavfi", "-i", "color=size=64x64:rate=5:duration=2", path)
    return path


def make_old_song(output, name, unsure=0, tab=None):
    folder = output / name
    (folder / "notation").mkdir(parents=True)
    (folder / "notation/song_beats.txt").write_text("0.0\t1\t4\t4\n")
    (folder / "lead_sheet.pdf").write_bytes(b"%PDF lead sheet")
    (folder / "model").mkdir()
    (folder / "model/result.json").write_text(json.dumps({"duration_seconds": 171.4}))
    phrases = [{"sure": True}, *[{"sure": False}] * unsure]
    lines = {
        "vocal": {"source": "automatic", "phrases": phrases},
        "instrumental": {"source": "set by hand", "phrases": [{"sure": False}]},
    }
    (folder / "corrections.json").write_text(json.dumps(lines))
    if tab:
        (folder / "tab").mkdir()
        (folder / "tab/numbers.json").write_text(json.dumps([tab]))
        (folder / "tab/tab.pdf").write_bytes(b"%PDF tab")
    return folder


def finish(tell, folder, source, title):
    (folder / "notation").mkdir()
    (folder / "notation/song_beats.txt").write_text(title)


def add_tab_page(tab):
    chord = {"at": 0, "name": "G", "continues": False}
    note = {"at": 0, "length": 4, "string": 1, "fret": 3, "role": "melody", "tied": False}
    data = {
        "shapes": "G major shapes, sounds in B major",
        "tuning": "standard tuning",
        "capo": 4,
        "transpose": -1,
        "bars": [{"number": 1, "start": 0.5, "chords": [chord], "notes": [note]}],
    }
    tab.mkdir(parents=True, exist_ok=True)
    (tab / "tab_data.json").write_text(json.dumps(data))
    endings = (".pdf", ".gp5", ".musicxml", ".mid", ".mp3", "_slow.mp3")
    names = [f"{tab.name}{ending}" for ending in endings]
    for name in (*names, "recording.mp3", "both.mp3", "guitar.mp3"):
        (tab / name).write_text(f"{tab.name}/{name}")


def wait_for(condition, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := condition():
            return found
        time.sleep(0.05)
    raise AssertionError("it did not happen in time")


def ask(web, method, path, body=None, **headers):
    here = f"127.0.0.1:{web.server_port}"
    headers = {"Host": here, "Origin": f"http://{here}"} | headers
    connection = http.client.HTTPConnection("127.0.0.1", web.server_port, timeout=10)
    try:
        connection.request(method, path, body, {k: v for k, v in headers.items() if v})
        answer = connection.getresponse()
        return answer, answer.read()
    finally:
        connection.close()


def read_songs(web):
    return json.loads(ask(web, "GET", "/api/songs")[1])
