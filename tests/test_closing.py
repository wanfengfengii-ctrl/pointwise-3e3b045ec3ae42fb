from copy import deepcopy

from tests.fixture import DeskTests


class ClosingTests(DeskTests):
    def retire_west(self):
        edition, east, west = self.desk.paired()
        document = self.desk.permit(west, 'closing-west')['permit']
        self.desk.link('west', False)
        first = self.desk.execute(document)['receipt']
        return edition, east, document, first

    def return_receipt(self, document, receipt):
        self.desk.link('west', True)
        return self.desk.call('/lookup', permit_id=document['permit_id'], receipt=receipt)

    def test_frozen_book_reopens(self):
        edition, east, document, receipt = self.retire_west()
        self.return_receipt(document, receipt)
        heard = self.desk.play('east', edition)['play']
        signed = self.desk.book()
        self.assertEqual(signed['status'], 'signed')
        self.assertEqual(signed['plays'], [heard])
        self.assertEqual(signed['retirements'], [receipt])
        self.assertEqual({copy['copy_id'] for copy in signed['copies']}, {east['copy_id'], receipt['copy_id']})
        self.desk.reopen()
        retrieved = self.desk.call('/book', book_id=signed['book_id'])
        self.assertEqual(retrieved, self.desk.book())
        self.assertEqual(retrieved, signed)
        self.evidence('v7', {'shift': 'bridge-day', 'reopen': True}, [1, 1],
                      [len(signed['plays']), len(signed['retirements'])],
                      ['book:bridge-day', east['copy_id'], 'west:retirement:1'],
                      [retrieved['book_id'], retrieved['plays'][0]['copy_id'],
                       retrieved['retirements'][0]['receipt_id']],
                      ['app/closing/reconcile.py', 'app/closing/books.py', 'app/closing/lookup.py'],
                      '东台实播一笔、西台实退一笔，两笔在原册重开后保持')

    def test_unconfirmed_retirement_waits(self):
        edition, east, document, receipt = self.retire_west()
        self.desk.link('west', True)
        waiting = self.desk.book()
        self.assertNotIn('book_id', waiting)
        self.assertEqual(waiting['reasons'], [{'reason': 'permit_pending', 'permit_id': document['permit_id']}])
        self.desk.reopen()
        self.assert_error('/play', 409, 'shift_closed', station='east', edition_id=edition['edition_id'])
        self.assert_error('/permit', 409, 'shift_closed', station='east', request_id='after-close',
                          edition_id=edition['edition_id'], copy_id=east['copy_id'])
        self.assertEqual(self.desk.book(), waiting)
        self.return_receipt(document, receipt)
        signed = self.desk.book()
        self.assertEqual(signed['retirements'], [receipt])
        self.evidence('v8', {'receipt_withheld': True, 'both_stations_connected': True},
                      ['waiting', False], [waiting['status'], 'book_id' in waiting],
                      ['signed', 1, receipt['copy_id']],
                      [signed['status'], len(signed['retirements']), signed['retirements'][0]['copy_id']],
                      ['app/office/reconcile.py', 'app/closing/sources.py', 'app/closing/reconcile.py'],
                      '虽已取得本站来源，馆务结局未核回前不能签册，核回后按实际原执记一笔')

    def test_duplicate_receipt(self):
        _, _, document, receipt = self.retire_west()
        self.assertEqual(self.return_receipt(document, receipt)['receipt'], receipt)
        repeated = self.desk.execute(document)['receipt']
        self.assertEqual(repeated, receipt)
        self.assertEqual(self.return_receipt(document, repeated)['receipt'], receipt)
        self.assertEqual(self.desk.events('west')['receipts'], [receipt])
        self.assertEqual(self.desk.book()['retirements'], [receipt])

    def test_incomplete_source(self):
        edition, _, _ = self.desk.paired()
        self.desk.link('west', False)
        heard = self.desk.play('west', edition)['play']
        waiting = self.desk.book()
        self.assertEqual(waiting['status'], 'waiting')
        self.assertNotIn('book_id', waiting)
        self.assertEqual(waiting['reasons'], [{'reason': 'missing_station', 'station': 'west'}])
        self.desk.link('west', True)
        self.assertEqual(self.desk.book()['plays'], [heard])

    def test_later_shift(self):
        edition, _, _ = self.desk.paired()
        old_play = self.desk.play('east', edition)['play']
        previous = self.desk.book()
        opened = self.desk.call('/shift', shift_id='bridge-evening')
        self.assertEqual(opened['state'], 'open')
        later = self.desk.play('east', edition)['play']
        self.assertEqual((later['sequence'], later['shift_id']), (2, 'bridge-evening'))
        self.desk.reopen()
        self.assertEqual(self.desk.book(), previous)
        self.assertEqual(self.desk.call('/book', book_id=previous['book_id']), previous)
        self.assertEqual(previous['plays'], [old_play])
        self.assertEqual(self.desk.call('/book', shift_id='bridge-evening')['plays'], [later])

    def test_unknown_book(self):
        self.assert_error('/book', 404, 'unknown_book', book_id='book:missing')
        self.assert_error('/book', 404, 'unknown_shift', shift_id='missing')
        self.assertEqual(self.desk.call('/shift', shift_id=self.desk.shift_id)['state'], 'open')

    def test_repeat_initialization(self):
        draft = deepcopy(self.desk.sample['recordings'][0])
        draft['title'] = '桥史普通话修订稿'
        draft['segments'][0]['source'] = 'editor-selected-arch'
        self.assertEqual(self.desk.call('/record', **draft, edit=True), draft)
        edition = self.desk.publish()
        self.desk.sample['audio']['editor-selected-arch'] = '实地复核后的桥史。'
        self.desk.install('east', edition)
        heard = self.desk.play('east', edition)
        self.assertEqual(heard['audio'], '实地复核后的桥史。河湾原有渡口。')
        signed = self.desk.book()
        self.desk.reopen()
        self.desk.reopen()
        self.assertEqual(self.desk.call('/revision', revision_id=draft['revision_id']), draft)
        self.assertEqual(self.desk.publish(), edition)
        self.assertEqual(self.desk.book(), signed)
        self.assertEqual(self.desk.events('east')['plays'], [heard['play']])
        self.desk.call('/shift', shift_id='after-initialize')
        self.assertEqual(self.desk.play('east', edition)['play']['sequence'], 2)
