import argparse
import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from app.demo import pieces_for
from app.office.desk import serve
from tests.fixture import DeskFixture

STATIONS = ("east", "west")
RECORDING = {
    "revision_id": "sponsor-bridge",
    "title": "桥史赞助试听",
    "segments": [
        {"number": 1, "start_ms": 0, "end_ms": 900, "source": "sponsor-arch-entry"},
        {"number": 2, "start_ms": 900, "end_ms": 1700, "source": "sponsor-ferry"},
        {"number": 3, "start_ms": 1700, "end_ms": 2200, "source": "sponsor-arch-exit"},
    ],
}
AUDIO = {
    "sponsor-arch-entry": "请看石桥。",
    "sponsor-ferry": "渡口在下游。",
    "sponsor-arch-exit": "请看石桥。",
}


def prepare(desk):
    preview = desk.call("/preview", **RECORDING)
    edition = desk.call("/publish", preview_id=preview["preview_id"])
    pieces = pieces_for(edition, AUDIO)
    copies = {station: desk.install(station, edition, pieces=pieces)["copy"]
              for station in STATIONS}
    return edition, copies


def discard_reply(desk, path, **fields):
    target = urlsplit(desk.url)
    connection = HTTPConnection(target.hostname, target.port, timeout=5)
    try:
        connection.request("POST", path, json.dumps(fields).encode("utf-8"),
                           {"Content-Type": "application/json"})
        connection.getresponse().close()
    finally:
        connection.close()


def require(actual, expected, step):
    if actual != expected:
        raise AssertionError(f"{step}: expected {expected!r}, got {actual!r}")


def check_fixture():
    with TemporaryDirectory(prefix="bridge-credit-") as root:
        desk = DeskFixture(root)
        try:
            edition, copies = prepare(desk)
            for station in STATIONS:
                desk.link(station, False)
            first = desk.play("east", edition)
            require(first["audio"], "请看石桥。渡口在下游。请看石桥。", "ordinary audio")
            discard_reply(desk, "/play", station="west", edition_id=edition["edition_id"])
            desk.reopen()
            plays = [desk.events(station)["plays"] for station in STATIONS]
            for station, events in zip(STATIONS, plays, strict=True):
                require(len(events), 1, station)
                event = events[0]
                require(event["sequence"], 1, station)
                require(event["copy_id"], copies[station]["copy_id"], station)
                require(event["segments"], RECORDING["segments"], station)
            waiting = desk.book()
            require(waiting["status"], "waiting", "links still down after reopen")
            for station in STATIONS:
                desk.link(station, True)
            book = desk.book()
            require(book["status"], "signed", "ordinary close")
            require(book["plays"], [plays[0][0], plays[1][0]], "ordinary book")
            print(json.dumps({"edition": edition["edition_id"], "audio": first["audio"],
                              "station_sequences": [events[0]["sequence"] for events in plays],
                              "book_id": book["book_id"]}, ensure_ascii=False))
        finally:
            desk.close()


def start(root, host, port):
    with serve(root, port) as server:
        class ReadyHandler(server.RequestHandlerClass):
            def do_GET(self):
                if self.path != "/health":
                    self.send_error(404)
                    return
                payload = b'{"status":"ready"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        server.RequestHandlerClass = ReadyHandler
        print(f"Listening on {host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    launch = commands.add_parser("serve")
    launch.add_argument("--root", type=Path, default=Path("var"))
    launch.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    launch.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if args.command == "serve":
        start(args.root, args.host, args.port)
    else:
        check_fixture()


if __name__ == "__main__":
    main()
