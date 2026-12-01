import json
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.office.desk import read_sample, serve


@contextmanager
def running_desk(root):
    with serve(root, port=0) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            worker.join()


def request(base_url, path, **fields):
    outgoing = Request(base_url + path, json.dumps(fields).encode('utf-8'),
                       headers={'Content-Type': 'application/json'}, method='POST')
    try:
        response = urlopen(outgoing, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        return response.code, json.load(response)


def pieces_for(manifest, audio):
    return [{**segment, 'revision_id': manifest['revision_id'], 'audio': audio.get(segment['source'])}
            for segment in manifest['segments']]


def _require(actual, expected, step):
    if actual != expected:
        raise RuntimeError(f'{step}: expected {expected!r}, obtained {actual!r}')


def main():
    sample = read_sample()
    with TemporaryDirectory(prefix='bridge-guide-') as directory, running_desk(directory) as base_url:
        def call(path, **data):
            code, result = request(base_url, path, **data)
            _require(code, 200, path)
            return result

        manifests = []
        for recording, duration in zip(sample['recordings'], (2000, 1800), strict=True):
            checked = call('/preview', revision_id=recording['revision_id'])
            _require(checked['duration_ms'], duration, '连续覆盖')
            edition = call('/publish', preview_id=checked['preview_id'])
            _require(edition['segments'], recording['segments'], '正式段件')
            manifests.append(edition)
        mandarin, cantonese = manifests
        copies = {}
        for station in ('east', 'west'):
            for edition in manifests:
                arrival = call('/install', station=station, edition_id=edition['edition_id'],
                               install_id=edition['revision_id'], pieces=pieces_for(edition, sample['audio']))
                _require(arrival['status'], 'confirmed', '实际试播')
                copies[station, edition['edition_id']] = arrival['copy']
        edition_id = mandarin['edition_id']
        heard = call('/play', station='east', edition_id=edition_id)
        _require(heard['audio'], '石桥建于清末。河湾原有渡口。', '东台普通话实播')
        _require(heard['play']['sequence'], 1, '本站首播')
        cantonese_heard = call('/play', station='west', edition_id=cantonese['edition_id'])
        _require(cantonese_heard['audio'], '條石橋係清末起嘅。河灣以前有個渡頭。', '西台粤语实播')
        granted = call('/permit', request_id='patrol-west', station='west', edition_id=edition_id,
                       copy_id=copies['west', edition_id]['copy_id'])
        _require(granted['status'], 'issued', '馆务签发')
        document = granted['permit']
        call('/link', station='west', online=False)
        call('/execute', station='west', permit=document)
        pending = call('/lookup', permit_id=document['permit_id'], pull=True)
        _require(pending['status'], 'pending', '断联未收执')
        waiting = call('/book', shift_id=sample['shift_id'])
        _require(waiting['status'], 'waiting', '闭馆等待原执')
        call('/link', station='west', online=True)
        first = call('/execute', station='west', permit=document)['receipt']
        settled = call('/lookup', permit_id=document['permit_id'], receipt=first)
        _require(settled['receipt'], first, '馆务核回首次原执')
        signed = call('/book', shift_id=sample['shift_id'])
        _require(signed['retirements'], [first], '闭馆实退去重')
        _require(signed['plays'], [heard['play'], cantonese_heard['play']], '闭馆本站实播顺序')
        _require(call('/book', book_id=signed['book_id']), signed, '按册号复领')
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'v1', 'input': sample['recordings'][0]['segments'], 'expected': 2000,
            'actual': mandarin['duration_ms'], 'downstream_expected': '石桥建于清末。河湾原有渡口。',
            'downstream_actual': heard['audio'],
            'code_paths': ['app/catalog/segments.py', 'app/catalog/editions.py', 'app/player/playback.py'],
            'oracle': '手算 1200 加 800 毫秒，按采编单将两段文稿原样相接',
        }, ensure_ascii=False))
        print(json.dumps({'book_id': signed['book_id'], 'plays': len(signed['plays']),
                          'retirements': len(signed['retirements']), 'first_receipt': first['receipt_id']},
                         ensure_ascii=False))


if __name__ == '__main__':
    main()
