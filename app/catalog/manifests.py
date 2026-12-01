from dataclasses import asdict, dataclass

from app.catalog.segments import Segment


@dataclass(frozen=True)
class EditionManifest:
    edition_id: str
    revision_id: str
    title: str
    duration_ms: int
    segments: tuple[Segment, ...]

    def packet(self):
        return {'edition_id': self.edition_id, 'revision_id': self.revision_id,
                'title': self.title, 'duration_ms': self.duration_ms,
                'segments': [asdict(segment) for segment in self.segments]}

    @classmethod
    def from_packet(cls, packet):
        return cls(packet['edition_id'], packet['revision_id'], packet['title'],
                   packet['duration_ms'], tuple(Segment.from_packet(segment)
                                                for segment in packet['segments']))


def make_manifest(revision, duration_ms):
    return EditionManifest(f'edition:{revision.revision_id}', revision.revision_id,
                           revision.title, duration_ms, revision.segments)
