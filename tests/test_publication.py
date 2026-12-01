from copy import deepcopy

from tests.fixture import DeskTests


class PublicationTests(DeskTests):
    def invalid_revision(self, name, segments, error):
        revision = {'revision_id': name, 'title': '桥史普通话查样', 'segments': segments}
        checked = self.desk.call('/preview', **revision)
        self.assertEqual(checked['status'], 'invalid')
        self.assertEqual(checked['error'], error)
        self.assertIsNone(checked['duration_ms'])
        rejected = self.assert_error('/publish', 409, 'invalid_preview', preview_id=checked['preview_id'])
        self.assertEqual(rejected['reason'], error)
        self.assert_error('/edition', 404, 'unknown_edition', edition_id=f'edition:{name}')
        return checked

    def test_contiguous_edition(self):
        sample = self.desk.sample['recordings'][0]
        checked = self.desk.call('/preview', revision_id=sample['revision_id'])
        self.assertEqual(checked['status'], 'passed')
        edition = self.desk.call('/publish', preview_id=checked['preview_id'])
        self.assertEqual(edition['revision_id'], 'bridge-mandarin-1')
        self.assertEqual(self.desk.call('/edition', edition_id=edition['edition_id']), edition)
        self.evidence('v1', sample['segments'], 2000, checked['duration_ms'],
                      [2000, 'mandarin-arch', 'mandarin-ferry'],
                      [edition['duration_ms'], *(segment['source'] for segment in edition['segments'])],
                      ['app/catalog/segments.py', 'app/catalog/preview.py', 'app/catalog/editions.py'],
                      '半开区间长度分别为 1200 和 800，原件按采编单的段序读取')
        cantonese = self.desk.publish(1)
        self.assertEqual(cantonese['duration_ms'], 1800)

    def test_gap_rejected(self):
        segments = deepcopy(self.desk.sample['recordings'][0]['segments'])
        segments[1]['start_ms'] = 1300
        checked = self.invalid_revision('gap', segments, 'gap')
        retry, response = self.desk.send('/publish', preview_id=checked['preview_id'])
        self.evidence('v2', segments, {'number': 2, 'missing_ms': 100}, checked['details'],
                      [409, 'invalid_preview'], [retry, response['error']],
                      ['app/catalog/segments.py', 'app/catalog/preview.py', 'app/catalog/editions.py'],
                      '第二段开始 1300 减第一段结束 1200，断档不能签发')

    def test_published_revision(self):
        edition = self.desk.publish()
        new = deepcopy(self.desk.sample['recordings'][0])
        new['revision_id'] = 'bridge-mandarin-2'
        new['segments'][1].update(end_ms=2400, source='corrected-ferry')
        checked = self.desk.call('/preview', **new)
        newer = self.desk.call('/publish', preview_id=checked['preview_id'])
        self.assertEqual(newer['duration_ms'], 2400)
        self.assertNotEqual(newer['edition_id'], edition['edition_id'])
        self.assertEqual(self.desk.call('/edition', edition_id=edition['edition_id']), edition)
        self.assertEqual([(row['number'], row['source']) for row in edition['segments']],
                         [(1, 'mandarin-arch'), (2, 'mandarin-ferry')])
        self.assertEqual(edition['duration_ms'], 2000)
        self.assertEqual(self.desk.install('east', edition)['copy']['revision_id'], 'bridge-mandarin-1')
        self.assertEqual(self.desk.play('east', edition)['audio'], '石桥建于清末。河湾原有渡口。')

    def test_unknown_preview(self):
        self.assert_error('/publish', 404, 'unknown_preview', preview_id='preview:absent')
        self.assert_error('/edition', 404, 'unknown_edition', edition_id='edition:absent')

    def test_empty_recording(self):
        self.invalid_revision('empty', [], 'empty_recording')

    def test_overlap(self):
        segments = deepcopy(self.desk.sample['recordings'][0]['segments'])
        segments[1]['start_ms'] = 1100
        result = self.invalid_revision('overlap', segments, 'overlap')
        self.assertEqual(result['details'], {'number': 2, 'overlap_ms': 100})

    def test_missing_sequence(self):
        segments = deepcopy(self.desk.sample['recordings'][0]['segments'])
        segments[1]['number'] = 3
        result = self.invalid_revision('missing', segments, 'missing_sequence')
        self.assertEqual(result['details']['expected_number'], 2)

    def test_invalid_interval(self):
        for index, bad in enumerate((0, -1, 1200.5, True, None)):
            with self.subTest(end_ms=bad):
                segments = deepcopy(self.desk.sample['recordings'][0]['segments'])
                segments[0]['end_ms'] = bad
                result = self.invalid_revision(f'invalid-{index}', segments, 'invalid_interval')
                self.assertEqual(result['details']['number'], 1)
