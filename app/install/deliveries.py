from dataclasses import asdict, dataclass

from app.catalog.segments import Segment
from app.storage import Problem, dump, load, text

SCHEMA = '''
CREATE TABLE IF NOT EXISTS installed_pieces (
    install_id TEXT NOT NULL REFERENCES install_orders(install_id),
    number INTEGER NOT NULL,
    metadata TEXT NOT NULL,
    audio TEXT,
    PRIMARY KEY (install_id, number)
);
'''


@dataclass(frozen=True)
class InstalledPiece:
    revision_id: str
    segment: Segment
    audio: str | None

    @classmethod
    def from_packet(cls, packet):
        segment = Segment.from_packet(packet)
        audio = packet.get('audio')
        if audio is not None and not isinstance(audio, str):
            raise Problem('invalid_field', field='audio')
        if audio:
            try:
                audio.encode('utf-8')
            except UnicodeError as error:
                raise Problem('invalid_field', field='audio') from error
        return cls(text(packet.get('revision_id'), 'revision_id'), segment, audio or None)

    def metadata(self):
        return {'revision_id': self.revision_id, **asdict(self.segment)}


def record_arrivals(db, order, pieces):
    for piece in pieces:
        key = (order.install_id, piece.segment.number)
        metadata = dump(piece.metadata())
        row = db.execute('SELECT metadata, audio FROM installed_pieces WHERE install_id = ? AND number = ?',
                         key).fetchone()
        if row is None:
            if order.state == 'confirmed':
                raise Problem('confirmed_install_immutable', 409)
            db.execute('INSERT INTO installed_pieces VALUES (?, ?, ?, ?)', (*key, metadata, piece.audio))
            continue
        if row['metadata'] != metadata or (row['audio'] and piece.audio and row['audio'] != piece.audio):
            raise Problem('piece_conflict', 409, number=piece.segment.number)
        if row['audio'] is None and piece.audio is not None:
            if order.state == 'confirmed':
                raise Problem('confirmed_install_immutable', 409)
            db.execute('UPDATE installed_pieces SET audio = ? WHERE install_id = ? AND number = ?',
                       (piece.audio, *key))


def get_arrivals(db, install_id):
    rows = db.execute('SELECT metadata, audio FROM installed_pieces WHERE install_id = ? ORDER BY number',
                      (install_id,))
    return [InstalledPiece.from_packet({**load(row['metadata']), 'audio': row['audio']}) for row in rows]


def read_installed_piece(piece):
    if not piece.audio:
        raise Problem('unreadable_piece', 422, number=piece.segment.number, source=piece.segment.source)
    return piece.audio
