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


def credit_flow(desk, edition):
    """环回 HTTP 走通：开组、双初听、两跳待核申领、一次真实补听及冲突裁决。"""
    for station in STATIONS:
        desk.link(station, True)
    opened = desk.call('/listen-credit', action='open', request_id='sponsor-open',
                       edition_id=edition['edition_id'])
    require(opened['status'], 'opened', 'credit open')
    group_id = opened['group_id']
    for station in STATIONS:
        desk.link(station, False)

    initial = {}
    for station in STATIONS:
        played = desk.call('/listen-credit', action='play', group_id=group_id, station=station,
                           request_id=f'initial-{station}', segment_number=1)
        require(played['audio'], '请看石桥。', f'{station} initial audio')
        require((played['receipt']['kind'], played['receipt']['segment_number']),
                ('initial', 1), f'{station} initial receipt')
        initial[station] = played['receipt']
    pair = [initial['east'], initial['west']]

    # 第一跳：经办台（西台）出待核交接件，须携双初听原执去东台核验。
    code, first = desk.send('/listen-credit', action='claim', group_id=group_id, station='west',
                            target_station='west', request_id='claim-west', receipts=pair)
    require(code, 202, 'claim first hop status')
    require(first['status'], 'pending', 'claim first hop')
    require(first['next_station'], 'east', 'claim first hop next')
    # 第二跳：东台凭本站账核验东原执，回核验件。
    code, second = desk.send('/listen-credit', action='claim', group_id=group_id, station='east',
                             target_station='west', request_id='claim-west', receipts=pair,
                             handoffs=first['handoffs'])
    require(code, 202, 'claim second hop status')
    require(second['next_station'], 'west', 'claim second hop next')
    # 第三跳：西台凭核验件授权。
    authorized = desk.call('/listen-credit', action='claim', group_id=group_id, station='west',
                           target_station='west', request_id='claim-west', receipts=pair,
                           handoffs=second['handoffs'])
    require(authorized['status'], 'authorized', 'claim authorized')
    # 同号同参复领首次授权，不新增。
    replayed = desk.call('/listen-credit', action='claim', group_id=group_id, station='west',
                         target_station='west', request_id='claim-west', receipts=pair)
    require(replayed['authorization'], authorized['authorization'], 'claim replay')

    # 西台凭授权只补听本版另一段一次。
    supplement = desk.call('/listen-credit', action='play', group_id=group_id, station='west',
                           request_id='supplement-west', segment_number=2,
                           authorization=authorized['authorization'])
    require(supplement['audio'], '渡口在下游。', 'supplement audio')
    require(supplement['receipt']['kind'], 'supplement', 'supplement receipt')

    # 同一对原执送相反目标：东台已有本组核验中申领，证据齐备直接 409，不再待核。
    code, conflict = desk.send('/listen-credit', action='claim', group_id=group_id, station='east',
                               target_station='east', request_id='claim-east', receipts=pair)
    require(code, 409, 'opposite target status')
    require(conflict['error'], 'claim_conflict', 'opposite target conflict')

    for station in STATIONS:
        status = desk.call('/listen-credit', action='status', group_id=group_id, station=station)
        require(status['initial_receipt'] is not None, True, f'{station} status initial')
    west_status = desk.call('/listen-credit', action='status', group_id=group_id, station='west')
    require(west_status['claim_status'], 'spent', 'west claim spent')
    require(west_status['supplement_receipt'], supplement['receipt'], 'west supplement status')
    return group_id, supplement, authorized['authorization']


def different_segment_rejected(desk, edition):
    """同文异段分别计：新班新组，两台首听不同原段（第 1、3 段文案相同）不能补回。"""
    for station in STATIONS:
        desk.link(station, True)
    desk.book()
    desk.call('/shift', shift_id='bridge-evening')
    opened = desk.call('/listen-credit', action='open', request_id='sponsor-open-2',
                       edition_id=edition['edition_id'])
    group_id = opened['group_id']
    for station in STATIONS:
        desk.link(station, False)
    east = desk.call('/listen-credit', action='play', group_id=group_id, station='east',
                     request_id='seg-east', segment_number=1)['receipt']
    west = desk.call('/listen-credit', action='play', group_id=group_id, station='west',
                     request_id='seg-west', segment_number=3)['receipt']
    require((east['segment_number'], west['segment_number']), (1, 3), 'different original segments')
    code, differ = desk.send('/listen-credit', action='claim', group_id=group_id, station='east',
                             target_station='east', request_id='diff-segment',
                             receipts=[east, west])
    require(code, 409, 'different segment status')
    require(differ['error'], 'segments_differ', 'different segment rule')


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
            # 赞助试听全流程在断联期间办理，不影响普通整版领播。
            group_id, supplement, authorization = credit_flow(desk, edition)
            desk.reopen()
            # 弃置回包后同库重开，赞助原号原样复领，实播序不增长。
            replayed = desk.call('/listen-credit', action='play', group_id=group_id, station='west',
                                 request_id='supplement-west', segment_number=2,
                                 authorization=authorization)
            require(replayed['receipt']['sequence'], supplement['receipt']['sequence'],
                    'supplement replay sequence')
            require(replayed['receipt'], supplement['receipt'], 'supplement replay receipt')
            # 同号改段：409。
            code, changed = desk.send('/listen-credit', action='play', group_id=group_id,
                                      station='west', request_id='supplement-west',
                                      segment_number=3, authorization=authorization)
            require(code, 409, 'replay changed segment status')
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
            # 同文异段分别计：新班新组两台首听不同原段，不能补回。
            different_segment_rejected(desk, edition)
            # 收账后只查和成功原号复领，不新增实播。
            code, late = desk.send('/listen-credit', action='play', group_id=group_id,
                                   station='east', request_id='late-initial', segment_number=2)
            require(code, 409, 'after close new play rejected')
            print(json.dumps({"edition": edition["edition_id"], "audio": first["audio"],
                              "group_id": group_id,
                              "supplement_audio": supplement["audio"],
                              "station_sequences": [events[0]["sequence"] for events in plays],
                              "book_id": book["book_id"]}, ensure_ascii=False))
        finally:
            desk.close()


def demo(root=None):
    directory = TemporaryDirectory(prefix='bridge-credit-demo-') if root is None else None
    base = root or directory.name
    desk = DeskFixture(base)
    try:
        edition, _ = prepare(desk)
        group_id, supplement, _ = credit_flow(desk, edition)
        print(json.dumps({"group_id": group_id, "edition": edition["edition_id"],
                          "supplement": supplement["receipt"], "audio": supplement["audio"]},
                         ensure_ascii=False))
    finally:
        desk.close()
        if directory is not None:
            directory.cleanup()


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
    commands.add_parser("demo")
    launch = commands.add_parser("serve")
    launch.add_argument("--root", type=Path, default=Path("var"))
    launch.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    launch.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if args.command == "serve":
        start(args.root, args.host, args.port)
    elif args.command == "demo":
        demo()
    else:
        check_fixture()


if __name__ == "__main__":
    main()
