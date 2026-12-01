import argparse
import json
import secrets
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from app.catalog import editions, preview, recordings
from app.closing import books, lookup as closing, shifts
from app.closing.sources import collect_shift_sources
from app.install import deliveries, orders as install_orders
from app.install.copies import install
from app.office import open_editions, orders, permits, reconcile
from app.player import journal, local_store, receipts, retirement
from app.player.playback import play
from app.storage import Problem, array, create_schema, dump, object_value, text, transaction

STATIONS = ('east', 'west')
SAMPLE_PATH = Path(__file__).resolve().parents[2] / 'samples' / 'bridge.json'
MAX_BODY = 1_000_000
OFFICE_LINK_SCHEMA = '''
CREATE TABLE IF NOT EXISTS station_links (
    station TEXT PRIMARY KEY,
    online INTEGER NOT NULL CHECK (online IN (0, 1)),
    signing_key TEXT NOT NULL
);
'''
STATION_SCHEMA = '''
CREATE TABLE IF NOT EXISTS station_identity (
    station TEXT PRIMARY KEY,
    signing_key TEXT NOT NULL
);
'''


def read_sample():
    return json.loads(SAMPLE_PATH.read_text(encoding='utf-8'))


def _database(root, owner):
    return root / f'{owner}.sqlite3'


def initialize(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    sample = read_sample()
    office = _database(root, 'office')
    create_schema(office, (recordings.SCHEMA, preview.SCHEMA, editions.SCHEMA, shifts.SCHEMA,
                           books.SCHEMA, open_editions.SCHEMA, orders.SCHEMA, OFFICE_LINK_SCHEMA))
    with transaction(office) as db:
        db.execute('INSERT OR IGNORE INTO shifts VALUES (?, ?, NULL)', (sample['shift_id'], 'open'))
        for packet in sample['recordings']:
            recordings.save_revision(db, recordings.RecordingRevision.from_packet(packet), initialize=True)
        for station in STATIONS:
            previous = db.execute('SELECT station FROM station_links WHERE station = ?', (station,)).fetchone()
            if previous is None:
                db.execute('INSERT INTO station_links VALUES (?, ?, ?)', (station, 1, secrets.token_hex(32)))
        keys = {row['station']: row['signing_key'] for row in db.execute('SELECT * FROM station_links')}
    for station in STATIONS:
        path = _database(root, station)
        create_schema(path, (STATION_SCHEMA, install_orders.SCHEMA, deliveries.SCHEMA,
                             local_store.SCHEMA, journal.SCHEMA, receipts.SCHEMA))
        with transaction(path) as db:
            db.execute('INSERT OR IGNORE INTO station_identity VALUES (?, ?)', (station, keys[station]))


def _station(body):
    station = text(body.get('station'), 'station')
    if station not in STATIONS:
        raise Problem('unknown_station', 404)
    return station


def _flag(body, key):
    value = body.get(key, False)
    if type(value) is not bool:
        raise Problem('invalid_field', field=key)
    return value


def _online(db, station):
    return bool(db.execute('SELECT online FROM station_links WHERE station = ?', (station,)).fetchone()[0])


def _station_key(db, station):
    row = db.execute('SELECT signing_key FROM station_identity WHERE station = ?', (station,)).fetchone()
    if row is None:
        raise Problem('station_store_mismatch', 409)
    return row['signing_key']


class Desk:
    def __init__(self, root):
        self.root = Path(root)
        self.office = _database(self.root, 'office')
        with transaction(self.office) as db:
            self.keys = {row['station']: row['signing_key'] for row in db.execute('SELECT * FROM station_links')}
            self.play_shift = self._open_shift_id(db)
        self.routes = {
            '/record': self.record, '/revision': self.revision, '/preview': self.preview,
            '/publish': self.publish, '/edition': self.edition, '/install': self.install,
            '/play': self.play, '/permit': self.permit, '/void-draft': self.void_draft,
            '/execute': self.execute, '/local-outcome': self.local_outcome, '/lookup': self.lookup,
            '/link': self.link, '/station-events': self.station_events, '/book': self.book,
            '/shift': self.shift,
        }

    @staticmethod
    def _open_shift_id(db):
        active = shifts.get_active_shift(db)
        return active.shift_id if active is not None and active.state == 'open' else None

    def dispatch(self, path, body):
        action = self.routes.get(path)
        if action is None:
            raise Problem('unknown_operation', 404)
        return action(body)

    def record(self, body):
        revision = recordings.RecordingRevision.from_packet(body)
        with transaction(self.office) as db:
            return recordings.save_revision(db, revision, edit=_flag(body, 'edit')).packet()

    def revision(self, body):
        with transaction(self.office) as db:
            return recordings.get_revision(db, text(body.get('revision_id'), 'revision_id')).packet()

    def preview(self, body):
        with transaction(self.office) as db:
            if 'title' in body or 'segments' in body:
                recordings.save_revision(db, recordings.RecordingRevision.from_packet(body))
            result = preview.preview(db, text(body.get('revision_id'), 'revision_id'))
            return asdict(result)

    def publish(self, body):
        with transaction(self.office) as db:
            return editions.publish(db, text(body.get('preview_id'), 'preview_id')).packet()

    def edition(self, body):
        with transaction(self.office) as db:
            return editions.get_edition(db, text(body.get('edition_id'), 'edition_id')).packet()

    def install(self, body):
        station = _station(body)
        edition_id = text(body.get('edition_id'), 'edition_id')
        install_id = text(body.get('install_id'), 'install_id')
        pieces = array(body.get('pieces'), 'pieces')
        with transaction(self.office) as db:
            if not _online(db, station):
                raise Problem('link_down', 409)
            manifest = editions.get_edition(db, edition_id)
        with transaction(_database(self.root, station)) as db:
            _station_key(db, station)
            result = install(db, station, install_id, manifest, pieces)
        if result['status'] == 'confirmed':
            with transaction(self.office) as db:
                open_editions.record_copy_confirmation(db, result['copy'])
        return result

    def play(self, body):
        station = _station(body)
        edition_id = text(body.get('edition_id'), 'edition_id')
        if self.play_shift is None:
            raise Problem('shift_closed', 409)
        with transaction(_database(self.root, station)) as db:
            _station_key(db, station)
            return play(db, station, edition_id, self.play_shift)

    def permit(self, body):
        station = _station(body)
        request = orders.RetirementRequest(text(body.get('request_id'), 'request_id'), station,
                                           text(body.get('edition_id'), 'edition_id'),
                                           text(body.get('copy_id'), 'copy_id'))
        with transaction(self.office) as db:
            return permits.permit(db, request, self._open_shift_id(db), self.keys[station])

    def void_draft(self, body):
        with transaction(self.office) as db:
            return permits.void_draft(db, text(body.get('request_id'), 'request_id'), self.keys)

    def execute(self, body):
        station = _station(body)
        envelope = object_value(body.get('permit'), 'permit')
        with transaction(_database(self.root, station)) as db:
            return retirement.execute(db, station, _station_key(db, station), envelope)

    def local_outcome(self, body):
        station = _station(body)
        permit_id = text(body.get('permit_id'), 'permit_id')
        with transaction(_database(self.root, station)) as db:
            receipt = retirement.read_local_outcome(db, permit_id)
            if receipt is None:
                return {'status': 'pending'}
            return {'status': 'retired', 'receipt': receipt.envelope(_station_key(db, station))}

    def lookup(self, body):
        permit_id = text(body.get('permit_id'), 'permit_id')
        pull = _flag(body, 'pull')
        receipt = object_value(body['receipt'], 'receipt') if 'receipt' in body else None
        if pull and receipt is not None:
            raise Problem('select_one_receipt_source')
        with transaction(self.office) as db:
            known = orders.get_permit(db, permit_id)
            if known is None:
                raise Problem('unknown_permit', 404)
            permit, state, _ = known
            online = _online(db, permit.station)
            if receipt is not None and not online:
                raise Problem('link_down', 409)
            if pull and online and state == 'pending':
                local = self.local_outcome({'station': permit.station, 'permit_id': permit_id})
                receipt = local.get('receipt')
            return reconcile.lookup(db, permit_id, self.keys, receipt)

    def link(self, body):
        station = _station(body)
        if 'online' not in body:
            raise Problem('invalid_field', field='online')
        online = _flag(body, 'online')
        with transaction(self.office) as db:
            db.execute('UPDATE station_links SET online = ? WHERE station = ?', (int(online), station))
        return {'station': station, 'online': online}

    def station_events(self, body):
        station = _station(body)
        shift_id = text(body.get('shift_id'), 'shift_id')
        with transaction(_database(self.root, station)) as db:
            key = _station_key(db, station)
            played = [asdict(record) for record in journal.read_shift_plays(db, shift_id)]
            retired = [record.envelope(key) for record in receipts.read_shift_receipts(db, shift_id)]
        return {'station': station, 'shift_id': shift_id, 'plays': played, 'receipts': retired}

    def _collect(self, db, shift_id):
        snapshots = {station: self.station_events({'station': station, 'shift_id': shift_id})
                     for station in STATIONS if _online(db, station)}
        return collect_shift_sources(db, shift_id, STATIONS, snapshots)

    def book(self, body):
        shift_id = text(body['shift_id'], 'shift_id') if 'shift_id' in body else None
        book_id = text(body['book_id'], 'book_id') if 'book_id' in body else None
        with transaction(self.office) as db:
            result = closing.book(db, shift_id=shift_id, book_id=book_id,
                                  collect=lambda target: self._collect(db, target))
            active = self._open_shift_id(db)
        # The single request loop changes local admission only after the office commit.
        self.play_shift = active
        return result

    def shift(self, body):
        shift_id = text(body.get('shift_id'), 'shift_id')
        with transaction(self.office) as db:
            shift = shifts.open_shift(db, shift_id)
            active = self._open_shift_id(db)
        self.play_shift = active
        return asdict(shift)


def _reject_constant(value):
    raise ValueError(value)


def serve(root, port=8000):
    initialize(root)
    desk = Desk(root)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                raw_length = self.headers.get('Content-Length', '')
                if not raw_length.isascii() or not raw_length.isdecimal() or len(raw_length) > 10:
                    raise Problem('invalid_content_length')
                length = int(raw_length)
                if not 0 < length <= MAX_BODY:
                    raise Problem('invalid_content_length')
                try:
                    body = json.loads(self.rfile.read(length).decode('utf-8'), parse_constant=_reject_constant)
                except (ValueError, RecursionError) as error:
                    raise Problem('invalid_json') from error
                result = desk.dispatch(self.path, object_value(body, 'body'))
                status = 200
            except Problem as problem:
                result = {'error': problem.code, **problem.details}
                status = problem.http_status
            payload = dump(result).encode('ascii')
            try:
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                return

        def log_message(self, format, *args):
            return

    return HTTPServer(('127.0.0.1', port), Handler)


def main():
    parser = argparse.ArgumentParser(description='桥史语音导览值班服务')
    parser.add_argument('command', choices=('init', 'serve'))
    parser.add_argument('--root', type=Path, default=Path('var'))
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    if args.command == 'init':
        initialize(args.root)
        return
    with serve(args.root, args.port) as server:
        print(f'Listening on 127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
