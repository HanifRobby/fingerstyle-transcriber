import shutil
import time
import traceback
from datetime import datetime
from threading import Event, RLock, Thread

from fingerstyle_transcriber.web import computer, media
from fingerstyle_transcriber.web.check_page import describe_check
from fingerstyle_transcriber.web.child import Child
from fingerstyle_transcriber.web.lead_sheet_work import STEPS as LEAD_SHEET_STEPS
from fingerstyle_transcriber.web.lead_sheet_work import make_lead_sheet
from fingerstyle_transcriber.web.results import describe_source
from fingerstyle_transcriber.web.songs import SOURCE, readable
from fingerstyle_transcriber.web.tab_work import STEPS as TAB_STEPS
from fingerstyle_transcriber.web.tab_work import make_tab, remove_half_tab

TICK_SECONDS = 0.5
CHECK_SECONDS = 2
BUSY_SECONDS = 10
TAB_WAITING = "waiting for the tab"
WORK_STATES = ("waiting", TAB_WAITING)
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


TAB_IN_WORK = (
    "The tab of this song is being made. Wait until it is done, or stop it on the Songs page."
)


class QueueError(Exception):
    pass


class SongQueue:
    def __init__(self, songs, download):
        self.songs = songs
        self.download = download
        self.lock = RLock()
        self.closed = Event()
        self.child = self.song = self.work = None
        self.obstacles = {}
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
            if about["state"] in WORK_STATES
        ]
        if not waiting:
            return

        self.next_check = time.monotonic() + CHECK_SECONDS
        kinds = {about["state"] for _, _, about in waiting}
        self.obstacles = {kind: find_obstacle(kind, self.download) for kind in kinds}
        for song, folder, about in waiting:
            if self.obstacles[about["state"]] is None:
                self.start_work(song, folder, about)
                return

    def start_work(self, song, folder, about):
        self.song, self.work = song, about["state"]
        self.step, self.started = 0, time.monotonic()
        source, title = folder / SOURCE, about["title"]
        if self.work == TAB_WAITING:
            self.child = Child(make_tab, folder, source, title, about["artist"])
        else:
            self.child = Child(make_lead_sheet, folder, source, title)

    def follow_child(self):
        for kind, *details in self.child.new_messages() if self.child else ():
            if kind == "step":
                self.step = details[0]
                continue

            folder, work = self.songs.folders().get(self.song), self.work
            self.end_child()
            if kind == "busy":
                self.next_check = time.monotonic() + BUSY_SECONDS
                self.obstacles[work] = describe_card(computer.read_card())
            elif folder and kind == "done":
                self.songs.update(folder, state="done", problem=None)
            elif folder:
                reason = f"{details[0][:1].upper()}{details[0][1:]}"
                if work == TAB_WAITING:
                    self.leave_tab(folder, ("The tab could not be made", reason))
                else:
                    problem = ("This song could not be finished", reason)
                    self.songs.update(folder, state="failed", problem=problem)
            return

    def end_child(self):
        if self.child:
            self.child.stop()
            self.child = self.song = self.work = None

    def leave_tab(self, folder, problem=None):
        remove_half_tab(folder)
        self.songs.update(folder, state="done", problem=problem)

    def stop(self, song):
        with self.lock:
            self.follow_child()
            if song == self.song:
                folder, work = self.songs.folders().get(song), self.work
                self.end_child()
                if folder and work == TAB_WAITING:
                    self.leave_tab(folder)
                elif folder:
                    self.songs.update(folder, state="stopped", problem=STOPPED)

    def start(self, song):
        with self.lock:
            folder, about = self.find(song)
            if about["state"] in ("stopped", "failed"):
                self.songs.update(folder, state="waiting", problem=None)

    def remove(self, song):
        with self.lock:
            folder, about = self.find(song)
            if about["state"] == TAB_WAITING:
                raise QueueError("This song has finished work.")
            shutil.rmtree(folder)

    def cancel_tab(self, song):
        with self.lock:
            folder, about = self.find(song)
            if about["state"] == TAB_WAITING:
                self.leave_tab(folder)

    def add_tab(self, song):
        with self.lock:
            folder = self.songs.folders().get(song)
            about = folder and self.songs.about(folder)
            if not about or about["state"] != "done" or not (folder / SOURCE).is_file():
                raise QueueError("The tab of this song cannot be made here.")
            added = datetime.now().isoformat()
            self.songs.update(folder, state=TAB_WAITING, problem=None, added=added)

    def save_check(self, song, sent):
        with self.lock:
            folder = self.songs.folders().get(song)
            about = folder and self.songs.about(folder)
            if about and about["state"] == TAB_WAITING:
                raise QueueError(TAB_IN_WORK)
            return describe_check(self.songs, song, sent)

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
            "can_cancel": about["state"] == TAB_WAITING and song != self.song,
            "problem": about["problem"],
        }
        if song == self.song:
            elapsed = int(time.monotonic() - self.started)
            steps = TAB_STEPS if self.work == TAB_WAITING else LEAD_SHEET_STEPS
            return row | {
                "state": "running",
                "step": self.step,
                "steps": steps,
                "elapsed": elapsed,
            }
        if about["state"] in ("new", *WORK_STATES):
            return row | {"state": "waiting", "problem": self.waiting_reason(about["state"])}
        return row

    def waiting_reason(self, state):
        if state == "new":
            return LOOKING if computer.has_ffmpeg() else describe_missing("FFmpeg")
        if self.child:
            return "Waiting for its turn", f"One song is made at a time. {BY_ITSELF}."
        return self.obstacles.get(state) or ("Waiting for its turn", f"{BY_ITSELF}.")


def find_obstacle(kind, download):
    if not computer.has_ffmpeg():
        return describe_missing("FFmpeg")
    if not computer.has_musescore():
        return describe_missing("MuseScore 4")
    if kind == TAB_WAITING:
        return None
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
