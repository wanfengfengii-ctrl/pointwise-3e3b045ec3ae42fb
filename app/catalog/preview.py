from dataclasses import asdict, dataclass

from app.catalog.recordings import get_revision, mark_reviewed
from app.catalog.segments import check_coverage
from app.storage import Problem, dump, load

SCHEMA = '''
CREATE TABLE IF NOT EXISTS previews (
    preview_id TEXT PRIMARY KEY,
    revision_id TEXT NOT NULL UNIQUE REFERENCES recording_revisions(revision_id),
    result TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class Preview:
    preview_id: str
    revision_id: str
    status: str
    duration_ms: int | None
    error: str | None
    details: dict


def get_preview(db, preview_id):
    row = db.execute('SELECT result FROM previews WHERE preview_id = ?', (preview_id,)).fetchone()
    return Preview(**load(row['result'])) if row else None


def preview(db, revision_id):
    preview_id = f'preview:{revision_id}'
    previous = get_preview(db, preview_id)
    if previous is not None:
        return previous
    revision = get_revision(db, revision_id)
    try:
        duration = check_coverage(revision.segments)
    except Problem as problem:
        result = Preview(preview_id, revision_id, 'invalid', None, problem.code, problem.details)
    else:
        result = Preview(preview_id, revision_id, 'passed', duration, None, {})
    db.execute('INSERT INTO previews VALUES (?, ?, ?)',
               (preview_id, revision_id, dump(asdict(result))))
    mark_reviewed(db, revision_id)
    return result
