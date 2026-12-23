from urllib.parse import quote

from fingerstyle_transcriber.tab_data import TAB_DATA
from fingerstyle_transcriber.web.results import describe_tab, read_about, read_facts

VERSIONS = {"easiest": "tab", "closest": "tab/closest"}
SOUNDS = {name: f"{name}.mp3" for name in ("recording", "both", "guitar")}
SAVED = {
    "pdf": "tab.pdf",
    "gp5": "tab.gp5",
    "musicxml": "tab.musicxml",
    "midi": "tab.mid",
    "mp3": "tab.mp3",
    "slow_mp3": "tab_slow.mp3",
}
KINDS = {
    "pdf": "application/pdf",
    "gp5": "application/octet-stream",
    "musicxml": "application/vnd.recordare.musicxml+xml",
    "mid": "audio/midi",
    "mp3": "audio/mpeg",
}


def describe_song_page(songs, song):
    folder = songs.folders().get(song)
    if folder is None:
        return None
    about = read_about(songs, folder)
    versions = (describe_version(song, folder, version) for version in VERSIONS)
    return {
        "id": song,
        "title": about["title"],
        "artist": about["artist"],
        "seconds": about["seconds"],
        "versions": [version for version in versions if version],
    }


def describe_version(song, folder, version):
    tab = folder / VERSIONS[version]
    found = read_facts(tab / TAB_DATA, read_version)
    if found is None:
        return None

    def links(names):
        return {
            use: f"/files/{song}/{version}/{name}"
            for use, name in names.items()
            if (tab / name_on_disk(tab, name)).is_file()
        }

    sounds = links(SOUNDS)
    return {
        "version": version,
        **found,
        "sounds": sounds if len(sounds) == len(SOUNDS) else None,
        "files": links(SAVED),
    }


def read_version(data):
    line, distance = describe_tab([data])
    return {"line": line, "distance": distance} | {name: data[name] for name in data}


def name_on_disk(tab, name):
    return name if name in SOUNDS.values() else name.replace("tab", tab.name, 1)


def find_file(songs, song, version, name):
    folder = songs.folders().get(song)
    if folder is None or version not in VERSIONS or name not in {*SOUNDS.values(), *SAVED.values()}:
        return None
    tab = folder / VERSIONS[version]
    file = tab / name_on_disk(tab, name)
    if not file.is_file():
        return None

    headers = {}
    if name in SAVED.values():
        title = read_about(songs, folder)["title"]
        kind = name.replace("tab", "tab" if version == "easiest" else "tab closest", 1)
        headers["Content-Disposition"] = (
            f"attachment; filename*=UTF-8''{quote(f'{title} {kind}', safe='')}"
        )
    return file, KINDS[name.rsplit(".", 1)[1]], headers
