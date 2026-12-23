import shutil

from fingerstyle_transcriber.tools import SetupError

STEPS = ("Compare hand shapes", "Write the tab", "Play the guitar")
HALF_TAB = "half-made-tab"


def make_tab(tell, folder, source, title, artist):
    from fingerstyle_transcriber.arrange import NoArrangementError, make_parser, run
    from fingerstyle_transcriber.compare import write_sounds

    tell("step", 0)
    workshop = folder / HALF_TAB
    remove_half_tab(folder)
    tab = workshop / "tab"
    arguments = [str(folder), str(tab), f"--title={title}", f"--artist={artist}"]
    try:
        run(make_parser().parse_args(arguments), before_writing=lambda: tell("step", 1))
    except NoArrangementError as error:
        raise SetupError(
            "The program found no way to play this song on one guitar. The melody is too high, "
            "too wide or too fast."
        ) from error

    tell("step", 2)
    for version in (tab, tab / "closest"):
        if version.is_dir():
            write_sounds(source, version)
    replace_tab(folder, workshop)


def replace_tab(folder, workshop):
    old = folder / "tab"
    try:
        if old.is_dir():
            old.rename(workshop / "old")
        (workshop / "tab").rename(old)
    except PermissionError as error:
        raise SetupError(
            "A file of the old tab is open in another program. Close it and make the tab again."
        ) from error
    remove_half_tab(folder)


def remove_half_tab(folder):
    workshop = folder / HALF_TAB
    if (workshop / "old").is_dir() and not (folder / "tab").exists():
        (workshop / "old").rename(folder / "tab")
    shutil.rmtree(workshop, ignore_errors=True)
