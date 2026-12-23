import shutil
import subprocess
from pathlib import Path

import numpy as np

MUSESCORE = Path("C:/Program Files/MuseScore 4/bin/MuseScore4.exe")
SAMPLE_RATE = 22050


class SetupError(Exception):
    pass


def clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def nearest_octave(transpose):
    octaves = round(transpose / 12)
    return transpose - 12 * octaves, octaves


def require_musescore():
    if not MUSESCORE.is_file():
        raise SetupError(f"MuseScore 4 was not found at {MUSESCORE}; install it from musescore.org")


def run_musescore(*arguments):
    require_musescore()
    try:
        subprocess.run([MUSESCORE, *arguments], check=True, timeout=300, capture_output=True)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise SetupError(f"MuseScore could not write {arguments[1]}") from error


def require_ffmpeg(*filters):
    if not shutil.which("ffmpeg"):
        raise SetupError(
            "FFmpeg was not found on the PATH; install it with 'winget install Gyan.FFmpeg' "
            "and open a new terminal"
        )
    if not filters:
        return

    listing = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True)
    available = {line.split()[1] for line in listing.stdout.splitlines() if len(line.split()) > 1}
    missing = [name for name in filters if name not in available]
    if missing:
        raise SetupError(
            f"this FFmpeg lacks the filter {', '.join(missing)}; install a full build with "
            "'winget install Gyan.FFmpeg'"
        )


def run_ffmpeg(*arguments):
    require_ffmpeg()
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, arguments)]
    result = subprocess.run(command, capture_output=True)
    if result.returncode:
        reason = result.stderr.decode(errors="replace").strip().splitlines()
        raise SetupError(f"FFmpeg failed: {reason[-1] if reason else 'unknown reason'}")
    return result.stdout


def load_audio(path, rate=SAMPLE_RATE):
    if not Path(path).is_file():
        raise SetupError(f"audio file not found: {path}")
    raw = run_ffmpeg("-i", path, "-ac", 1, "-ar", rate, "-f", "f32le", "-")
    return np.frombuffer(raw, "<f4")
