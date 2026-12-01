from app.catalog.editions import get_edition
from app.storage import Problem, dump, load

SCHEMA = '''
CREATE TABLE IF NOT EXISTS open_editions (
    edition_id TEXT PRIMARY KEY REFERENCES editions(edition_id)
);
CREATE TABLE IF NOT EXISTS confirmed_copies (
    copy_id TEXT PRIMARY KEY,
    edition_id TEXT NOT NULL REFERENCES open_editions(edition_id),
    lineage TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS confirmation_by_edition ON confirmed_copies(edition_id, copy_id);
'''


def record_copy_confirmation(db, confirmation):
    edition_id = confirmation['edition_id']
    manifest = get_edition(db, edition_id).packet()
    if any(manifest[key] != confirmation[key] for key in ('revision_id', 'duration_ms', 'segments')):
        raise Problem('copy_confirmation_mismatch', 409)
    previous = get_confirmed_lineage(db, confirmation['copy_id'])
    if previous is not None:
        if previous != confirmation:
            raise Problem('copy_confirmation_conflict', 409)
        return
    db.execute('INSERT OR IGNORE INTO open_editions VALUES (?)', (edition_id,))
    db.execute('INSERT INTO confirmed_copies VALUES (?, ?, ?)',
               (confirmation['copy_id'], edition_id, dump(confirmation)))


def get_open_edition(db, edition_id):
    row = db.execute('SELECT edition_id FROM open_editions WHERE edition_id = ?', (edition_id,)).fetchone()
    return get_edition(db, row['edition_id']) if row else None


def list_confirmed_copies(db, edition_id):
    rows = db.execute('SELECT lineage FROM confirmed_copies WHERE edition_id = ? ORDER BY copy_id', (edition_id,))
    return [load(row['lineage']) for row in rows]


def get_confirmed_lineage(db, copy_id):
    row = db.execute('SELECT lineage FROM confirmed_copies WHERE copy_id = ?', (copy_id,)).fetchone()
    return load(row['lineage']) if row else None
