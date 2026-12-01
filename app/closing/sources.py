from dataclasses import dataclass

from app.office.open_editions import get_confirmed_lineage
from app.office.orders import list_shift_permits, read_confirmed_outcomes


@dataclass(frozen=True)
class ShiftSources:
    shift_id: str
    snapshots: dict
    missing: tuple[str, ...]
    permits: list
    office_receipts: list[dict]
    lineages: dict


def collect_shift_sources(db, shift_id, expected_stations, snapshots):
    missing = tuple(station for station in expected_stations if station not in snapshots)
    permits = list_shift_permits(db, shift_id)
    receipts = read_confirmed_outcomes(db, shift_id)
    copy_ids = {permit.copy_id for permit, _, _ in permits}
    for snapshot in snapshots.values():
        for records in (snapshot['plays'], snapshot['receipts']):
            copy_ids.update(record['copy_id'] for record in records)
    lineages = {copy_id: get_confirmed_lineage(db, copy_id) for copy_id in sorted(copy_ids)}
    return ShiftSources(shift_id, snapshots, missing, permits, receipts, lineages)
