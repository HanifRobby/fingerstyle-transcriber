from threading import Thread

import pytest
from browser_help import TITLE
from playwright.sync_api import expect

from fingerstyle_transcriber.web.server import WebServer

SONG_START = "0:00 of 0:17"
END_TIMEOUT = 20_000
CHANGES_WITHIN_30_FRAMES = """async () => {
  const before = document.body.innerHTML;
  for (let frame = 0; frame < 30; frame++) {
    await new Promise(requestAnimationFrame);
  }
  return document.body.innerHTML !== before;
}"""


def expect_icon(page, name):
    other = {"Play": "Pause", "Pause": "Play"}[name]
    expect(page.get_by_role("button", name=name, exact=True)).to_be_visible()
    expect(page.locator(f"#{name.lower()}-icon")).to_be_visible()
    expect(page.locator(f"#{other.lower()}-icon")).to_be_hidden()


def play_pause_and_reach_the_end(page, slider, near_the_end):
    time = page.locator("#time-label")
    expect(time).to_have_text(SONG_START)
    expect_icon(page, "Play")

    page.get_by_role("button", name="Play", exact=True).click()
    expect_icon(page, "Pause")
    expect(time).not_to_have_text(SONG_START)
    assert page.evaluate(CHANGES_WITHIN_30_FRAMES)

    page.get_by_role("button", name="Pause", exact=True).click()
    expect_icon(page, "Play")
    assert not page.evaluate(CHANGES_WITHIN_30_FRAMES)

    page.get_by_role("button", name="Play", exact=True).click()
    expect_icon(page, "Pause")
    page.get_by_label(slider).fill(near_the_end)
    expect(time).not_to_have_text(SONG_START)
    expect(time).to_have_text(SONG_START, timeout=END_TIMEOUT)
    expect_icon(page, "Play")


def test_the_check_page_shows_whether_the_song_plays(page, song):
    page.goto(f"/song/{song}/check")

    play_pause_and_reach_the_end(page, "Move in song", "900")


def test_the_tab_page_shows_whether_the_song_plays(page, song):
    page.goto(f"/song/{song}/tab")

    play_pause_and_reach_the_end(page, "Bar in the song", "8")


def test_a_changed_chord_is_still_there_after_the_page_is_loaded_again(page, song):
    page.goto(f"/song/{song}/check")
    page.get_by_role("button", name="Bar 1, E♭").click()
    page.get_by_label("Another chord").fill("Bb7")
    page.get_by_label("Another chord").press("Enter")
    expect(page.get_by_role("button", name="Bar 1, B♭7")).to_be_visible()

    page.reload()

    expect(page.get_by_role("button", name="Bar 1, B♭7")).to_be_visible()


def test_the_page_says_that_the_server_is_gone_and_goes_on_when_it_is_back(
    web, page, faults, add_made_song
):
    page.goto("/songs")
    expect(page.get_by_text("older")).to_be_visible()

    web.shutdown()
    web.close()
    expect(page.get_by_role("alert").filter(has_text="The program is closed")).to_be_visible()
    add_made_song()
    again = WebServer(web.server_port, web.songs.output)
    Thread(target=again.serve_forever, args=(0.02,), daemon=True).start()
    try:
        expect(page.get_by_role("link", name=f"Open tab: {TITLE}")).to_be_visible()
        expect(page.get_by_text("The program is closed")).to_be_hidden()
    finally:
        page.close()
        again.shutdown()
        again.close()
    faults[:] = [fault for fault in faults if "net::ERR_" not in fault]


@pytest.mark.parametrize(
    ("path", "role", "name"),
    [
        ("/songs", "link", f"Open tab: {TITLE}"),
        ("/computer", "link", "Add songs"),
        ("/song/{song}/check", "button", "Bar 1, E♭"),
        ("/song/{song}/versions", "link", "Open tab"),
        ("/song/{song}/tab", "img", "Bar 1,"),
    ],
    ids=["songs", "computer", "check", "versions", "tab"],
)
def test_no_page_scrolls_sideways_on_a_phone(page, song, path, role, name):
    page.set_viewport_size({"width": 390, "height": 844})

    page.goto(path.format(song=song))

    expect(page.get_by_role(role, name=name)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") == 390
