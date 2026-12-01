from dataclasses import dataclass, replace

from app.storage import Problem

SCHEMA = '''
CREATE TABLE IF NOT EXISTS install_orders (
    install_id TEXT PRIMARY KEY,
    station TEXT NOT NULL,
    edition_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('collecting', 'audition', 'confirmed'))
);
'''


@dataclass(frozen=True)
class InstallOrder:
    install_id: str
    station: str
    edition_id: str
    state: str


def get_install_order(db, install_id):
    row = db.execute('SELECT * FROM install_orders WHERE install_id = ?', (install_id,)).fetchone()
    return InstallOrder(**dict(row)) if row else None


def open_install_order(db, install_id, station, edition_id):
    order = get_install_order(db, install_id)
    if order is not None:
        if (order.station, order.edition_id) != (station, edition_id):
            raise Problem('install_conflict', 409)
        return order
    db.execute('INSERT INTO install_orders VALUES (?, ?, ?, ?)',
               (install_id, station, edition_id, 'collecting'))
    return InstallOrder(install_id, station, edition_id, 'collecting')


def advance_install_order(db, order, state):
    if order.state == state:
        return order
    if (order.state, state) not in {('collecting', 'audition'), ('audition', 'confirmed')}:
        raise Problem('invalid_install_transition', 409)
    changed = db.execute('UPDATE install_orders SET state = ? WHERE install_id = ? AND state = ?',
                         (state, order.install_id, order.state))
    if not changed.rowcount:
        raise Problem('install_conflict', 409)
    return replace(order, state=state)
