from app.catalog.manifests import EditionManifest, make_manifest
from app.catalog.preview import get_preview
from app.catalog.recordings import get_revision
from app.storage import Problem, dump, load

SCHEMA = '''
CREATE TABLE IF NOT EXISTS editions (
    edition_id TEXT PRIMARY KEY,
    preview_id TEXT NOT NULL UNIQUE REFERENCES previews(preview_id),
    manifest TEXT NOT NULL
);
'''


def get_edition(db, edition_id):
    row = db.execute('SELECT manifest FROM editions WHERE edition_id = ?', (edition_id,)).fetchone()
    if row is None:
        raise Problem('unknown_edition', 404)
    return EditionManifest.from_packet(load(row['manifest']))


def publish(db, preview_id):
    checked = get_preview(db, preview_id)
    if checked is None:
        raise Problem('unknown_preview', 404)
    if checked.status != 'passed':
        raise Problem('invalid_preview', 409, reason=checked.error)
    previous = db.execute('SELECT manifest FROM editions WHERE preview_id = ?', (preview_id,)).fetchone()
    if previous is not None:
        return EditionManifest.from_packet(load(previous['manifest']))
    revision = get_revision(db, checked.revision_id)
    manifest = make_manifest(revision, checked.duration_ms)
    db.execute('INSERT INTO editions VALUES (?, ?, ?)',
               (manifest.edition_id, preview_id, dump(manifest.packet())))
    return manifest
