import argparse
import webbrowser
from pathlib import Path

from fingerstyle_transcriber.web.server import ADDRESS, WebServer

PORT = 8421


def main():
    parser = argparse.ArgumentParser(prog="fingerstyle_transcriber.web")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument(
        "--output", type=Path, default=Path("output"), help="folder with the song folders"
    )
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args()

    try:
        server = WebServer(args.port, args.output)
    except (OSError, OverflowError) as error:
        parser.exit(
            1,
            f"error: the program could not start on port {args.port} ({error}); when it is already "
            f"running, open http://{ADDRESS}:{args.port}/, or choose another --port\n",
        )

    print(f"Fingerstyle Transcriber is open at {server.url}", flush=True)
    print("Press Ctrl+C to close it.", flush=True)
    if not args.no_browser:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.close()


if __name__ == "__main__":
    main()
