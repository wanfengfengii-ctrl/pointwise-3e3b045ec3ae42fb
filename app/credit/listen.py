from app.catalog.editions import get_edition
from app.credit import store
from app.install.auditions import audition_copy
from app.install.checks import validate_complete_copy
from app.install.deliveries import get_arrivals
from app.player.local_store import get_playable_copy
from app.storage import Problem, array, object_value, text

STATIONS = ('east', 'west')
ACTIONS = ('open', 'play', 'claim', 'status')


def other(station):
    return 'west' if station == 'east' else 'east'


def _segment_number(body, field='segment_number'):
    value = body.get(field)
    if type(value) is not int:
        raise Problem('invalid_field', field=field)
    return value


def _station_group(db, group_id):
    group = store.get_station_group(db, group_id)
    if group is None:
        raise Problem('unknown_group', 404)
    return group


def _check_segment(group, segment_number):
    manifest = group['manifest']
    if not 1 <= segment_number <= len(manifest['segments']):
        raise Problem('unknown_segment', 404)
    return manifest['segments'][segment_number - 1]


# ---------- open（馆务库；两台在线且均已确认该正式版可播） ----------

def open_group(db, body, station_keys, online_check, confirmed_stations):
    request_id = text(body.get('request_id'), 'request_id')
    edition_id = text(body.get('edition_id'), 'edition_id')
    shift_id = _active_shift_id(db)
    if shift_id is None:
        raise Problem('shift_closed', 409)
    previous = store.get_office_group_by_request(db, request_id)
    if previous is not None:
        if previous['edition_id'] != edition_id:
            raise Problem('request_conflict', 409)
        return {'status': 'opened', 'group_id': previous['group_id'],
                'manifest': previous['manifest'], 'station_keys': station_keys}
    manifest = get_edition(db, edition_id)
    for station in STATIONS:
        if not online_check(station):
            raise Problem('link_down', 409)
    shift_id = _active_shift_id(db)
    if store.count_office_shift_groups(db, shift_id):
        raise Problem('group_already_open', 409)
    confirmed = confirmed_stations(edition_id)
    if sorted(confirmed) != list(STATIONS):
        raise Problem('copies_not_confirmed', 409,
                      stations=[s for s in STATIONS if s not in confirmed])
    group_id = f'group:{request_id}'
    if store.get_office_group(db, group_id) is not None:
        raise Problem('request_conflict', 409)
    store.save_office_group(db, {'group_id': group_id, 'request_id': request_id,
                                 'shift_id': shift_id, 'edition_id': edition_id,
                                 'manifest': manifest.packet()})
    return {'status': 'opened', 'group_id': group_id,
            'manifest': manifest.packet(), 'station_keys': station_keys}


def _active_shift_id(db):
    from app.closing.shifts import get_active_shift
    active = get_active_shift(db)
    return active.shift_id if active is not None and active.state == 'open' else None


# ---------- play（听台库；断联可办，收账后仅成功原号可复领） ----------

def play_credit(db, body, station, secret, shift_open):
    group_id = text(body.get('group_id'), 'group_id')
    request_id = text(body.get('request_id'), 'request_id')
    segment_number = _segment_number(body)
    kind = 'supplement' if 'authorization' in body else 'initial'
    group = _station_group(db, group_id)
    previous = store.get_listen_play_by_request(db, request_id)
    if previous is not None:
        row = previous['row']
        if (row['group_id'], row['station'], row['segment_number'], row['kind']) != (
                group_id, station, segment_number, kind):
            raise Problem('request_conflict', 409)
        # 同号同参重开复领原结果，不新增实播。
        return {'status': 'played', 'audio': previous['result']['audio'],
                'receipt': previous['receipt'].envelope(secret)}
    if not shift_open:
        raise Problem('shift_closed', 409)
    _check_segment(group, segment_number)
    if kind == 'supplement':
        return _supplement_play(db, body, group, station, secret, request_id, segment_number)
    return _initial_play(db, group, station, secret, request_id, segment_number)


def _playable_piece_audio(db, group, segment_number):
    copy = get_playable_copy(db, group['station'], group['edition_id'])
    if copy is None:
        return None
    try:
        pieces = validate_complete_copy(copy.manifest, get_arrivals(db, copy.install_id))
        audition_copy(copy.manifest, pieces)
    except Problem:
        return None
    piece = pieces[segment_number - 1]
    if not piece.audio:
        return None
    return copy, piece.audio


def _initial_play(db, group, station, secret, request_id, segment_number):
    if store.get_listen_play(db, group['group_id'], 'initial') is not None:
        raise Problem('initial_eligibility_spent', 409)
    playable = _playable_piece_audio(db, group, segment_number)
    if playable is None:
        # 无可播副本时没有新实播原执，也不登记请求。
        raise Problem('no_playable_copy', 409)
    copy, audio = playable
    receipt, _ = store.append_listen_play(
        db, group_id=group['group_id'], station=station, request_id=request_id,
        edition_id=group['edition_id'], segment_number=segment_number,
        copy_id=copy.copy_id, kind='initial', audio=audio)
    return {'status': 'played', 'audio': audio, 'receipt': receipt.envelope(secret)}


def _supplement_play(db, body, group, station, secret, request_id, segment_number):
    authorization = object_value(body.get('authorization'), 'authorization')
    packet = store.read_authorization(authorization, secret)
    if (packet['group_id'] != group['group_id'] or packet['target_station'] != station
            or packet['edition_id'] != group['edition_id']
            or packet['station'] != station):
        raise Problem('authorization_mismatch', 409)
    claim = store.get_claim(db, packet['claim_request_id'])
    if claim is None or claim['target_station'] != station:
        raise Problem('authorization_mismatch', 409)
    if claim['state'] == 'spent':
        raise Problem('authorization_spent', 409)
    if claim['state'] != 'authorized':
        raise Problem('authorization_not_ready', 409)
    initial = store.get_listen_play(db, group['group_id'], 'initial')
    if initial is None:
        raise Problem('initial_receipt_missing', 409)
    # 获权台只可补听本版另一段一次。
    if initial['receipt'].segment_number == segment_number:
        raise Problem('segment_already_heard', 409)
    playable = _playable_piece_audio(db, group, segment_number)
    if playable is None:
        # 站端已退用等：没有新实播原执，授权保留可日后复投。
        raise Problem('no_playable_copy', 409)
    copy, audio = playable
    receipt, _ = store.append_listen_play(
        db, group_id=group['group_id'], station=station, request_id=request_id,
        edition_id=group['edition_id'], segment_number=segment_number,
        copy_id=copy.copy_id, kind='supplement', audio=audio)
    store.update_claim_state(db, claim['request_id'], 'spent',
                             {**claim['result'], 'status': 'spent'})
    return {'status': 'played', 'audio': audio, 'receipt': receipt.envelope(secret)}


# ---------- claim（两跳裁决；断联时只凭本站账与交入原件） ----------

def claim_credit(db, body, station, secret, shift_open):
    group_id = text(body.get('group_id'), 'group_id')
    target_station = text(body.get('target_station'), 'target_station')
    request_id = text(body.get('request_id'), 'request_id')
    if target_station not in STATIONS:
        raise Problem('unknown_station', 404)
    group = _station_group(db, group_id)
    handoffs = body.get('handoffs') or []
    if not isinstance(handoffs, list):
        raise Problem('invalid_field', field='handoffs')
    previous = store.get_claim(db, request_id)
    if previous is not None:
        return _replay_claim(db, previous, body, group, station, secret, handoffs)
    if not shift_open:
        raise Problem('shift_closed', 409)
    if handoffs:
        return _continue_with_handoff(db, body, group, station, secret, request_id,
                                      target_station, handoffs)
    return _first_hop(db, body, group, station, secret, request_id, target_station)


def _binding_of(body):
    return {'group_id': body.get('group_id'), 'target_station': body.get('target_station'),
            'receipts': body.get('receipts')}


def _same_binding(claim, body):
    return claim['binding'] == _binding_of(body)


def _replay_claim(db, claim, body, group, station, secret, handoffs):
    if not _same_binding(claim, body):
        # 原号改参、串组串台。
        raise Problem('request_conflict', 409)
    if claim['station'] != station:
        raise Problem('claim_station_mismatch', 409)
    if claim['state'] in ('pending', 'verifying'):
        if not handoffs:
            # 待核申领按原号续办，目标和双初听原执保持原样。
            return claim['result'], 202
        return _continue_with_handoff(db, body, group, station, secret,
                                      claim['request_id'], claim['target_station'], handoffs, claim)
    if claim['state'] in ('authorized', 'spent'):
        # 成功后同号同参复领首次结果。
        return claim['result']
    raise Problem('claim_conflict', 409, **_conflict_details(claim))


def _parse_pair(body, group):
    packets = array(body.get('receipts'), 'receipts')
    if len(packets) != 2:
        raise Problem('invalid_field', field='receipts')
    receipts = [store.ListenReceipt.from_envelope(packet) for packet in packets]
    if any(receipt.station not in STATIONS for receipt in receipts):
        raise Problem('receipt_pair_invalid', 422)
    if receipts[0].station == receipts[1].station:
        raise Problem('receipt_pair_invalid', 422)
    for receipt in receipts:
        if receipt.group_id != group['group_id'] or receipt.edition_id != group['edition_id']:
            raise Problem('receipt_identity_mismatch', 409)
        if receipt.kind != 'initial':
            raise Problem('receipt_kind_invalid', 422)
        _check_segment(group, receipt.segment_number)
    # 两张本组初听原执须指向同一正式原段（同版同段）；同文异段分别计，不能补回。
    if receipts[0].segment_number != receipts[1].segment_number:
        raise Problem('segments_differ', 409,
                      segment_numbers=sorted(r.segment_number for r in receipts))
    by_station = {receipt.station: (packet, receipt)
                  for packet, receipt in zip(packets, receipts, strict=True)}
    return by_station


def _first_hop(db, body, group, station, secret, request_id, target_station):
    if store.get_group_claim(db, group['group_id']) is not None:
        # 本站同组已有申领（待核或已授权）：每组每台至多一个目标。
        raise Problem('claim_conflict', 409)
    by_station = _parse_pair(body, group)
    local_packet, local = by_station[station]
    peer_packet, _ = by_station[other(station)]
    _verify_local_receipt(db, group, local_packet, secret)
    # 对台原执本站不能直验：封待核交接件，值班员携双原执往对台核验。
    attestation = store.make_attestation(
        secret, attestation_id=f'attest:{request_id}', group_id=group['group_id'],
        station=station, target_station=target_station,
        receipt=peer_packet, claim_request_id=request_id)
    result = {'status': 'pending', 'next_station': other(station),
              'handoffs': [attestation], 'target_station': target_station,
              'group_id': group['group_id'], 'request_id': request_id}
    store.save_claim(db, request_id=request_id, group_id=group['group_id'], station=station,
                     target_station=target_station, state='pending',
                     binding=_binding_of(body), result=result)
    return result, 202


def _continue_with_handoff(db, body, group, station, secret, request_id,
                           target_station, handoffs, claim=None):
    if len(handoffs) != 1:
        raise Problem('invalid_field', field='handoffs')
    envelope = handoffs[0]
    kind = store.document_kind(envelope)
    if kind == 'attestation':
        return _verify_peer(db, body, group, station, secret, envelope, request_id,
                            target_station, claim)
    if kind == 'verification':
        return _authorize(db, body, group, station, secret, envelope, request_id,
                          target_station, claim)
    return _receive_conflict(db, group, station, secret, envelope, request_id,
                             target_station, claim)


def _verify_peer(db, body, group, station, secret, envelope, request_id, target_station, claim):
    packet = store.read_attestation(envelope, group['peer_key'])
    peer = group['peer_station']
    if (packet['group_id'] != group['group_id'] or packet['station'] != peer
            or packet['target_station'] != target_station
            or packet['claim_request_id'] != request_id):
        raise Problem('handoff_mismatch', 409)
    by_station = _parse_pair(body, group)
    # 交接件携来的正是本站原执：核验台凭本站账与递交原件核对。
    local_packet, local = by_station[station]
    if store.ListenReceipt.from_envelope(packet['receipt']) != local:
        raise Problem('handoff_mismatch', 409)
    _verify_local_receipt(db, group, local_packet, secret)
    # 同组在核验台已有任何申领：同一对原执送往相反目标也只能授权一台，证据齐备不待核。
    existing = store.get_group_claim(db, group['group_id'])
    if existing is not None:
        return _issue_conflict(db, group, station, secret, existing, request_id,
                               target_station, claim)
    # 核验台登记本组核验中申领（每组每台至多一个），供相反目标裁决。
    verifying_result = {'status': 'pending', 'next_station': peer,
                        'handoffs': [], 'target_station': target_station,
                        'group_id': group['group_id'], 'request_id': request_id}
    store.save_claim(db, request_id=request_id, group_id=group['group_id'], station=station,
                     target_station=target_station, state='verifying',
                     binding=_binding_of(body), result=verifying_result)
    verification = store.make_verification(
        secret, verification_id=f'verify:{request_id}', group_id=group['group_id'],
        station=station, target_station=target_station,
        receipt=packet['receipt'], claim_request_id=request_id)
    result = {'status': 'pending', 'next_station': peer, 'handoffs': [verification],
              'target_station': target_station, 'group_id': group['group_id'],
              'request_id': request_id}
    return result, 202


def _authorize(db, body, group, station, secret, envelope, request_id, target_station, claim):
    packet = store.read_verification(envelope, group['peer_key'])
    peer = group['peer_station']
    if (packet['group_id'] != group['group_id'] or packet['station'] != peer
            or packet['target_station'] != target_station
            or packet['claim_request_id'] != request_id):
        raise Problem('handoff_mismatch', 409)
    by_station = _parse_pair(body, group)
    # 核验件携回对台原执：经办台核与原申领双原执连续一致。
    _, peer_receipt = by_station[peer]
    if store.ListenReceipt.from_envelope(packet['receipt']) != peer_receipt:
        raise Problem('handoff_mismatch', 409)
    # 经办台同时凭本站账核自己的初听原执。
    local_packet, _ = by_station[station]
    _verify_local_receipt(db, group, local_packet, secret)
    if claim is None:
        raise Problem('unknown_claim', 404)
    if claim['state'] != 'pending':
        raise Problem('claim_conflict', 409, **_conflict_details(claim))
    # 同组在经办台已有办成的相反目标：只能授权一台。
    existing = store.get_group_claim(db, group['group_id'])
    if existing is not None and existing['request_id'] != request_id \
            and existing['state'] in ('authorized', 'spent'):
        return _issue_conflict(db, group, station, secret, existing, request_id,
                               target_station, claim)
    # 授权由获权台本站封出、本站密钥验签；原执来自两台，资格只依本站账与递交原件。
    authorization = store.make_authorization(
        secret, authorization_id=f'auth:{request_id}', group_id=group['group_id'],
        station=station, target_station=target_station, edition_id=group['edition_id'],
        claim_request_id=request_id)
    result = {'status': 'authorized', 'target_station': target_station,
              'authorization': authorization, 'group_id': group['group_id'],
              'request_id': request_id}
    store.update_claim_state(db, request_id, 'authorized', result)
    return result


def _issue_conflict(db, group, station, secret, existing, request_id, target_station, claim):
    conflict = store.make_conflict(
        secret, conflict_id=f'conflict:{request_id}', group_id=group['group_id'],
        station=station, target_station=target_station,
        existing_request_id=existing['request_id'], existing_target=existing['target_station'],
        existing_state=existing['state'], claim_request_id=request_id)
    # claim 仅当同库同号已存在（经办台相反目标）时落 rejected；核验台冲突不建行。
    if claim is not None and claim['station'] == station:
        store.update_claim_state(db, request_id, 'rejected',
                                 {**claim['result'], 'status': 'rejected'})
    raise Problem('claim_conflict', 409, handoffs=[conflict],
                  **_conflict_details(existing))


def _receive_conflict(db, group, station, secret, envelope, request_id, target_station, claim):
    packet = store.read_conflict(envelope, group['peer_key'])
    peer = group['peer_station']
    if (packet['group_id'] != group['group_id'] or packet['station'] != peer
            or packet['target_station'] != target_station
            or packet['claim_request_id'] != request_id):
        raise Problem('handoff_mismatch', 409)
    if claim is not None and claim['station'] == station:
        store.update_claim_state(db, request_id, 'rejected',
                                 {**claim['result'], 'status': 'rejected'})
    raise Problem('claim_conflict', 409, handoffs=[envelope],
                  target_station=packet['existing_target'],
                  authorized_request_id=packet['existing_request_id'],
                  state=packet['existing_state'])


def _conflict_details(claim):
    return {'target_station': claim['target_station'],
            'authorized_request_id': claim['request_id'], 'state': claim['state']}


def _verify_local_receipt(db, group, envelope, secret):
    # 本站原执须用本站密钥验签，再与本站实播账逐字段核对。
    receipt = store.ListenReceipt.open_envelope(envelope, secret)
    if receipt.station != group['station']:
        raise Problem('receipt_station_mismatch', 409)
    play = store.get_listen_play(db, group['group_id'], 'initial')
    if play is None or play['receipt'] != receipt:
        raise Problem('receipt_not_on_record', 409)


# ---------- status（只读；断联与收账后均可） ----------

def status_credit(db, body, station, secret):
    group_id = text(body.get('group_id'), 'group_id')
    group = _station_group(db, group_id)
    initial = store.get_listen_play(db, group_id, 'initial')
    supplement = store.get_listen_play(db, group_id, 'supplement')
    claim = store.get_group_claim(db, group_id)
    eligibility = 'ineligible' if initial is not None else 'eligible'
    if claim is None or claim['state'] == 'rejected':
        claim_status, target_station = 'none', None
    else:
        # 核验中仍属待核，对外只暴露文档四态。
        claim_status = 'pending' if claim['state'] == 'verifying' else claim['state']
        target_station = claim['target_station']
    return {
        'group_id': group_id, 'station': station,
        'eligibility': eligibility, 'claim_status': claim_status,
        'target_station': target_station,
        'initial_receipt': initial['receipt'].envelope(secret) if initial else None,
        'supplement_receipt': supplement['receipt'].envelope(secret) if supplement else None,
    }
