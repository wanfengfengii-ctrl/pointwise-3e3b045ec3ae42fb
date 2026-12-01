from dataclasses import asdict

from app.install.auditions import audition_copy
from app.install.checks import validate_complete_copy
from app.install.deliveries import get_arrivals
from app.player.journal import append_play
from app.player.local_store import get_playable_copy
from app.storage import Problem


def play(db, station, edition_id, shift_id):
    copy = get_playable_copy(db, station, edition_id)
    if copy is None:
        return {'status': 'unavailable', 'reason': 'no_playable_copy'}
    try:
        pieces = validate_complete_copy(copy.manifest, get_arrivals(db, copy.install_id))
        played = audition_copy(copy.manifest, pieces)
    except Problem as problem:
        return {'status': 'unavailable', 'reason': problem.code}
    record = append_play(db, shift_id, copy, played)
    return {'status': 'played', 'audio': played.audio, 'play': asdict(record)}
