import hashlib
import json
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from threading import RLock

ABOUT = "song.json"
ABOUT_KEYS = {"title", "artist", "file", "kind", "seconds", "added", "state", "problem"}
SOURCE = "source"
HALF_SOURCE = "source.part"
LONGEST_NAME = 200
CHUNK = 1 << 20


class UploadError(Exception):
    pass


def readable(text):
    kept = "".join(letter if letter.isprintable() else " " for letter in text)
    return " ".join(kept.split())[:LONGEST_NAME].strip()


def label_of(file_name):
    return readable(file_name.replace("\\", "/").rsplit("/", 1)[-1]) or "Song"


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class Songs:
    def __init__(self, output):
        self.output = output.resolve()
        self.lock = RLock()
        self.output.mkdir(parents=True, exist_ok=True)
        for half in self.output.glob(f"*/{HALF_SOURCE}"):
            shutil.rmtree(half.parent, ignore_errors=True)

    def folders(self):
        return {
            hashlib.sha256(folder.name.encode()).hexdigest()[:16]: folder
            for folder in self.output.iterdir()
            if folder.is_dir()
        }

    def add(self, file_name, stream, length):
        if shutil.disk_usage(self.output).free < length:
            raise UploadError("There is not enough free disk space for this file.")

        folder = self.output / f"{datetime.now():%Y-%m-%d}-{uuid.uuid4().hex[:12]}"
        folder.mkdir()
        try:
            save_upload(stream, length, folder / HALF_SOURCE)
            (folder / HALF_SOURCE).rename(folder / SOURCE)
            label = label_of(file_name)
            about = {
                "title": PurePosixPath(label).stem or label,
                "artist": "",
                "file": label,
                "kind": "File",
                "seconds": None,
                "state": "new",
                "problem": None,
            }
            with self.lock:
                self.save(folder, about | {"added": self.next_time().isoformat()})
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def next_time(self):
        known = [about["added"] for about in map(self.about, self.folders().values()) if about]
        now = datetime.now()
        if not known:
            return now
        return max(now, datetime.fromisoformat(max(known)) + timedelta(microseconds=1))

    def about(self, folder):
        with self.lock:
            about = read_json(folder / ABOUT)
        return about if isinstance(about, dict) and about.keys() >= ABOUT_KEYS else None

    def save(self, folder, about):
        with self.lock:
            fresh = folder / f"{ABOUT}.new"
            fresh.write_text(json.dumps(about, indent=2), encoding="utf-8")
            fresh.replace(folder / ABOUT)

    def update(self, folder, **changes):
        with self.lock:
            self.save(folder, self.about(folder) | changes)

    def unfinished(self):
        found = {}
        for song, folder in self.folders().items():
            about = self.about(folder)
            if about and about["state"] != "done":
                found[song] = (folder, about)
        return dict(sorted(found.items(), key=lambda item: item[1][1]["added"]))


def save_upload(stream, length, path):
    with path.open("wb") as target:
        while length:
            chunk = stream.read(min(CHUNK, length))
            if not chunk:
                raise UploadError("The file did not arrive completely.")
            target.write(chunk)
            length -= len(chunk)
