import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fingerstyle_transcriber.web.download import Download
from fingerstyle_transcriber.web.parts import describe_computer
from fingerstyle_transcriber.web.results import PDF_FILES, finished_songs
from fingerstyle_transcriber.web.song_page import describe_song_page, find_file
from fingerstyle_transcriber.web.song_queue import QueueError, SongQueue
from fingerstyle_transcriber.web.songs import Songs, UploadError

ADDRESS = "127.0.0.1"
PAGES = Path(__file__).with_name("pages")
PAGE_FILES = {
    "/songs": ("songs.html", "text/html; charset=utf-8"),
    "/computer": ("computer.html", "text/html; charset=utf-8"),
    **{
        f"/{name}.js": (f"{name}.js", "text/javascript")
        for name in ("page", "songs", "computer", "song", "tab", "versions")
    },
    "/style.css": ("style.css", "text/css"),
}
CONTENT_RULES = (
    "default-src 'self'; img-src data:; media-src 'self' blob:; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)
SAFETY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": CONTENT_RULES,
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


class WebServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, port, output):
        super().__init__((ADDRESS, port), Handler)
        self.songs = Songs(output)
        self.download = Download()
        self.queue = SongQueue(self.songs, self.download)
        self.hosts = {f"{name}:{self.server_port}" for name in (ADDRESS, "localhost")}
        self.queue.open()

    @property
    def url(self):
        return f"http://{ADDRESS}:{self.server_port}/"

    def close(self):
        self.server_close()
        self.queue.close()
        self.download.pause()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.answer(self.read_page, changes_state=False)

    def do_POST(self):
        self.answer(self.change, changes_state=True)

    def answer(self, action, changes_state):
        host = self.headers.get("Host", "")
        is_safe = host in self.server.hosts
        if changes_state:
            is_safe = is_safe and self.headers.get("Origin") == f"http://{host}"
        if not is_safe:
            self.send_json({"error": "This request came from another site."}, HTTPStatus.FORBIDDEN)
            return

        try:
            address = urlsplit(self.path)
            action(address.path, parse_qs(address.query))
        except (UploadError, QueueError) as error:
            self.send_json({"error": str(error)}, HTTPStatus.CONFLICT)
        except ConnectionError:
            self.close_connection = True

    def read_page(self, path, _):
        if path == "/":
            is_ready = describe_computer(self.server.download)["ready"]
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", "/songs" if is_ready else "/computer")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path in PAGE_FILES:
            name, kind = PAGE_FILES[path]
            self.send_content((PAGES / name).read_bytes(), kind)
        elif path == "/api/songs":
            self.send_json(
                {"queue": self.server.queue.rows(), "songs": finished_songs(self.server.songs)}
            )
        elif path == "/api/computer":
            self.send_json(describe_computer(self.server.download))
        else:
            self.read_song(path.split("/")[1:])

    def read_song(self, parts):
        songs = self.server.songs
        match parts:
            case ["api", "songs", song] if page := describe_song_page(songs, song):
                self.send_json(page)
            case ["song", song, kind] if kind in ("tab", "versions") and song in songs.folders():
                self.send_content((PAGES / f"{kind}.html").read_bytes(), "text/html; charset=utf-8")
            case ["pdf", song, name] if file := self.find_pdf(song, name):
                self.send_content(file.read_bytes(), "application/pdf")
            case ["files", song, version, name] if found := find_file(songs, song, version, name):
                file, kind, headers = found
                self.send_content(file.read_bytes(), kind, headers=headers)
            case _:
                self.send_missing()

    def find_pdf(self, song, name):
        folder = self.server.songs.folders().get(song)
        file = folder and name in PDF_FILES and folder / PDF_FILES[name]
        return file if file and file.is_file() else None

    def change(self, path, query):
        queue, download = self.server.queue, self.server.download
        actions = {
            "stop": queue.stop,
            "start": queue.start,
            "remove": queue.remove,
            "tab": queue.add_tab,
            "cancel": queue.cancel_tab,
        }
        _, _, *parts = path.split("/")
        if path == "/api/songs":
            self.add_song(query.get("name", [""])[0])
        elif path == "/api/download/start":
            download.start()
        elif path == "/api/download/pause":
            download.pause()
        elif path.startswith("/api/songs/") and len(parts) == 3 and parts[2] in actions:
            actions[parts[2]](parts[1])
        else:
            self.send_missing()
            return
        self.send_json({})

    def add_song(self, name):
        length = self.headers.get("Content-Length", "")
        if not (length.isascii() and length.isdigit()):
            raise UploadError("The size of the file is unknown.")
        self.server.songs.add(name, self.rfile, int(length))

    def send_missing(self):
        self.send_json({"error": "There is nothing here."}, HTTPStatus.NOT_FOUND)

    def send_json(self, content, status=HTTPStatus.OK):
        self.send_content(json.dumps(content).encode(), "application/json", status)

    def send_content(self, content, kind, status=HTTPStatus.OK, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        for name, value in (SAFETY_HEADERS | (headers or {})).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass
