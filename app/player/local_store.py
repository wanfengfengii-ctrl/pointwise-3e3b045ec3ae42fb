from dataclasses import dataclass

from app.catalog.manifests import EditionManifest
from app.storage import Problem, dump, load

SCHEMA = '''
CREATE TABLE IF NOT EXISTS local_copies (
    copy_id TEXT PRIMARY KEY,
    station TEXT NOT NULL,
    install_id TEXT NOT NULL UNIQUE REFERENCES install_orders(install_id),
    edition_id TEXT NOT NULL,
    manifest TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('playable', 'retired'))
);
CREATE INDEX IF NOT EXISTS local_copy_edition ON local_copies(station, edition_id, state, copy_id);
'''


@dataclass(frozen=True)
class LocalCopy:
    station: str
    copy_id: str
    install_id: str
    manifest: EditionManifest
    state: str


def _read_copy(row):
    if row is None:
        return None
    return LocalCopy(row['station'], row['copy_id'], row['install_id'],
                     EditionManifest.from_packet(load(row['manifest'])), row['state'])


def register_playable(db, station, copy_id, install_id, manifest):
    db.execute('INSERT INTO local_copies VALUES (?, ?, ?, ?, ?, ?)',
               (copy_id, station, install_id, manifest.edition_id, dump(manifest.packet()), 'playable'))
    return LocalCopy(station, copy_id, install_id, manifest, 'playable')


def get_local_copy(db, station, copy_id):
    return _read_copy(db.execute('SELECT * FROM local_copies WHERE station = ? AND copy_id = ?',
                                 (station, copy_id)).fetchone())


def get_playable_copy(db, station, edition_id):
    return _read_copy(db.execute('SELECT * FROM local_copies WHERE station = ? AND edition_id = ? '
                                 'AND state = ? ORDER BY copy_id LIMIT 1',
                                 (station, edition_id, 'playable')).fetchone())


def mark_copy_retired(db, copy):
    changed = db.execute('UPDATE local_copies SET state = ? WHERE station = ? AND copy_id = ? AND state = ?',
                         ('retired', copy.station, copy.copy_id, 'playable'))
    if not changed.rowcount:
        raise Problem('copy_unavailable', 409)
