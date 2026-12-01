from tests.fixture import DeskTests


class RetirementTests(DeskTests):
    def test_offline_duplicate_returns_receipt(self):
        edition, east, west = self.desk.paired()
        reply = self.desk.permit(west, 'west-normal')
        self.assertEqual(reply['status'], 'issued')
        document = reply['permit']
        self.desk.link('west', False)
        first = self.desk.execute(document)['receipt']
        wait = self.desk.call('/lookup', permit_id=document['permit_id'], pull=True)
        self.assertEqual(wait['status'], 'pending')
        self.desk.reopen()
        duplicate = self.desk.execute(document)['receipt']
        self.assertEqual(duplicate, first)
        self.assertEqual(self.desk.events('west')['receipts'], [first])
        self.assertEqual(self.desk.play('west', edition)['status'], 'unavailable')
        self.assertEqual(self.desk.permit(west, 'west-normal'), reply)
        self.desk.link('west', True)
        settled = self.desk.call('/lookup', permit_id=document['permit_id'], pull=True)
        self.assertEqual(settled['receipt'], first)
        guard = self.desk.play('east', edition)
        self.evidence('v5', {'permit': 'p:west-normal', 'station_reopened': True},
                      ['west:retirement:1', 1], [duplicate['receipt_id'], duplicate['sequence']],
                      ['retired', east['copy_id']], [settled['status'], guard['play']['copy_id']],
                      ['app/player/retirement.py', 'app/player/receipts.py', 'app/office/reconcile.py'],
                      '西台仅一次实退，馆务收回同一原执，东台剩余副本可播')

    def test_queued_request(self):
        edition, east, west = self.desk.paired()
        document = self.desk.permit(west, 'west-first')['permit']
        self.desk.link('west', False)
        self.desk.execute(document)
        self.assertEqual(self.desk.play('west', edition)['status'], 'unavailable')
        pending = self.desk.permit(east, 'east-next')
        self.assertEqual(pending['status'], 'waiting', 'PLAYABLE_GUARD_PENDING')
        self.assertNotIn('permit', pending)
        self.assertEqual(self.desk.play('east', edition)['status'], 'played')
        self.assert_error('/permit', 409, 'request_conflict', request_id='east-next',
                          station='west', edition_id=edition['edition_id'], copy_id=west['copy_id'])
        self.desk.link('west', True)
        known = self.desk.call('/lookup', permit_id=document['permit_id'], pull=True)
        self.assertEqual(known['receipt']['copy_id'], west['copy_id'])
        refused = self.desk.permit(east, 'east-next')
        self.assertEqual((refused['status'], refused['reason']), ('refused', 'last_playable_copy'))
        self.assertEqual(self.desk.play('east', edition)['status'], 'played')

    def test_only_playable_copy_protected(self):
        edition = self.desk.publish()
        checked = self.desk.call('/preview', revision_id='bridge-cantonese-1')
        self.assertEqual(checked['status'], 'passed')
        east = self.desk.install('east', edition)['copy']
        retired = self.desk.permit(east, 'east-only')
        self.assertNotIn('permit', retired)
        played = self.desk.play('east', edition)
        self.evidence('v6', {'confirmed_copy': east['copy_id'], 'other_stage': 'preview'},
                      ['refused', 'last_playable_copy'], [retired['status'], retired['reason']],
                      ['played', east['copy_id']], [played['status'], played['play']['copy_id']],
                      ['app/office/open_editions.py', 'app/office/availability.py', 'app/player/playback.py'],
                      '没有第二份同一正式讲词的可播副本，试听不能担保')

    def test_other_edition(self):
        mandarin = self.desk.publish()
        cantonese = self.desk.publish(1)
        east = self.desk.install('east', mandarin)['copy']
        self.desk.install('west', cantonese)
        self.assertEqual(self.desk.play('west', cantonese)['status'], 'played')
        refusal = self.desk.permit(east, 'mandarin-only')
        self.assertEqual((refusal['status'], refusal['reason']), ('refused', 'last_playable_copy'))
        self.assertEqual(self.desk.play('east', mandarin)['play']['copy_id'], east['copy_id'])

    def test_voided_permit(self):
        edition, east, west = self.desk.paired()
        self.assertEqual(self.desk.permit(east, 'east-held')['status'], 'issued')
        self.assertEqual(self.desk.permit(west, 'west-draft')['status'], 'waiting')
        voided = self.desk.call('/void-draft', request_id='west-draft')
        document = voided['permit']
        self.assertEqual(document['decision'], 'voided')
        self.assert_error('/void-draft', 409, 'draft_not_waiting', request_id='east-held')
        self.desk.link('west', False)
        self.assert_error('/execute', 409, 'voided_permit', station='west', permit=document)
        self.assertEqual(self.desk.play('west', edition)['play']['copy_id'], west['copy_id'])
        self.assertEqual(self.desk.events('west')['receipts'], [])
        self.assertEqual(self.desk.call('/lookup', permit_id=document['permit_id'])['status'], 'voided')

    def test_changed_execution(self):
        _, east, west = self.desk.paired()
        document = self.desk.permit(west, 'execute-identity')['permit']
        first = self.desk.execute(document)['receipt']
        self.desk.reopen()
        changed = {**document, 'copy_id': east['copy_id']}
        self.assert_error('/execute', 409, 'permit_conflict', station='west', permit=changed)
        self.assertEqual(self.desk.execute(document)['receipt'], first)
        self.assertEqual(self.desk.events('west')['receipts'], [first])

    def test_receipt_identity(self):
        _, east, west = self.desk.paired()
        document = self.desk.permit(west, 'receipt-identity')['permit']
        first = self.desk.execute(document)['receipt']
        for change in ({'copy_id': east['copy_id']}, {'station': 'east'}):
            self.assert_error('/lookup', 409, 'receipt_identity_mismatch', permit_id=document['permit_id'],
                              receipt={**first, **change})
        self.assertEqual(self.desk.call('/lookup', permit_id=document['permit_id'])['status'], 'pending')
        self.assertEqual(self.desk.call('/lookup', permit_id=document['permit_id'], receipt=first)['receipt'], first)
