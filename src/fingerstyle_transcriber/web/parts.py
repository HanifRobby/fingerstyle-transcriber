from fingerstyle_transcriber.web import computer
from fingerstyle_transcriber.web.results import number_word

PASTE = "Paste this line into a Windows terminal, or install it from"


def describe_computer(download):
    parts = [
        describe_model(download.state()),
        describe_program(
            "MuseScore 4",
            computer.has_musescore(),
            "Draws the PDF and plays the guitar.",
            "winget install MuseScore.MuseScore",
            "musescore.org",
        ),
        describe_graphics_card(computer.read_card()),
        describe_program(
            "FFmpeg",
            computer.has_ffmpeg(),
            "Reads the sound of songs and videos.",
            "winget install Gyan.FFmpeg",
            "ffmpeg.org",
        ),
    ]
    left = sum(not part["ready"] for part in parts)
    things = "thing" if left == 1 else "things"
    return {
        "ready": not left,
        "heading": f"{number_word(left)} {things} left before the first song"
        if left
        else "This computer is ready",
        "parts": sorted(parts, key=lambda part: part["ready"]),
    }


def describe_model(state):
    note = "Hears the melody, chords and beats. Its license allows non-commercial use only."
    return {"name": "Transcription model", "ready": state["ready"], "note": note, "download": state}


def describe_program(name, is_found, use, command, site):
    part = {"name": name, "ready": is_found, "note": use}
    if not is_found:
        part |= {"note": f"{use} {PASTE} {site}.", "command": command, "state": "Not found"}
    return part


def describe_graphics_card(card):
    needed = computer.gigabytes(computer.NEEDED_MIB)
    if card is None:
        note = f"No NVIDIA card was found. The transcription needs one with {needed} GB."
        return {"name": "Graphics card", "ready": False, "note": note, "state": "Not found"}
    free, total = computer.gigabytes(card.free), computer.gigabytes(card.total)
    return {
        "name": "Graphics card",
        "ready": card.is_large_enough,
        "note": f"{card.name} with {free} of {total} GB free. A song needs {needed} GB.",
        "state": "Too small",
    }
