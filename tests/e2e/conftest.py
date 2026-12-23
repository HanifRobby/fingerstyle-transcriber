import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest
from arrange_help import SOUND, write_heard_song
from browser_help import TITLE, write_song_file
from playwright.sync_api import sync_playwright
from web_help import ABOUT

from fingerstyle_transcriber import arrange
from fingerstyle_transcriber.compare import write_sounds
from fingerstyle_transcriber.corrections import write_corrections
from fingerstyle_transcriber.tools import SAMPLE_RATE
from fingerstyle_transcriber.web.songs import SOURCE


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", args=["--mute-audio"])
        yield browser
        browser.close()


@pytest.fixture
def faults():
    return []


@pytest.fixture
def page(web, browser, faults):
    def note_failed_request(request):
        if request.url.startswith(web.url) and request.failure != "net::ERR_ABORTED":
            faults.append(f"{request.failure} {request.url}")

    context = browser.new_context(base_url=web.url)
    context.route(
        "https://fonts.googleapis.com/**",
        lambda route: route.fulfill(content_type="text/css", body=""),
    )
    page = context.new_page()
    page.on("pageerror", lambda error: faults.append(str(error)))
    page.on("console", lambda said: faults.append(said.text) if said.type == "error" else None)
    page.on("requestfailed", note_failed_request)
    yield page
    context.close()
    assert faults == []


@pytest.fixture(scope="session")
def made_song(tmp_path_factory):
    folder = write_heard_song(tmp_path_factory.mktemp("made") / "evening")
    source = write_song_file(folder / SOURCE)
    write_corrections(folder, SOUND)
    shape = ["--tuning", "standard", "--capo", "0", "--transpose", "4"]
    options = arrange.make_parser().parse_args([str(folder), str(folder / "tab"), *shape])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(arrange, "worker_pool", lambda: ThreadPoolExecutor(1))
        patch.setattr(arrange, "render_tab_pdf", lambda *_: None)
        arrange.run(options, before_writing=lambda: None)
    write_sounds(source, folder / "tab")
    return folder


@pytest.fixture
def add_made_song(web, made_song):
    def add():
        folder = shutil.copytree(made_song, web.songs.output / made_song.name)
        seconds = len(SOUND) / SAMPLE_RATE
        web.songs.save(folder, ABOUT | {"title": TITLE, "seconds": seconds})
        return next(song for song, place in web.songs.folders().items() if place == folder)

    return add


@pytest.fixture
def song(add_made_song):
    return add_made_song()
