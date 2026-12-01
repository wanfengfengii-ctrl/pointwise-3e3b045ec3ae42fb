from dataclasses import asdict, dataclass

from app.catalog.segments import check_coverage
from app.install.deliveries import read_installed_piece
from app.storage import Problem


@dataclass(frozen=True)
class AuditionResult:
    audio: str
    duration_ms: int
    segments: list[dict]


def audition_copy(manifest, pieces):
    parts = [read_installed_piece(piece) for piece in pieces]
    segments = tuple(piece.segment for piece in pieces)
    duration = check_coverage(segments)
    if duration != manifest.duration_ms or segments != manifest.segments:
        raise Problem('audition_mismatch', 422)
    return AuditionResult(''.join(parts), duration, [asdict(segment) for segment in segments])
