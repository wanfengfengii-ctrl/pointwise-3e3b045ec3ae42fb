from dataclasses import asdict, dataclass

from app.storage import dump, load

SCHEMA = '''
CREATE TABLE IF NOT EXISTS plays (
    sequence INTEGER PRIMARY KEY,
    shift_id TEXT NOT NULL,
    record TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS plays_by_shift ON plays(shift_id, sequence);
'''


@dataclass(frozen=True)
class PlayRecord:
    sequence: int
    shift_id: str
    station: str
    copy_id: str
    edition_id: str
    revision_id: str
    duration_ms: int
    segments: list[dict]


def append_play(db, shift_id, copy, played):
    sequence = db.execute('SELECT COALESCE(MAX(sequence), 0) + 1 FROM plays').fetchone()[0]
    record = PlayRecord(sequence, shift_id, copy.station, copy.copy_id, copy.manifest.edition_id,
                        copy.manifest.revision_id, played.duration_ms, played.segments)
    db.execute('INSERT INTO plays VALUES (?, ?, ?)', (sequence, shift_id, dump(asdict(record))))
    return record


def read_shift_plays(db, shift_id):
    rows = db.execute('SELECT record FROM plays WHERE shift_id = ? ORDER BY sequence', (shift_id,))
    return [PlayRecord(**load(row['record'])) for row in rows]
