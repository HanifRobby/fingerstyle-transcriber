import shutil
import time
import traceback
from threading import Event, RLock, Thread

from fingerstyle_transcriber.web import computer, media
from fingerstyle_transcriber.web.child import Child
from fingerstyle_transcriber.web.lead_sheet_work import make_lead_sheet
from fingerstyle_transcriber.web.results import describe_source
from fingerstyle_transcriber.web.songs import SOURCE, readable

TICK_SECONDS = 0.5
CHECK_SECONDS = 2
BUSY_SECONDS = 10
BY_ITSELF = "This song starts by itself"

UNREADABLE = (
    "This file cannot be read",
    "It is not audio or video, or it is damaged. Add another copy.",
)
NO_SOUND = (
    "No sound in this video",
    "The file has a picture but no audio track. Add a version with sound.",
)
LOOKING = ("Looking at the file", "This takes a moment.")
STOPPED = ("Stopped", "You stopped this song before it was finished.")


class QueueError(Exception):
    pass


class SongQueue:
    def __init__(self, songs, download):
        self.songs = songs
        self.download = download
        self.lock = RLock()
        self.closed = Event()
        self.child = self.song = self.obstacle = None
        self.step = self.started = self.next_check = 0
        self.thread = Thread(target=self.keep_going)

    def open(self):
        self.thread.start()

    def close(self):
        self.closed.set()
        if self.thread.is_alive():
            self.thread.join()
        with self.lock:
            self.end_child()

    def keep_going(self):
        while not self.closed.wait(TICK_SECONDS):
            try:
                self.tick()
            except Exception:
                traceback.print_exc()

    def tick(self):
        with self.lock:
            self.follow_child()
            self.read_new_file()
            if self.child is None and time.monotonic() >= self.next_check:
                self.start_next()

    def read_new_file(self):
        new = [item for item in self.songs.unfinished().values() if item[1]["state"] == "new"]
        if not new or not computer.has_ffmpeg():
            return

        folder, about = new[0]
        found = media.read_media(folder / SOURCE)
        if found is None:
            changes = {"state": "refused", "problem": UNREADABLE}
        else:
            changes = {name: found[name] for name in ("kind", "seconds")}
            if found["has_sound"]:
                changes["title"] = readable(found["title"]) or about["title"]
                changes["artist"] = readable(found["artist"])
                changes["state"] = "waiting"
            else:
                changes |= {"state": "refused", "problem": NO_SOUND}
        self.songs.update(folder, **changes)

    def start_next(self):
        waiting = [
            (song, folder, about)
            for song, (folder, about) in self.songs.unfinished().items()
            if about["state"] == "waiting"
        ]
        if not waiting:
            return

        self.next_check = time.monotonic() + CHECK_SECONDS
        self.obstacle = find_obstacle(self.download)
        if self.obstacle is None:
            self.song, folder, about = waiting[0]
            self.step, self.started = 0, time.monotonic()
            self.child = Child(make_lead_sheet, folder, folder / SOURCE, about["title"])

    def follow_child(self):
        for kind, *details in self.child.new_messages() if self.child else ():
            if kind == "step":
                self.step = details[0]
                continue

            folder = self.songs.folders().get(self.song)
            self.end_child()
            if kind == "busy":
                self.next_check = time.monotonic() + BUSY_SECONDS
                self.obstacle = describe_card(computer.read_card())
            elif folder and kind == "done":
                self.songs.update(folder, state="done", problem=None)
            elif folder:
                reason = f"{details[0][:1].upper()}{details[0][1:]}"
                problem = ("This song could not be finished", reason)
                self.songs.update(folder, state="failed", problem=problem)
            return

    def end_child(self):
        if self.child:
            self.child.stop()
            self.child = self.song = None

    def stop(self, song):
        with self.lock:
            self.follow_child()
            if song == self.song:
                folder = self.songs.folders().get(song)
                self.end_child()
                if folder:
                    self.songs.update(folder, state="stopped", problem=STOPPED)

    def start(self, song):
        with self.lock:
            folder, about = self.find(song)
            if about["state"] in ("stopped", "failed"):
                self.songs.update(folder, state="waiting", problem=None)

    def remove(self, song):
        with self.lock:
            folder, _ = self.find(song)
            shutil.rmtree(folder)

    def find(self, song):
        found = self.songs.unfinished().get(song)
        if found is None or song == self.song:
            raise QueueError("This song is not waiting.")
        return found

    def rows(self):
        with self.lock:
            self.follow_child()
            songs = self.songs.unfinished().items()
            return [self.describe(song, about) for song, (_, about) in songs]

    def describe(self, song, about):
        row = {
            "id": song,
            "title": about["file" if about["state"] == "refused" else "title"],
            "note": describe_source(about["artist"] or about["kind"], about["seconds"]),
            "state": about["state"],
            "problem": about["problem"],
        }
        if song == self.song:
            elapsed = int(time.monotonic() - self.started)
            return row | {"state": "running", "step": self.step, "elapsed": elapsed}
        if about["state"] in ("new", "waiting"):
            return row | {"state": "waiting", "problem": self.waiting_reason(about["state"])}
        return row

    def waiting_reason(self, state):
        if state == "new":
            return LOOKING if computer.has_ffmpeg() else describe_missing("FFmpeg")
        if self.child:
            return "Waiting for its turn", f"One song is made at a time. {BY_ITSELF}."
        return self.obstacle or ("Waiting for its turn", f"{BY_ITSELF}.")


def find_obstacle(download):
    if not computer.has_ffmpeg():
        return describe_missing("FFmpeg")
    if not computer.has_musescore():
        return describe_missing("MuseScore 4")
    if not download.state()["ready"]:
        return describe_missing("the transcription model")
    return describe_card(computer.read_card())


def describe_missing(name):
    return f"Waiting for {name}", f"See This computer for how to get it. {BY_ITSELF} after that."


def describe_card(card):
    if card is None:
        return "Waiting for a graphics card", "No NVIDIA graphics card was found on this computer."
    needed = computer.gigabytes(computer.NEEDED_MIB)
    if not card.is_large_enough:
        return "Waiting for a larger graphics card", f"A song needs a card with {needed} GB."
    if not card.is_free:
        return (
            "Waiting for the graphics card",
            f"Another program is using it. {BY_ITSELF} when {needed} GB is free "
            f"(now {computer.gigabytes(card.free)} GB).",
        )
    return None
