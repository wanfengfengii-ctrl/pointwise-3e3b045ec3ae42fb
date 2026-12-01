from dataclasses import asdict, dataclass

from app.catalog.segments import Segment
from app.storage import Problem, array, dump, load, text

SCHEMA = '''
CREATE TABLE IF NOT EXISTS recording_revisions (
    revision_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    segments TEXT NOT NULL,
    reviewed INTEGER NOT NULL DEFAULT 0 CHECK (reviewed IN (0, 1))
);
'''


@dataclass(frozen=True)
class RecordingRevision:
    revision_id: str
    title: str
    segments: tuple[Segment, ...]

    @classmethod
    def from_packet(cls, packet):
        return cls(text(packet.get('revision_id'), 'revision_id'),
                   text(packet.get('title'), 'title'),
                   tuple(Segment.from_packet(segment)
                         for segment in array(packet.get('segments'), 'segments')))

    def packet(self):
        return {'revision_id': self.revision_id, 'title': self.title,
                'segments': [asdict(segment) for segment in self.segments]}


def get_revision(db, revision_id):
    row = db.execute('SELECT * FROM recording_revisions WHERE revision_id = ?',
                     (revision_id,)).fetchone()
    if row is None:
        raise Problem('unknown_revision', 404)
    return RecordingRevision.from_packet({'revision_id': row['revision_id'],
                                          'title': row['title'], 'segments': load(row['segments'])})


def save_revision(db, revision, *, initialize=False, edit=False):
    segments = dump(revision.packet()['segments'])
    inserted = db.execute('INSERT OR IGNORE INTO recording_revisions '
                          '(revision_id, title, segments) VALUES (?, ?, ?)',
                          (revision.revision_id, revision.title, segments))
    if inserted.rowcount:
        return revision
    current = get_revision(db, revision.revision_id)
    if initialize or dump(current.packet()) == dump(revision.packet()):
        return current
    if edit:
        updated = db.execute('UPDATE recording_revisions SET title = ?, segments = ? '
                             'WHERE revision_id = ? AND reviewed = 0',
                             (revision.title, segments, revision.revision_id))
        if updated.rowcount:
            return revision
    raise Problem('revision_conflict', 409)


def mark_reviewed(db, revision_id):
    db.execute('UPDATE recording_revisions SET reviewed = 1 WHERE revision_id = ?', (revision_id,))
