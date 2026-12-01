import json
import unittest
from tempfile import TemporaryDirectory

from app.demo import pieces_for, request, running_desk
from app.office.desk import read_sample


class DeskFixture:
    def __init__(self, root):
        self.root = root
        self.sample = read_sample()
        self.shift_id = self.sample['shift_id']
        self.connection = None
        self.reopen()

    def close(self):
        if self.connection is not None:
            self.connection.__exit__(None, None, None)
            self.connection = None

    def reopen(self):
        self.close()
        connection = running_desk(self.root)
        self.url = connection.__enter__()
        self.connection = connection

    def send(self, path, **data):
        return request(self.url, path, **data)

    def call(self, path, **data):
        status, result = self.send(path, **data)
        if status != 200:
            raise AssertionError(f'{path} returned HTTP {status}: {result}')
        return result

    def publish(self, index=0):
        revision = self.sample['recordings'][index]
        checked = self.call('/preview', revision_id=revision['revision_id'])
        return self.call('/publish', preview_id=checked['preview_id'])

    def install(self, station, edition, *, install_id=None, pieces=None):
        if pieces is None:
            pieces = pieces_for(edition, self.sample['audio'])
        return self.call('/install', station=station, edition_id=edition['edition_id'],
                         install_id=install_id or edition['revision_id'], pieces=pieces)

    def play(self, station, edition):
        return self.call('/play', station=station, edition_id=edition['edition_id'])

    def paired(self, index=0):
        edition = self.publish(index)
        east = self.install('east', edition)['copy']
        west = self.install('west', edition)['copy']
        return edition, east, west

    def permit(self, copy, request_id):
        return self.call('/permit', request_id=request_id, station=copy['station'],
                         edition_id=copy['edition_id'], copy_id=copy['copy_id'])

    def execute(self, document):
        return self.call('/execute', station=document['station'], permit=document)

    def link(self, station, online):
        return self.call('/link', station=station, online=online)

    def events(self, station):
        return self.call('/station-events', station=station, shift_id=self.shift_id)

    def book(self):
        return self.call('/book', shift_id=self.shift_id)


class DeskTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory(prefix='bridge-tests-'))
        self.desk = DeskFixture(root)
        self.addCleanup(self.desk.close)

    def assert_error(self, path, code, error, **data):
        status, response = self.desk.send(path, **data)
        self.assertEqual(status, code, response)
        self.assertEqual(response.get('error'), error, response)
        return response

    def evidence(self, case_id, inputs, expected, actual, downstream_expected, downstream_actual,
                 code_paths, oracle):
        self.assertEqual(expected, actual)
        self.assertEqual(downstream_expected, downstream_actual)
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
            'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
            'code_paths': code_paths, 'oracle': oracle,
        }, ensure_ascii=False, sort_keys=True))
