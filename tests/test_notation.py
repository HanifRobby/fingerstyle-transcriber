from dataclasses import replace
from xml.etree import ElementTree

import guitarpro
import pytest

from fingerstyle_transcriber import tab_export
from fingerstyle_transcriber.arrangement import (
    BASS,
    HIT,
    MELODY,
    Arrangement,
    ArrangerSettings,
    Chord,
    GuitarNote,
    MelodyNote,
    Song,
    arrange,
    with_hits,
)
from fingerstyle_transcriber.fretboard import DROP_D_TUNING, STANDARD_TUNING, Guitar
from fingerstyle_transcriber.notation import (
    Key,
    Sheet,
    ascii_tab,
    expected_notes,
    split_length,
    system_starts,
    voice_items,
)
from fingerstyle_transcriber.tab_export import (
    read_gp5,
    read_musicxml,
    render_tab_pdf,
    write_gp5,
    write_musicxml,
)

C_MAJOR = Chord(-4, 16, 0, "maj", frozenset({0, 4, 7}), 0)
G_OVER_B = Chord(16, 32, 7, "maj", frozenset({7, 11, 2}), 11)
SONG = Song(
    melody=(
        MelodyNote(-2, -1, 67),
        MelodyNote(-1, 0, 69),
        MelodyNote(0, 3, 72),
        MelodyNote(3, 7, 71),
        MelodyNote(12, 18, 67),
        MelodyNote(18, 32, 74),
    ),
    chords=(C_MAJOR, G_OVER_B),
    end=32,
    bpm=90,
)


@pytest.mark.parametrize(
    ("position", "length", "parts"),
    [
        (0, 16, [16]),
        (0, 5, [4, 1]),
        (3, 4, [1, 3]),
        (2, 4, [4]),
        (6, 4, [2, 2]),
        (4, 8, [4, 4]),
        (2, 6, [4, 2]),
    ],
)
def test_lengths_are_split_at_beats(position, length, parts):
    assert split_length(position, length) == parts


def test_rests_are_split_at_every_beat():
    assert split_length(2, 4, is_rest=True) == [2, 2]


@pytest.mark.parametrize(
    ("root", "mode", "fifths"),
    [(0, "major", 0), (9, "major", 3), (10, "major", -2), (9, "minor", 0), (4, "minor", 1)],
)
def test_key_signatures(root, mode, fifths):
    assert Key(0, root, mode).fifths == fifths


def test_chord_names_are_relative_to_the_capo():
    sheet = Sheet("Example", Guitar(capo=2), (Key(0, 2, "major"),))

    assert sheet.shape_statement(0) == "C major shapes, sounds in D major"
    assert sheet.chord_name(replace(G_OVER_B, root=9, bass=1)) == "G/B"
    assert sheet.chord_name(replace(C_MAJOR, root=11, kind="min7", bass=11)) == "Am7"


def test_voices_fill_every_bar():
    arrangement = arrange(SONG, Guitar(), ArrangerSettings())

    for is_melody in (True, False):
        bars = voice_items(arrangement, is_melody)
        assert [sum(item.length for item in bar) for bar in bars] == [2, 16, 16]


@pytest.mark.parametrize(
    ("tuning", "capo"), [(STANDARD_TUNING, 0), (STANDARD_TUNING, 3), (DROP_D_TUNING, 0)]
)
def test_exports_read_back_unchanged(tmp_path, tuning, capo):
    guitar = Guitar(tuning, capo)
    arrangement = arrange(SONG.transposed(capo), guitar, ArrangerSettings())
    sheet = Sheet("Example", guitar, (Key(0, capo, "major"),))
    write_gp5(arrangement, sheet, tmp_path / "tab.gp5")
    write_musicxml(arrangement, sheet, tmp_path / "tab.musicxml")
    expected = expected_notes(arrangement)
    onsets = sorted({(n.start + 2, n.pitch) for n in arrangement.notes})

    assert sorted({(start, pitch) for start, _, _, _, _, pitch in expected}) == onsets
    assert read_gp5(tmp_path / "tab.gp5") == expected
    assert read_musicxml(tmp_path / "tab.musicxml", capo) == expected


def test_similar_ties_on_one_string_keep_their_frets(tmp_path):
    notes = (
        GuitarNote(0, 5, 4, 0, 0, 59, MELODY),
        GuitarNote(5, 9, 4, 3, 3, 62, MELODY),
        GuitarNote(0, 16, 1, 3, 2, 48, BASS),
    )
    song = Song((MelodyNote(0, 5, 59),), (replace(C_MAJOR, start=0),), end=16, bpm=90)
    arrangement = Arrangement(song, Guitar(), notes, (), 0, ())
    write_gp5(arrangement, Sheet("Example", Guitar(), (Key(0, 0, "major"),)), tmp_path / "tab.gp5")

    assert read_gp5(tmp_path / "tab.gp5") == expected_notes(arrangement)


@pytest.fixture
def tab_with_a_hit():
    song = replace(SONG, hits=(28,))
    return with_hits(arrange(song, Guitar(), ArrangerSettings()))


def test_a_hit_is_a_dead_note_in_every_format(tmp_path, tab_with_a_hit):
    sheet = Sheet("Example", Guitar(), (Key(0, 0, "major"),))
    write_gp5(tab_with_a_hit, sheet, tmp_path / "tab.gp5")
    write_musicxml(tab_with_a_hit, sheet, tmp_path / "tab.musicxml")
    track = guitarpro.parse(str(tmp_path / "tab.gp5")).tracks[0]
    beats = [beat for bar in track.measures for voice in bar.voices for beat in voice.beats]
    score = ElementTree.parse(tmp_path / "tab.musicxml")
    expected = expected_notes(tab_with_a_hit)

    assert sum(note.role == HIT for note in tab_with_a_hit.notes) == 1
    assert [note.type.name for beat in beats for note in beat.notes].count("dead") == 1
    assert [node.text for node in score.iter("notehead")] == ["x", "x"]
    assert ascii_tab(tab_with_a_hit, sheet).count("-X-") == 1
    assert read_gp5(tmp_path / "tab.gp5") == expected
    assert read_musicxml(tmp_path / "tab.musicxml", 0) == expected


@pytest.mark.parametrize("kept", [1, 0])
def test_the_pdf_marks_every_hit_or_fails(monkeypatch, tmp_path, tab_with_a_hit, kept):
    printed = []

    def fake_musescore(_, target, source):
        if target.suffix == ".mscx":
            hit = "<head>cross</head>\n<fret>0</fret>\n<string>4</string>"
            target.write_text(f"<Note><head>cross</head></Note><Note>{hit * kept}</Note>")
        else:
            printed.append(source.read_text())

    monkeypatch.setattr(tab_export, "run_musescore", fake_musescore)

    if kept:
        render_tab_pdf(tab_with_a_hit, tmp_path / "tab.musicxml")
        assert printed[0].count("<dead>1</dead>") == 1
    else:
        with pytest.raises(ValueError, match="0 of the 1"):
            render_tab_pdf(tab_with_a_hit, tmp_path / "tab.musicxml")


def test_guitar_pro_names_every_chord(tmp_path):
    arrangement = arrange(SONG, Guitar(), ArrangerSettings())
    write_gp5(arrangement, Sheet("Example", Guitar(), (Key(0, 0, "major"),)), tmp_path / "tab.gp5")
    track = guitarpro.parse(str(tmp_path / "tab.gp5")).tracks[0]
    beats = [beat for bar in track.measures for voice in bar.voices for beat in voice.beats]

    assert [beat.text for beat in beats if beat.text] == ["C", "G/B"]


def test_key_changes_and_sections_reach_every_format(tmp_path):
    song = replace(SONG, first_bar=7)
    arrangement = arrange(song, Guitar(), ArrangerSettings())
    keys = (Key(0, 0, "major"), Key(16, 7, "major"))
    sheet = Sheet("Example", Guitar(), keys, ((0, "Verse"), (16, "Chorus")))
    write_gp5(arrangement, sheet, tmp_path / "tab.gp5")
    write_musicxml(arrangement, sheet, tmp_path / "tab.musicxml")
    headers = guitarpro.parse(str(tmp_path / "tab.gp5")).measureHeaders
    score = ElementTree.parse(tmp_path / "tab.musicxml")
    tab = ascii_tab(arrangement, sheet)

    assert [header.keySignature.value[0] for header in headers] == [0, 0, 1]
    assert headers[2].marker.title == "Chorus: G major shapes, sounds in G major"
    assert [node.text for node in score.iter("fifths")] == ["0", "1"]
    assert [node.text for node in score.iter("rehearsal")] == ["Verse", "Chorus"]
    assert [node.get("number") for node in score.iter("measure")] == ["6", "7", "8"]
    assert "[Chorus] G major shapes, sounds in G major" in tab
    assert "Bar 8" in tab


def test_the_artist_reaches_every_format(tmp_path):
    arrangement = arrange(SONG, Guitar(), ArrangerSettings())
    sheet = Sheet("Example", Guitar(), (Key(0, 0, "major"),), artist="Somebody")
    write_gp5(arrangement, sheet, tmp_path / "tab.gp5")
    write_musicxml(arrangement, sheet, tmp_path / "tab.musicxml")

    assert guitarpro.parse(str(tmp_path / "tab.gp5")).artist == "Somebody"
    assert ElementTree.parse(tmp_path / "tab.musicxml").findtext("*/creator") == "Somebody"
    assert ascii_tab(arrangement, sheet).startswith("Example\nSomebody\n")


def test_shapes_are_stated_only_when_they_change():
    keys = (Key(0, 0, "major"), Key(48, 7, "major"), Key(64, 7, "major"))
    sheet = Sheet("Example", Guitar(), keys, ((0, "Verse"), (16, "Chorus"), (64, "Outro")))

    assert sheet.headings == {
        0: ("Verse", "C major shapes, sounds in C major"),
        16: ("Chorus", None),
        48: (None, "G major shapes, sounds in G major"),
        64: ("Outro", None),
    }


def test_ascii_tab_states_the_capo_and_aligns_the_strings():
    guitar = Guitar(capo=2)
    arrangement = arrange(SONG.transposed(2), guitar, ArrangerSettings())
    tab = ascii_tab(arrangement, Sheet("Example", guitar, (Key(0, 2, "major"),)))

    assert "Capo 2, standard tuning." in tab
    assert len({len(line) for line in tab.splitlines()[-6:]}) == 1


def test_systems_start_at_sections_and_have_similar_lengths():
    bars = [(bar * 16, bar * 16 + 16) for bar in range(20)]
    sections = {0: "Intro", 16: "Verse", 144: "Bridge", 208: "Outro"}
    starts = system_starts(bars, sections)

    assert sorted(start // 16 for start in starts) == [0, 3, 6, 9, 13, 16, 18]
