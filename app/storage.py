import hashlib
import hmac
import json
import sqlite3
from contextlib import closing, contextmanager


class Problem(Exception):
    def __init__(self, code, http_status=400, **details):
        super().__init__(code)
        self.code = code
        self.http_status = http_status
        self.details = details


def text(value, field):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise Problem('invalid_field', field=field)
    return value


def array(value, field):
    if not isinstance(value, list):
        raise Problem('invalid_field', field=field)
    return value


def object_value(value, field):
    if not isinstance(value, dict):
        raise Problem('invalid_field', field=field)
    return value


def dump(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)


def load(value):
    return json.loads(value)


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def create_schema(path, definitions):
    with closing(connect(path)) as db:
        db.executescript('BEGIN IMMEDIATE;\n' + '\n'.join(definitions) + '\nCOMMIT;')


@contextmanager
def transaction(path):
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        yield db


def seal(secret, purpose, packet):
    data = dump([purpose, packet]).encode('ascii')
    digest = hmac.new(bytes.fromhex(secret), data, hashlib.sha256).hexdigest()
    return {**packet, 'seal': digest}


def verify_seal(secret, purpose, envelope, packet):
    supplied = envelope.get('seal')
    if not isinstance(supplied, str) or not supplied.isascii() or len(supplied) != 64:
        return False
    if set(envelope) != set(packet) | {'seal'}:
        return False
    return hmac.compare_digest(supplied, seal(secret, purpose, packet)['seal'])
