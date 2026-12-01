from app.storage import Problem


def validate_piece_identity(manifest, piece):
    number = piece.segment.number
    if type(number) is not int or not 1 <= number <= len(manifest.segments):
        raise Problem('mixed_revision', 422, number=number)
    if (piece.revision_id != manifest.revision_id or
            type(piece.segment.start_ms) is not int or type(piece.segment.end_ms) is not int or
            piece.segment != manifest.segments[number - 1]):
        raise Problem('mixed_revision', 422, number=number)


def validate_complete_copy(manifest, pieces):
    by_number = {}
    for piece in pieces:
        validate_piece_identity(manifest, piece)
        number = piece.segment.number
        if number in by_number:
            raise Problem('piece_conflict', 409, number=number)
        by_number[number] = piece
    missing = [segment.number for segment in manifest.segments if segment.number not in by_number]
    if missing:
        raise Problem('missing_segments', 422, missing=missing)
    return [by_number[segment.number] for segment in manifest.segments]
