from dataclasses import replace

from fingerstyle_transcriber.corrections import split_phrases

LINES = VOCAL, INSTRUMENTAL = "vocal", "instrumental"
OCTAVE = 12


def find_phrases(song, line):
    notes = [note for note in song.melody if note.line == line]
    if line == VOCAL or not notes:
        return [notes] if notes else []
    spans = [(song.seconds(note.start), song.seconds(note.end)) for note in notes]
    return [notes[part] for part in split_phrases(spans)]


def top(notes):
    return max(note.pitch for note in notes)


def width(song):
    return top(song.melody) - min(note.pitch for note in song.melody)


def lower(song, phrases):
    moved = {note.start for phrase in phrases for note in phrase}
    melody = tuple(
        replace(note, pitch=note.pitch - OCTAVE) if note.start in moved else note
        for note in song.melody
    )
    return replace(song, melody=melody)


def lower_highest_phrases(song):
    vocal, phrases = find_phrases(song, VOCAL), find_phrases(song, INSTRUMENTAL)
    if not phrases:
        return []
    enough = top(vocal[0]) if vocal else min(map(top, phrases)) - 1
    songs = []

    while (highest := max(map(top, phrases))) > enough:
        song = lower(song, [phrase for phrase in phrases if top(phrase) == highest])
        songs.append(song)
        phrases = find_phrases(song, INSTRUMENTAL)

    return songs


def until_narrowest(songs):
    narrowest = min(range(len(songs)), key=lambda i: (width(songs[i]), top(songs[i].melody)))
    return songs[: narrowest + 1]


def lowerings(song, lines):
    def lower_instrumental(song):
        return lower_highest_phrases(song) if INSTRUMENTAL in lines else []

    songs = lower_instrumental(song)
    found = [songs] if songs else []
    vocal = find_phrases(song, VOCAL)

    if vocal and VOCAL in lines:
        low_vocal = lower(song, vocal)
        with_vocal = [low_vocal, *lower_instrumental(low_vocal)]
        if min(map(width, with_vocal)) < min(map(width, [song, *songs])):
            found.append(with_vocal)
    return found


def moved_phrases(song, lowered):
    pitches = {note.start: note.pitch for note in lowered.melody}
    moves = [
        (line, phrase, (pitches[phrase[0].start] - phrase[0].pitch) // OCTAVE)
        for line in LINES
        for phrase in find_phrases(song, line)
    ]
    return [move for move in moves if move[-1]]
