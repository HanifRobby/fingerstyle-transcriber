import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace
from xml.etree import ElementTree

import guitarpro
import pretty_midi
import pytest

from fingerstyle_transcriber.arrange import (
    automatic_lines,
    check_meter,
    choose_versions,
    closest_to_recording,
    describe_moves,
    describe_tab,
    easier_than,
    easiest_first,
    explain_failure,
    highest_fret,
    lower_high_phrases,
    main,
    pickup_start,
    rank_options,
    read_song,
    search_moved_song,
)
from fingerstyle_transcriber.arrangement import (
    BASS,
    NO_CHORD,
    ArrangerSettings,
    Chord,
    MelodyNote,
    Song,
    arrange,
)
from fingerstyle_transcriber.fretboard import STANDARD_TUNING, Guitar
from fingerstyle_transcriber.notation import Key, Sheet, expected_notes
from fingerstyle_transcriber.octaves import LINES
from fingerstyle_transcriber.playability import bar_and_beat, find_violations, missing_melody
from fingerstyle_transcriber.tab_export import (
    read_gp5,
    read_musicxml,
    write_gp5,
    write_midi,
    write_musicxml,
)


@pytest.fixture
def one_thread(monkeypatch):
    monkeypatch.setattr(
        "fingerstyle_transcriber.arrange.worker_pool", lambda: ThreadPoolExecutor(1)
    )


@pytest.fixture
def transcription(tmp_path):
    def write(name, rows):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("\n".join("\t".join(map(str, row)) for row in rows), encoding="utf-8")

    beats = [1, 2, *[1, 2, 3, 4] * 2, 1]
    write("notation/song_beats.txt", [(i / 2, beat, 4, 4) for i, beat in enumerate(beats)])
    write("notation/song_keys.txt", [(0, 3, "D:major"), (3, 5, "Bb:major")])
    write("notation/song_structures.txt", [(0, 3, "intro"), (3, 5, "verse")])
    write("notation/song_chords.txt", [(0, 1, "N"), (1, 3, "D:maj/3"), (3, 5, "Bb:maj")])
    write("melody_vocal.lab", [(0.5, 1, 62), (2.75, 3, 65)])
    write("melody_instrumental.lab", [(1, 1.5, 74), (2.5, 3, 77), (3, 4, 70)])
    return tmp_path


def test_whole_song_starts_with_a_full_first_bar(transcription):
    song, keys, sections = read_song(transcription)

    assert (song.first_bar, song.end) == (1, 48)
    assert [(c.start, c.end, c.kind, c.bass) for c in song.chords] == [
        (0, 16, NO_CHORD, 0),
        (16, 32, "maj", 6),
        (32, 48, "maj", 10),
    ]
    assert keys == (Key(0, 2, "major"), Key(32, 10, "major"))
    assert sections == ((0, "Intro"), (32, "Verse"))


def test_instrumental_fills_the_beats_without_vocals(transcription):
    song, _, _ = read_song(transcription)

    assert [(n.start, n.pitch) for n in song.melody] == [(12, 62), (16, 74), (30, 65), (32, 70)]


def test_equal_neighbouring_sections_are_merged(transcription):
    sections = "0\t1\tintro\n1\t3\tverse\n3\t5\tverse"
    (transcription / "notation/song_structures.txt").write_text(sections, encoding="utf-8")

    assert read_song(transcription)[2] == ((0, "Intro"), (16, "Verse"))


def test_a_range_of_bars_keeps_its_numbers_and_pickup(transcription):
    song, keys, sections = read_song(transcription, 3, 3)

    assert (song.first_bar, song.end) == (3, 16)
    assert [(n.start, n.pitch) for n in song.melody] == [(-2, 65), (0, 70)]
    assert keys == (Key(0, 10, "major"),)
    assert sections == ((0, "Verse"),)


def test_bars_outside_the_song_are_refused(transcription):
    with pytest.raises(ValueError, match="3 bars"):
        read_song(transcription, 2, 4)


def test_pickup_joins_the_first_bar():
    detached = [MelodyNote(-4, -3, 60), MelodyNote(-2, -1, 60), MelodyNote(-1, 0, 62)]

    assert pickup_start(detached) == -2
    assert pickup_start([MelodyNote(0, 4, 60)]) == 0


def test_only_a_song_mostly_in_eighths_is_refused():
    with pytest.raises(ValueError, match="6/8"):
        check_meter(["6/8"] * 4)
    check_meter(["4/4"] * 80 + ["3/8"] + ["4/4"] * 39)


def test_irregular_bars_keep_their_length(tmp_path):
    write_irregular_song(tmp_path)

    song, keys, sections = read_song(tmp_path)

    assert song.meters == ("4/4", "3/4", "7/8", "4/4")
    assert song.bar_edges == (0, 16, 28, 42, 58)
    assert song.bpm == pytest.approx(120)
    assert [note.start for note in song.melody] == [0, 16, 28, 42]
    assert [key.start for key in keys] == [0, 42]
    assert sections == ((0, "Verse"), (42, "Chorus"))
    assert bar_and_beat(song, 46) == (4, 2)


def test_irregular_bars_reach_every_export(tmp_path):
    write_irregular_song(tmp_path)
    song, keys, sections = read_song(tmp_path)
    arrangement = arrange(song, Guitar(), ArrangerSettings())
    sheet = Sheet("Example", Guitar(), keys, sections)
    write_gp5(arrangement, sheet, tmp_path / "tab.gp5")
    write_musicxml(arrangement, sheet, tmp_path / "tab.musicxml")
    write_midi(arrangement, tmp_path / "tab.mid")
    expected = expected_notes(arrangement)
    score = ElementTree.parse(tmp_path / "tab.musicxml")
    headers = guitarpro.parse(str(tmp_path / "tab.gp5")).measureHeaders
    changes = pretty_midi.PrettyMIDI(str(tmp_path / "tab.mid")).time_signature_changes

    assert find_violations(arrangement, ArrangerSettings().limits) == []
    assert missing_melody(arrangement) == []
    assert {0, 16, 28, 42} <= {n.start for n in arrangement.notes if n.role == BASS}
    assert read_gp5(tmp_path / "tab.gp5") == expected
    assert read_musicxml(tmp_path / "tab.musicxml", 0) == expected
    assert [node.text for node in score.iter("beats")] == ["4", "3", "7", "4"]
    assert [node.text for node in score.iter("beat-type")] == ["4", "4", "8", "4"]
    assert [(h.timeSignature.numerator, h.timeSignature.denominator.value) for h in headers] == [
        (4, 4),
        (3, 4),
        (7, 8),
        (4, 4),
    ]
    assert [(c.numerator, c.denominator, round(c.time, 2)) for c in changes] == [
        (4, 4, 0),
        (3, 4, 2),
        (7, 8, 3.5),
        (4, 4, 5.25),
    ]


def make_song(*notes):
    melody = tuple(
        MelodyNote(16 * bar, 16 * bar + 8, pitch, line) for bar, (line, pitch) in enumerate(notes)
    )
    end = 16 * len(notes)
    return Song(melody, (Chord(0, end, 0, "maj", frozenset((0, 4, 7)), 0),), end, 90)


def lower_song(song, options, lines=LINES):
    recorded = rank_options(song, options)
    return recorded, lower_high_phrases(song, recorded, options, lines)


def played_pitches(ranking):
    return [note.pitch for note in ranking[0][0].song.melody]


STANDARD_ONLY = [(STANDARD_TUNING, 0, 0)]


def test_a_refused_song_becomes_playable_with_the_fewest_moved_phrases(one_thread):
    song = make_song(("vocal", 72), ("instrumental", 74), ("instrumental", 90))

    recorded, ranking = lower_song(song, STANDARD_ONLY)

    assert recorded == []
    assert played_pitches(ranking) == [72, 74, 78]


def test_a_line_that_climbs_moves_down_when_the_tab_gets_easier(one_thread):
    song = make_song(("vocal", 64), ("instrumental", 79))

    recorded, ranking = lower_song(song, STANDARD_ONLY)

    assert highest_fret(recorded[0][0]) > 10 >= highest_fret(ranking[0][0])
    assert played_pitches(ranking) == [64, 67]


def test_a_climbing_phrase_moves_also_when_the_melody_gets_wider(one_thread):
    song = make_song(("vocal", 57), ("vocal", 74), ("instrumental", 60), ("instrumental", 81))
    song = replace(song, melody=(*song.melody[:3], replace(song.melody[3], start=40)))

    recorded, ranking = lower_song(song, STANDARD_ONLY)

    assert highest_fret(ranking[0][0]) < highest_fret(recorded[0][0])
    assert played_pitches(ranking) == [57, 74, 48, 69]


def test_a_low_song_keeps_its_ranking(one_thread):
    recorded, ranking = lower_song(make_song(("vocal", 64), ("instrumental", 72)), STANDARD_ONLY)

    assert ranking is recorded


def test_a_climbing_line_set_by_hand_keeps_its_ranking(one_thread):
    song = make_song(("vocal", 64), ("instrumental", 79))

    recorded, ranking = lower_song(song, STANDARD_ONLY, ["vocal"])

    assert ranking is recorded


def fake_arrangement(cost, fret, *positions):
    hands = [(step, SimpleNamespace(position=p)) for step, p in enumerate(positions)]
    return SimpleNamespace(cost=cost, notes=[SimpleNamespace(fret=fret)], hands=hands)


def test_a_lower_tab_with_more_position_shifts_is_not_easier():
    recorded = [(fake_arrangement(100, 12, 1, 1, 5), None)]
    calm = fake_arrangement(100, 9, 1, 5, 5), None
    busy = fake_arrangement(100, 9, 1, 5, 1), None
    high = fake_arrangement(100, 12, 1, 1, 1), None

    assert easier_than(recorded, [calm, busy, high]) == [calm]
    assert easier_than([], [busy]) == [busy]


@pytest.mark.parametrize(
    ("other", "is_chosen"),
    [
        ((104, 12, 1, 5), True),
        ((104, 14, 1, 1), True),
        ((104, 12, 1, 5, 1), False),
        ((104, 14, 1, 5), False),
        ((112, 9, 1, 1), False),
    ],
)
def test_an_easier_hand_at_nearly_the_same_cost_comes_first(other, is_chosen):
    cheapest = fake_arrangement(100, 14, 1, 5), "cheapest"
    middle = fake_arrangement(102, 15, 1, 5), "middle"
    other = fake_arrangement(*other), "other"

    names = [name for _, name in easiest_first([other, middle, cheapest])]

    assert names[0] == ("other" if is_chosen else "cheapest")
    assert sorted(names) == ["cheapest", "middle", "other"]
    assert names[1:] == [name for name in ("cheapest", "middle", "other") if name != names[0]]


def fake_choice(cost, fret, transpose, *positions):
    return fake_arrangement(cost, fret, *positions), (STANDARD_TUNING, 0, transpose)


def test_the_second_version_of_a_moved_song_has_the_same_phrases_moved():
    recorded = [fake_choice(100, 15, -6, 1, 5)]
    moved = [fake_choice(90, 8, -6, 1, 5), fake_choice(100, 9, -1, 1, 5, 1)]

    assert choose_versions(recorded, moved) == (moved, moved[1])
    assert choose_versions(recorded, moved[:1]) == (moved[:1], recorded[0])


def test_a_closer_version_that_is_also_easier_is_the_only_one():
    harder, closer = fake_choice(100, 11, 3, 1, 5, 1), fake_choice(120, 9, 0, 1, 5)

    assert choose_versions([], [harder, closer]) == ([closer, harder], None)


def test_a_moved_song_keeps_shapes_with_more_shifts_for_the_second_version(monkeypatch):
    choices = [
        fake_choice(80, 9, 2, 1, 5, 1),
        fake_choice(90, 8, -6, 1, 5),
        fake_choice(95, 16, 1, 1, 1),
    ]
    monkeypatch.setattr("fingerstyle_transcriber.arrange.rank_options", lambda *_: choices)

    ranking = search_moved_song(None, [], [fake_choice(100, 15, -6, 1, 5)])

    assert ranking == [choices[1], choices[0]]


def test_a_song_with_moved_phrases_is_searched_in_every_shape(one_thread):
    song = make_song(("vocal", 64), ("instrumental", 79))
    options = [(STANDARD_TUNING, 0, transpose) for transpose in range(8)]

    recorded, ranking = lower_song(song, options)
    tried = {option for _, option in recorded[:5]}

    assert ranking[0][0].song.melody != recorded[0][0].song.melody
    assert {option for _, option in ranking} - tried


def test_only_lines_without_a_hand_set_octave_can_move(tmp_path):
    assert automatic_lines(tmp_path) == ["vocal", "instrumental"]

    report = {"vocal": {"source": "automatic"}, "instrumental": {"source": "set by hand"}}
    (tmp_path / "corrections.json").write_text(json.dumps(report), encoding="utf-8")

    assert automatic_lines(tmp_path) == ["vocal"]


def test_moves_are_described_in_one_line():
    moves = [
        {"line": "vocal", "start": 56.2, "end": 280, "octaves": -1},
        {"line": "instrumental", "start": 1.6, "end": 31, "octaves": -1},
        {"line": "instrumental", "start": 222, "end": 225, "octaves": -2},
        {"line": "instrumental", "start": 283.8, "end": 304, "octaves": -1},
    ]

    assert describe_moves(moves) == (
        "moved to stay within reach: whole vocal line one octave down at 0:56-4:40; "
        "instrumental line one octave down at 0:01-0:31, 4:43-5:04; "
        "instrumental line 2 octaves down at 3:42-3:45"
    )


@pytest.mark.parametrize(
    ("notes", "failure"),
    [
        (((0, 4, 64), (4, 8, 90)), "no fingering at 2 moment(s), the first at bar 1 beat 2."),
        (
            ((0, 1, 41), (1, 2, 83)),
            "the hand cannot move fast enough at 1 moment(s), the first at bar 1 beat 1.25.",
        ),
    ],
)
def test_a_failed_search_names_the_moment_and_the_cause(one_thread, notes, failure):
    chord = Chord(0, 16, 0, NO_CHORD, frozenset(), 0)
    song = Song(tuple(MelodyNote(*note) for note in notes), (chord,), 16, 90)

    assert failure in explain_failure(song, [(STANDARD_TUNING, 0, 0)])


def test_a_shape_that_fails_at_its_lowest_capo_is_tried_higher(monkeypatch, one_thread):
    def fake_arrange(song, option):
        _, capo, transpose = option
        works = transpose == capo or option == (STANDARD_TUNING, 5, 3)
        return fake_arrangement(10 + capo, 5, 1) if works else None

    monkeypatch.setattr("fingerstyle_transcriber.arrange.arrange_option", fake_arrange)
    options = [(STANDARD_TUNING, capo, capo + offset) for capo in range(8) for offset in (0, -2)]

    ranking = [option for _, option in rank_options(None, options)]

    assert ranking[0] == (STANDARD_TUNING, 0, 0)
    assert (STANDARD_TUNING, 5, 3) in ranking


@pytest.mark.parametrize(
    ("ranked", "closest"),
    [
        ([(100, 0, -6), (105, 2, -4), (110, 0, -4), (115, 0, -3), (130, 0, 0)], (0, -3)),
        ([(100, 0, -6), (105, 2, -4), (119, 0, -5)], (0, -5)),
    ],
)
def test_the_second_tab_is_another_shape_closer_to_the_recording(ranked, closest):
    ranking = [
        (SimpleNamespace(cost=cost), (STANDARD_TUNING, capo, transpose))
        for cost, capo, transpose in ranked
    ]

    assert closest_to_recording(ranking)[1] == (STANDARD_TUNING, *closest)
    assert closest_to_recording(ranking[:2]) is None


def test_a_second_tab_from_an_earlier_run_is_named(
    monkeypatch, capsys, one_thread, transcription, tmp_path
):
    for name in ("require_musescore", "require_ffmpeg", "render_tab_pdf", "render_audio"):
        monkeypatch.setattr(f"fingerstyle_transcriber.arrange.{name}", lambda *_: None)
    options = ["--tuning", "standard", "--capo", "0", "--transpose", "0"]
    command = ["arrange", str(transcription), str(tmp_path / "tab"), *options]
    monkeypatch.setattr("sys.argv", command)

    main()
    first_run = capsys.readouterr().out
    (tmp_path / "tab/closest").mkdir()
    main()

    assert "earlier run" not in first_run
    assert "closest is from an earlier run" in capsys.readouterr().out


def test_a_climbing_line_is_moved_in_the_easiest_tab_only(
    monkeypatch, capsys, one_thread, transcription, tmp_path
):
    for name in ("require_musescore", "require_ffmpeg", "render_tab_pdf", "render_audio"):
        monkeypatch.setattr(f"fingerstyle_transcriber.arrange.{name}", lambda *_: None)
    (transcription / "melody_instrumental.lab").write_text("3\t4\t82", encoding="utf-8")
    options = ["--tuning", "standard", "--capo", "0", "--transpose", "0"]
    command = ["arrange", str(transcription), str(tmp_path / "tab"), *options]
    monkeypatch.setattr("sys.argv", command)

    main()

    def moved(folder):
        return json.loads((folder / "numbers.json").read_text())[0]["moved_phrases"]

    assert moved(tmp_path / "tab") == [
        {"line": "instrumental", "start": 3.0, "end": 4.0, "notes": 1, "octaves": -1}
    ]
    assert moved(tmp_path / "tab/closest") == []
    assert "instrumental line one octave down at 0:03-0:04" in capsys.readouterr().out


def test_a_song_that_stays_unplayable_names_the_closest_attempt(
    monkeypatch, capsys, one_thread, transcription, tmp_path
):
    for name in ("require_musescore", "require_ffmpeg"):
        monkeypatch.setattr(f"fingerstyle_transcriber.arrange.{name}", lambda: None)
    (transcription / "melody_vocal.lab").write_text("0.5\t1\t30\n1.5\t2\t64", encoding="utf-8")
    (transcription / "melody_instrumental.lab").write_text("3\t4\t82", encoding="utf-8")
    options = ["--tuning", "standard", "--capo", "0", "--transpose", "0"]
    command = ["arrange", str(transcription), str(tmp_path / "tab"), *options]
    monkeypatch.setattr("sys.argv", command)

    with pytest.raises(SystemExit):
        main()

    error = capsys.readouterr().err
    assert "no fingering at" in error
    assert "with the high phrases already moved down" in error


def test_hits_of_the_recording_can_be_turned_off(
    monkeypatch, capsys, one_thread, transcription, tmp_path
):
    for name in ("require_musescore", "require_ffmpeg", "render_tab_pdf", "render_audio"):
        monkeypatch.setattr(f"fingerstyle_transcriber.arrange.{name}", lambda *_: None)
    options = ["--tuning", "standard", "--capo", "0", "--transpose", "0"]

    def arranged(folder, *more):
        command = ["arrange", str(transcription), str(tmp_path / folder), *options, *more]
        monkeypatch.setattr("sys.argv", command)
        main()
        files = {f.suffix: f.read_bytes() for f in (tmp_path / folder).glob(f"{folder}.*")}
        summary = json.loads((tmp_path / folder / "numbers.json").read_text())[0]
        recording = json.loads((tmp_path / folder / "recording.json").read_text())
        return files, summary["hits"], recording["hits"]

    without_data = arranged("tab")
    report = {"hits": {"backbeat": True, "seconds": [1.5, 3.5]}}
    (transcription / "corrections.json").write_text(json.dumps(report), encoding="utf-8")
    (tmp_path / "tab").rename(tmp_path / "before")
    turned_off = arranged("tab", "--no-hits")
    (tmp_path / "tab").rename(tmp_path / "off")
    with_data = arranged("tab")

    assert without_data[1:] == turned_off[1:] == (0, [])
    assert without_data[0] == turned_off[0]
    assert with_data[1:] == (1, [3.5])
    assert b"-X-" in with_data[0][".txt"]
    assert "percussive hits: 1 (" in capsys.readouterr().out


def test_a_tab_states_its_distance_to_the_recording():
    summary = {
        "tuning": "standard tuning",
        "capo": 1,
        "transpose": -3,
        "shapes": "C major shapes",
        "capo_matching_recording": 4,
        "highest_fret": 9,
        "position_shifts_per_bar": [1, 2],
        "hits": 28,
        "hits_on_hand_shifts": 3,
        "stray_hits_left_out": 0,
    }
    stray = {"hits": 0, "hits_on_hand_shifts": 0, "stray_hits_left_out": 2}

    assert describe_tab("easiest", summary) == (
        "easiest: standard tuning, capo 1, C major shapes, 3 semitones below the recording "
        "(capo 4 matches it), highest fret 9, 3 position shifts, "
        "percussive hits: 28 (3 on a hand shift)"
    )
    assert describe_tab("easiest", summary | stray).endswith(
        "percussive hits: 0 (2 left out, fewer than one per 8 bars)"
    )


def test_the_last_chord_lasts_until_the_end_of_the_last_bar(transcription):
    chords = transcription / "notation/song_chords.txt"
    chords.write_text("0\t1\tN\n1\t3\tD:maj\n3\t4.2\tBb:maj", encoding="utf-8")

    song, _, _ = read_song(transcription)

    assert song.chords[-1].end == song.end
    assert arrange(song, Guitar(), ArrangerSettings()) is not None


def write_irregular_song(folder):
    bars = [(4, 4), (3, 4), (7, 8), (4, 4)]
    beats, time = [], 0.0
    for count, unit in bars:
        for position in range(1, count + 1):
            beats.append((time, position, count, unit))
            time += 2 / unit
    beats.append((time, 1, 4, 4))
    files = {
        "notation/song_beats.txt": beats,
        "notation/song_keys.txt": [(0, 5.25, "C:major"), (5.25, 7.25, "G:major")],
        "notation/song_structures.txt": [(0, 5.25, "verse"), (5.25, 7.25, "chorus")],
        "notation/song_chords.txt": [(0, 5.25, "C:maj"), (5.25, 7.25, "G:maj")],
        "melody_vocal.lab": [(0, 1, 64), (2, 3, 67), (3.5, 4.5, 72), (5.25, 6, 71)],
        "melody_instrumental.lab": [],
    }
    (folder / "notation").mkdir()
    for name, rows in files.items():
        text = "\n".join("\t".join(map(str, row)) for row in rows)
        (folder / name).write_text(text, encoding="utf-8")
