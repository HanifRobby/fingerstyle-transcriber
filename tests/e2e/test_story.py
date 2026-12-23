import re

from browser_help import TITLE, hear_song, write_song_file
from playwright.sync_api import expect

from fingerstyle_transcriber.web import song_queue

WORK_TIMEOUT = 90_000
MINOR_CHORD = re.compile(r"^[A-G][♭♯]?m$")


def test_a_song_file_becomes_a_tab_with_the_changed_chord(monkeypatch, tmp_path, web, page):
    monkeypatch.setattr(song_queue, "make_lead_sheet", hear_song)
    working = page.get_by_role("region", name="In progress")

    page.goto("/songs")
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Add songs").click()
    chooser.value.set_files(write_song_file(tmp_path / f"{TITLE}.wav"))
    expect(working.get_by_role("button", name=f"Stop: {TITLE}")).to_be_visible(timeout=WORK_TIMEOUT)
    page.get_by_role("link", name=f"Check: {TITLE}").click(timeout=WORK_TIMEOUT)

    page.get_by_role("button", name="Bar 1, E♭").click()
    page.get_by_role("button", name="Cm", exact=True).click()
    expect(page.get_by_role("button", name="Bar 1, Cm")).to_be_visible()
    page.get_by_role("button", name="Make the tab").click()

    expect(working.get_by_role("button", name=f"Stop: {TITLE}")).to_be_visible(timeout=WORK_TIMEOUT)
    step = working.locator("[aria-current=step]")
    expect(step).to_have_text("Write the tab", timeout=WORK_TIMEOUT)
    page.get_by_role("link", name=f"Open tab: {TITLE}").click(timeout=WORK_TIMEOUT)

    first_bar = page.get_by_role("img", name="Bar 1,")
    expect(first_bar.get_by_text(MINOR_CHORD)).to_be_visible()
    page.get_by_role("button", name="Save files").click()
    with page.expect_download() as download:
        page.get_by_role("link", name="PDF", exact=True).click()
    assert download.value.suggested_filename == f"{TITLE} tab.pdf"
    saved = download.value.path().read_bytes()
    assert saved.startswith(b"%PDF-")
    assert saved.rstrip().endswith(b"%%EOF")
