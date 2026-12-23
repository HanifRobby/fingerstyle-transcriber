import os
import shutil
import subprocess
import winreg
from dataclasses import dataclass

from fingerstyle_transcriber import tools

NEEDED_MIB = 4096
PATH_KEYS = (
    (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    (winreg.HKEY_CURRENT_USER, "Environment"),
)
CARD_QUERY = (
    "nvidia-smi",
    "--query-gpu=name,memory.total,memory.free",
    "--format=csv,noheader,nounits",
)


@dataclass(frozen=True)
class Card:
    name: str
    total: int
    free: int

    @property
    def is_large_enough(self):
        return self.total >= NEEDED_MIB

    @property
    def is_free(self):
        return self.free >= NEEDED_MIB


def has_ffmpeg():
    if not has_ffmpeg_on_path():
        refresh_path()
    return has_ffmpeg_on_path()


def has_ffmpeg_on_path():
    return all(map(shutil.which, ("ffmpeg", "ffprobe")))


def refresh_path():
    known = os.environ["PATH"].split(os.pathsep)
    for root, name in PATH_KEYS:
        try:
            with winreg.OpenKey(root, name) as key:
                folders = os.path.expandvars(winreg.QueryValueEx(key, "Path")[0]).split(os.pathsep)
        except OSError:
            continue
        known += [folder for folder in folders if folder and folder not in known]
    os.environ["PATH"] = os.pathsep.join(known)


def has_musescore():
    return tools.MUSESCORE.is_file()


def read_card():
    try:
        result = subprocess.run(
            CARD_QUERY,
            capture_output=True,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            check=True,
        )
        name, total, free = result.stdout.splitlines()[0].rsplit(", ", 2)
        return Card(name.removeprefix("NVIDIA ").removeprefix("GeForce "), int(total), int(free))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def gigabytes(mebibytes):
    return f"{mebibytes * 10 // 1024 / 10:.1f}".removesuffix(".0")
