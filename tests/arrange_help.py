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
