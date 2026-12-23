from arrange_help import SOUND, write_heard_song
from scipy.io import wavfile

from fingerstyle_transcriber.corrections import write_corrections
from fingerstyle_transcriber.lead_sheet import render_pdf, write_lead_sheet
from fingerstyle_transcriber.tools import SAMPLE_RATE, load_audio

TITLE = "Evening Song"


def write_song_file(path):
    with path.open("wb") as file:
        wavfile.write(file, SAMPLE_RATE, SOUND / 2)
    return path


def hear_song(tell, folder, source, title):
    tell("step", 0)
    samples = load_audio(source)
    tell("step", 1)
    write_heard_song(folder)
    tell("step", 2)
    write_corrections(folder, samples)
    tell("step", 3)
    render_pdf(write_lead_sheet(folder, title))
