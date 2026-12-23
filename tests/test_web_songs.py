import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from web_help import make_old_song, write_mute_video, write_tagged_song, write_wave

from fingerstyle_transcriber.web import songs as songs_module
from fingerstyle_transcriber.web.media import read_media
from fingerstyle_transcriber.web.results import describe_distance, finished_songs
from fingerstyle_transcriber.web.songs import SOURCE, Songs, UploadError

HOSTILE_NAMES = (
    "../../outside.mp3",
    "..\\..\\outside.mp3",
    "C:\\Windows\\outside.mp3",
    "CON",
    "NUL.mp3",
    "a:b.mp3",
    "x\0y\n.mp3",
    "",
    ". ",
    "\ud800.mp3",
    "あ" * 3000,
)
TAB = {
    "shapes": "G major shapes, sounds in B major",
    "tuning": "standard tuning",
    "capo": 4,
    "transpose": -1,
}


def add(songs, name="song.mp3", content=b"sound"):
    songs.add(name, io.BytesIO(content), len(content))


@pytest.mark.parametrize("name", HOSTILE_NAMES)
def test_a_file_name_never_decides_where_the_file_goes(tmp_path, name):
    songs = Songs(tmp_path / "output")

    add(songs, name)

    (folder,) = songs.output.iterdir()
    assert {path.name for path in folder.iterdir()} == {SOURCE, "song.json"}
    assert (folder / SOURCE).read_bytes() == b"sound"
    assert songs.about(folder)["title"]
    assert [path.name for path in tmp_path.iterdir()] == ["output"]


def test_two_songs_with_the_same_name_get_two_folders(tmp_path):
    songs = Songs(tmp_path)

    add(songs, content=b"one")
    add(songs, content=b"two")

    sources = [folder / SOURCE for folder, _ in songs.unfinished().values()]
    assert {source.read_bytes() for source in sources} == {b"one", b"two"}


class StoppedClock(datetime):
    @classmethod
    def now(cls):
        return cls(2026, 12, 23, 20)


def test_songs_keep_their_order_when_the_clock_stands_still(monkeypatch, tmp_path):
    monkeypatch.setattr(songs_module, "datetime", StoppedClock)
    names = [f"song {number}" for number in range(12)]

    for name in names[:6]:
        add(Songs(tmp_path), f"{name}.mp3")
    songs = Songs(tmp_path)
    for name in names[6:]:
        add(songs, f"{name}.mp3")

    assert [about["title"] for _, about in songs.unfinished().values()] == names


def test_songs_added_at_once_get_different_times(monkeypatch, tmp_path):
    monkeypatch.setattr(songs_module, "datetime", StoppedClock)
    songs = Songs(tmp_path)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda number: add(songs, f"{number}.mp3"), range(24)))

    assert len({about["added"] for _, about in songs.unfinished().values()}) == 24


def test_an_upload_that_stops_halfway_leaves_nothing(tmp_path):
    songs = Songs(tmp_path)

    with pytest.raises(UploadError):
        songs.add("song.mp3", io.BytesIO(b"half"), 100)

    assert list(tmp_path.iterdir()) == []


def test_an_upload_cut_off_by_a_crash_is_removed_at_the_next_start(tmp_path):
    folder = tmp_path / "2026-12-23-abc"
    folder.mkdir()
    (folder / "source.part").write_bytes(b"half")
    kept = make_old_song(tmp_path, "older")

    Songs(tmp_path)

    assert list(tmp_path.iterdir()) == [kept]


def test_songs_from_the_terminal_are_listed(tmp_path):
    make_old_song(tmp_path, "plain")
    make_old_song(tmp_path, "unsure", unsure=2)
    make_old_song(tmp_path, "one-unsure", unsure=1)
    make_old_song(tmp_path, "tabbed", unsure=2, tab=TAB)
    make_old_song(tmp_path, "low", tab=TAB | {"tuning": "drop D tuning", "capo": 0, "transpose": 0})
    make_old_song(tmp_path / "group", "nested")
    (tmp_path / "notes.txt").write_text("not a folder")

    rows = {row["title"]: row for row in finished_songs(Songs(tmp_path))}

    assert {title: (row["line"], row["more"], row["pdf"]) for title, row in rows.items()} == {
        "plain": ("No tab yet", "The melody and the chords are written down", "lead-sheet"),
        "unsure": ("Two parts need your ear", "Listen to them, then make the tab", "lead-sheet"),
        "one-unsure": ("One part needs your ear", "Listen to it, then make the tab", "lead-sheet"),
        "tabbed": ("G shapes, standard tuning, capo 4", "1 semitone below the recording", "tab"),
        "low": ("G shapes, drop D, no capo", "Same pitch as the recording", "tab"),
    }
    assert rows["plain"]["note"] == "2:51"


@pytest.mark.parametrize(
    ("transpose", "text"),
    [
        (11, "1 semitone below the recording, one octave up"),
        (12, "Same notes as the recording, one octave up"),
        (-7, "5 semitones above the recording, one octave down"),
        (6, "6 semitones above the recording"),
        (-6, "6 semitones below the recording"),
        (0, "Same pitch as the recording"),
        (-1, "1 semitone below the recording"),
    ],
)
def test_the_distance_is_told_from_the_nearest_octave(transpose, text):
    assert describe_distance(transpose) == text


@pytest.mark.parametrize("content", ["", "[]", "{", '{"state": "done"}', '[{"shapes": 3}]'])
def test_a_broken_file_does_not_hide_the_other_songs(tmp_path, content):
    broken = make_old_song(tmp_path, "broken", tab=TAB)
    for name in ("song.json", "corrections.json", "tab/numbers.json", "model/result.json"):
        (broken / name).write_text(content)
    make_old_song(tmp_path, "good")

    rows = finished_songs(Songs(tmp_path))

    assert sorted(row["title"] for row in rows) == ["broken", "good"]


def test_an_unfinished_song_is_not_a_finished_one(tmp_path):
    songs = Songs(tmp_path)
    add(songs)
    ((folder, about),) = songs.unfinished().values()
    (folder / "notation").mkdir()
    (folder / "notation/song_beats.txt").write_text("")

    assert finished_songs(songs) == []

    songs.save(folder, about | {"state": "done", "seconds": 62.9, "artist": "Someone"})
    assert [row["note"] for row in finished_songs(songs)] == ["Someone, 1:02"]


@pytest.mark.parametrize("ending", ["mp3", "flac", "opus", "m4a"])
def test_title_and_artist_come_from_the_tags(tmp_path, ending):
    song = write_tagged_song(tmp_path / f"song.{ending}", title="Été ♭", artist="Someone")

    found = read_media(song)

    assert (found["title"], found["artist"]) == ("Été ♭", "Someone")
    assert (found["kind"], found["has_sound"], round(found["seconds"])) == ("Audio", True, 1)


def test_files_without_tags_sound_or_media_are_told_apart(tmp_path):
    text = tmp_path / "source"
    text.write_text("only words")

    assert read_media(write_wave(tmp_path / "plain.wav"))["title"] == ""
    assert read_media(text) is None
    video = read_media(write_mute_video(tmp_path / "mute.mp4"))
    assert (video["kind"], video["has_sound"], video["seconds"]) == ("Video", False, 2)


def test_song_details_stay_readable_as_json(tmp_path):
    songs = Songs(tmp_path)
    add(songs, "Été.mp3")

    (folder,) = tmp_path.iterdir()

    assert json.loads((folder / "song.json").read_text(encoding="utf-8"))["title"] == "Été"
