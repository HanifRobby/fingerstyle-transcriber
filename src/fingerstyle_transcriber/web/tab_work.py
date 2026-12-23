import shutil

from fingerstyle_transcriber.choices import CHOICES
from fingerstyle_transcriber.tools import SetupError

CORRECTED_FILES = (
    "lead_sheet.pdf",
    "lead_sheet.musicxml",
    "transcription.mid",
    "melody_vocal.lab",
    "melody_instrumental.lab",
    "notation/song_chords.txt",
    "notation/song_keys.txt",
    "corrections.json",
)
STEPS = ("Compare hand shapes", "Write the tab", "Play the guitar")
HALF_TAB = "half-made-tab"


def make_tab(tell, folder, source, title, artist):
    from fingerstyle_transcriber.arrange import NoArrangementError, make_parser, run
    from fingerstyle_transcriber.compare import write_sounds

    tell("step", 0)
    workshop = folder / HALF_TAB
    remove_half_tab(folder)
    tab = workshop / "tab"
    song = folder
    if (folder / CHOICES).is_file():
        song = workshop / "song"
        correct_song(folder, song, source, title)
    arguments = [str(song), str(tab), f"--title={title}", f"--artist={artist}"]
    try:
        run(make_parser().parse_args(arguments), before_writing=lambda: tell("step", 1))
    except NoArrangementError as error:
        raise SetupError(
            "The program found no way to play this song on one guitar. The melody is too high, "
            "too low, too wide or too fast."
        ) from error

    tell("step", 2)
    for version in (tab, tab / "closest"):
        if version.is_dir():
            write_sounds(source, version)
    if song != folder:
        shutil.copy2(song / CHOICES, tab)
    replace_tab(folder, workshop)


def correct_song(folder, song, source, title):
    from fingerstyle_transcriber.corrections import settings_by_hand, write_corrections
    from fingerstyle_transcriber.lead_sheet import render_pdf, write_lead_sheet
    from fingerstyle_transcriber.tools import load_audio

    shutil.copytree(folder / "model", song / "model")
    shutil.copy2(folder / CHOICES, song)
    write_corrections(song, load_audio(source), **settings_by_hand(folder))
    render_pdf(write_lead_sheet(song, title))


def replace_tab(folder, workshop):
    old = folder / "tab"
    try:
        for name in CORRECTED_FILES if (workshop / "song").is_dir() else ():
            (workshop / "song" / name).replace(folder / name)
        if old.is_dir():
            old.rename(workshop / "old")
        (workshop / "tab").rename(old)
    except PermissionError as error:
        raise SetupError(
            "The tab or the lead sheet is open in another program. Close it and make the tab again."
        ) from error
    remove_half_tab(folder)


def remove_half_tab(folder):
    workshop = folder / HALF_TAB
    if (workshop / "old").is_dir() and not (folder / "tab").exists():
        (workshop / "old").rename(folder / "tab")
    shutil.rmtree(workshop, ignore_errors=True)
