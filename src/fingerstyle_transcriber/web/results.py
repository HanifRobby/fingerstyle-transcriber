from functools import lru_cache

from fingerstyle_transcriber.choices import CHOICES, NO_CHOICES
from fingerstyle_transcriber.tab_data import TAB_DATA
from fingerstyle_transcriber.tools import clock, nearest_octave
from fingerstyle_transcriber.web.songs import SOURCE, read_json

NUMBERS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")
PDF_FILES = {"tab": "tab/tab.pdf", "lead-sheet": "lead_sheet.pdf"}


def finished_songs(songs):
    found = []
    for song, folder in songs.folders().items():
        about = songs.about(folder)
        if about and about["state"] != "done":
            continue
        score = folder / "notation/song_beats.txt"
        if score.is_file():
            found.append(
                (score.stat().st_mtime, describe_song(song, folder, read_about(songs, folder)))
            )
    return [row for _, row in sorted(found, key=lambda pair: pair[0], reverse=True)]


def read_about(songs, folder):
    length = read_facts(folder / "model/result.json", read_length)
    from_terminal = {"title": folder.name, "artist": "", "seconds": length, "problem": None}
    return songs.about(folder) or from_terminal


def has_check_page(folder):
    needed = ("corrections.json", "model/notation/song_beats.txt")
    return all((folder / name).is_file() for name in needed)


def has_changed_since_tab(folder):
    tab = folder / "tab"
    now, then = (read_facts(place / CHOICES, dict) or NO_CHOICES for place in (folder, tab))
    return now != then or not (tab / TAB_DATA).is_file()


def describe_song(song, folder, about):
    pdf = next((name for name, path in PDF_FILES.items() if (folder / path).is_file()), None)
    line, more = about["problem"] or describe_results(folder)
    has_tab_page = (folder / "tab" / TAB_DATA).is_file()
    is_complete = has_tab_page and (folder / "tab/both.mp3").is_file()
    return {
        "id": song,
        "title": about["title"],
        "note": describe_source(about["artist"], about["seconds"]),
        "line": line,
        "more": more,
        "problem": about["problem"],
        "pdf": pdf,
        "has_tab_page": has_tab_page,
        "has_check_page": has_check_page(folder),
        "can_make_tab": (folder / SOURCE).is_file()
        and (not is_complete or has_changed_since_tab(folder)),
    }


def describe_source(maker, seconds):
    length = None if seconds is None else clock(seconds)
    return ", ".join(filter(None, (maker, length)))


def describe_results(folder):
    tab = read_facts(folder / "tab/numbers.json", describe_tab)
    if tab:
        return tab

    unsure = read_facts(folder / "corrections.json", count_unsure_parts)
    if unsure == 1:
        return "One part needs your ear", "Listen to it, then make the tab"
    if unsure:
        return f"{number_word(unsure)} parts need your ear", "Listen to them, then make the tab"
    return "No tab yet", "The melody and the chords are written down"


def read_facts(path, read):
    try:
        return read_facts_once(path, path.stat().st_mtime_ns, read)
    except OSError:
        return None


@lru_cache(maxsize=1024)
def read_facts_once(path, _, read):
    try:
        return read(read_json(path))
    except (TypeError, KeyError, IndexError, AttributeError, ValueError):
        return None


def read_length(result):
    return float(result["duration_seconds"])


def count_unsure_parts(corrections):
    lines = (corrections["vocal"], corrections["instrumental"])
    return sum(
        not phrase["sure"]
        for line in lines
        if line["source"] == "automatic"
        for phrase in line["phrases"]
    )


def describe_tab(numbers):
    tab = numbers[0]
    shapes = tab["shapes"].split(",")[0].replace(" major", "")
    tuning = tab["tuning"].replace("drop D tuning", "drop D")
    capo = f"capo {tab['capo']}" if tab["capo"] else "no capo"
    return f"{shapes}, {tuning}, {capo}", describe_distance(tab["transpose"])


def describe_distance(transpose):
    semitones, octaves = nearest_octave(transpose)
    octave = f", one octave {'up' if octaves > 0 else 'down'}" if octaves else ""
    if semitones == 0:
        return f"Same {'notes' if octaves else 'pitch'} as the recording{octave}"
    unit = "semitone" if abs(semitones) == 1 else "semitones"
    side = "above" if semitones > 0 else "below"
    return f"{abs(semitones)} {unit} {side} the recording{octave}"


def number_word(count):
    return NUMBERS[count] if count < len(NUMBERS) else str(count)
