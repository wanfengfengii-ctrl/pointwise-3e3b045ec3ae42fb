from dataclasses import asdict, dataclass

from app.install.auditions import audition_copy
from app.install.checks import validate_complete_copy, validate_piece_identity
from app.install.deliveries import InstalledPiece, get_arrivals, record_arrivals
from app.install.orders import advance_install_order, open_install_order
from app.player.local_store import get_local_copy, register_playable
from app.storage import Problem


@dataclass(frozen=True)
class ConfirmedCopy:
    station: str
    copy_id: str
    install_id: str
    edition_id: str
    revision_id: str
    duration_ms: int
    segments: list[dict]

    @classmethod
    def from_local(cls, copy):
        manifest = copy.manifest
        return cls(copy.station, copy.copy_id, copy.install_id, manifest.edition_id,
                   manifest.revision_id, manifest.duration_ms, manifest.packet()['segments'])


def install(db, station, install_id, manifest, piece_packets):
    pieces = [InstalledPiece.from_packet(packet) for packet in piece_packets]
    for piece in pieces:
        validate_piece_identity(manifest, piece)
    order = open_install_order(db, install_id, station, manifest.edition_id)
    record_arrivals(db, order, pieces)
    copy_id = f'{station}:{install_id}'
    if order.state == 'confirmed':
        copy = get_local_copy(db, station, copy_id)
        return {'status': 'confirmed', 'copy': asdict(ConfirmedCopy.from_local(copy))}
    try:
        ordered = validate_complete_copy(manifest, get_arrivals(db, install_id))
    except Problem as problem:
        if problem.code != 'missing_segments':
            raise
        return {'status': 'waiting_segments', 'install_id': install_id, **problem.details}
    order = advance_install_order(db, order, 'audition')
    try:
        played = audition_copy(manifest, ordered)
    except Problem as problem:
        return {'status': 'audition_failed', 'install_id': install_id,
                'error': problem.code, **problem.details}
    copy = register_playable(db, station, copy_id, install_id, manifest)
    advance_install_order(db, order, 'confirmed')
    return {'status': 'confirmed', 'copy': asdict(ConfirmedCopy.from_local(copy)),
            'audition': asdict(played)}
