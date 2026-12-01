from dataclasses import dataclass

from app.storage import Problem, object_value, text


@dataclass(frozen=True)
class Segment:
    number: int
    start_ms: int
    end_ms: int
    source: str

    @classmethod
    def from_packet(cls, packet):
        object_value(packet, 'segment')
        if not {'number', 'start_ms', 'end_ms', 'source'} <= packet.keys():
            raise Problem('invalid_segment')
        return cls(packet['number'], packet['start_ms'], packet['end_ms'],
                   text(packet['source'], 'source'))


def check_coverage(segments):
    if not segments:
        raise Problem('empty_recording', 422)
    end = 0
    for position, segment in enumerate(segments, 1):
        if type(segment.number) is not int or segment.number != position:
            raise Problem('missing_sequence', 422, expected_number=position)
        start, stop = segment.start_ms, segment.end_ms
        if type(start) is not int or type(stop) is not int or start < 0 or stop <= start:
            raise Problem('invalid_interval', 422, number=position)
        if start > end:
            raise Problem('gap', 422, number=position, missing_ms=start - end)
        if start < end:
            raise Problem('overlap', 422, number=position, overlap_ms=end - start)
        end = stop
    return end
