STEPS = ("Read the sound", "Hear the notes", "Set the octaves", "Write the score")


def make_lead_sheet(tell, folder, source, title):
    from fingerstyle_transcriber.corrections import write_corrections
    from fingerstyle_transcriber.lead_sheet import render_pdf, write_lead_sheet
    from fingerstyle_transcriber.tools import load_audio

    tell("step", 0)
    samples = load_audio(source)

    tell("step", 1)
    from fingerstyle_transcriber.transcription import GpuBusyError, load_model, transcribe

    try:
        model = load_model()
    except GpuBusyError:
        tell("busy")
        return
    (folder / "model").mkdir(exist_ok=True)
    transcribe(model, source, folder / "model")

    tell("step", 2)
    write_corrections(folder, samples)

    tell("step", 3)
    render_pdf(write_lead_sheet(folder, title))
