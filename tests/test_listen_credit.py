import listen_credit_fixture as sponsor
from tests.fixture import DeskTests

STATIONS = ('east', 'west')


class ListenCreditTests(DeskTests):
    def setUp(self):
        super().setUp()
        self.edition, self.copies = sponsor.prepare(self.desk)
        self.group_id = self.open_group()

    def open_group(self, request_id='credit-open'):
        for station in STATIONS:
            self.desk.link(station, True)
        opened = self.desk.call('/listen-credit', action='open', request_id=request_id,
                                edition_id=self.edition['edition_id'])
        for station in STATIONS:
            self.desk.link(station, False)
        return opened['group_id']

    def initial_pair(self, segment_number=1):
        receipts = {}
        for station in STATIONS:
            played = self.desk.call('/listen-credit', action='play', group_id=self.group_id,
                                    station=station, request_id=f'initial-{station}',
                                    segment_number=segment_number)
            self.assertEqual(played['status'], 'played')
            receipts[station] = played['receipt']
        return [receipts['east'], receipts['west']]

    def authorize(self, pair, request_id='claim-west', target='west'):
        origin = 'west' if target == 'west' else 'east'
        verifier = 'east' if target == 'west' else 'west'
        code, first = self.desk.send('/listen-credit', action='claim', group_id=self.group_id,
                                     station=origin, target_station=target,
                                     request_id=request_id, receipts=pair)
        self.assertEqual(code, 202)
        self.assertEqual(first['status'], 'pending')
        self.assertEqual(first['next_station'], verifier)
        code, second = self.desk.send('/listen-credit', action='claim', group_id=self.group_id,
                                      station=verifier, target_station=target,
                                      request_id=request_id, receipts=pair,
                                      handoffs=first['handoffs'])
        self.assertEqual(code, 202)
        self.assertEqual(second['next_station'], origin)
        authorized = self.desk.call('/listen-credit', action='claim', group_id=self.group_id,
                                    station=origin, target_station=target,
                                    request_id=request_id, receipts=pair,
                                    handoffs=second['handoffs'])
        self.assertEqual(authorized['status'], 'authorized')
        self.assertEqual(authorized['target_station'], target)
        return authorized['authorization']

    def test_open_requires_both_links_and_rejects_second_group(self):
        # setUp 已在两台接通时开成一组并随即断联；断联时新办号不能开组。
        self.desk.link('west', False)
        self.assert_error('/listen-credit', 409, 'link_down', action='open',
                          request_id='blocked', edition_id=self.edition['edition_id'])
        self.desk.link('east', True)
        self.desk.link('west', True)
        # 一班至多一组。
        self.assert_error('/listen-credit', 409, 'group_already_open', action='open',
                          request_id='second', edition_id=self.edition['edition_id'])
        # 同号同参重报读回原组，不另开。
        repeat = self.desk.call('/listen-credit', action='open', request_id='credit-open',
                                edition_id=self.edition['edition_id'])
        self.assertEqual(repeat, {'status': 'opened', 'group_id': self.group_id})

    def test_initial_play_and_status(self):
        pair = self.initial_pair()
        for station, receipt in zip(STATIONS, pair, strict=True):
            self.assertEqual(receipt['kind'], 'initial')
            self.assertEqual(receipt['station'], station)
            self.assertEqual(receipt['sequence'], 1)
            status = self.desk.call('/listen-credit', action='status',
                                    group_id=self.group_id, station=station)
            self.assertEqual(status['eligibility'], 'ineligible')
            self.assertEqual(status['claim_status'], 'none')
            self.assertIsNone(status['target_station'])
            self.assertEqual(status['initial_receipt'], receipt)
            self.assertIsNone(status['supplement_receipt'])

    def test_full_supplement_flow_and_replay(self):
        pair = self.initial_pair()
        authorization = self.authorize(pair)
        # 待核原号在授权后复领首次结果。
        replay = self.desk.call('/listen-credit', action='claim', group_id=self.group_id,
                                station='west', target_station='west',
                                request_id='claim-west', receipts=pair)
        self.assertEqual(replay['authorization'], authorization)
        played = self.desk.call('/listen-credit', action='play', group_id=self.group_id,
                                station='west', request_id='supplement-west',
                                segment_number=2, authorization=authorization)
        self.assertEqual(played['audio'], '渡口在下游。')
        self.assertEqual(played['receipt']['kind'], 'supplement')
        self.assertEqual(played['receipt']['segment_number'], 2)
        # 补听只可一次：授权已 spent。
        self.assert_error('/listen-credit', 409, 'authorization_spent', action='play',
                          group_id=self.group_id, station='west', request_id='supplement-again',
                          segment_number=3, authorization=authorization)
        status = self.desk.call('/listen-credit', action='status',
                                group_id=self.group_id, station='west')
        self.assertEqual(status['claim_status'], 'spent')
        self.assertEqual(status['supplement_receipt'], played['receipt'])

    def test_opposite_targets_authorize_only_one_station(self):
        pair = self.initial_pair()
        code, west_first = self.desk.send('/listen-credit', action='claim',
                                          group_id=self.group_id, station='west',
                                          target_station='east', request_id='to-east',
                                          receipts=pair)
        self.assertEqual(code, 202)
        code, east_first = self.desk.send('/listen-credit', action='claim',
                                          group_id=self.group_id, station='east',
                                          target_station='west', request_id='to-west',
                                          receipts=pair)
        self.assertEqual(code, 202)
        # 互递来件：两台都已有本组申领，证据齐备直接冲突，不进入待核。
        self.assert_error('/listen-credit', 409, 'claim_conflict', action='claim',
                          group_id=self.group_id, station='east', target_station='east',
                          request_id='to-east', receipts=pair, handoffs=west_first['handoffs'])
        self.assert_error('/listen-credit', 409, 'claim_conflict', action='claim',
                          group_id=self.group_id, station='west', target_station='west',
                          request_id='to-west', receipts=pair, handoffs=east_first['handoffs'])

    def test_same_audio_different_segment_cannot_claim(self):
        east = self.desk.call('/listen-credit', action='play', group_id=self.group_id,
                              station='east', request_id='i-east', segment_number=1)['receipt']
        west = self.desk.call('/listen-credit', action='play', group_id=self.group_id,
                              station='west', request_id='i-west', segment_number=3)['receipt']
        # 第 1、3 段同文案但原段不同：同文异段分别计。
        response = self.assert_error('/listen-credit', 409, 'segments_differ', action='claim',
                                     group_id=self.group_id, station='east',
                                     target_station='east', request_id='diff',
                                     receipts=[east, west])
        self.assertEqual(response['segment_numbers'], [1, 3])

    def test_supplement_must_be_another_segment(self):
        pair = self.initial_pair(1)
        authorization = self.authorize(pair)
        # 获权台补听与初听同段：拒绝。
        self.assert_error('/listen-credit', 409, 'segment_already_heard', action='play',
                          group_id=self.group_id, station='west', request_id='same-segment',
                          segment_number=1, authorization=authorization)

    def test_unknown_group_and_segment(self):
        self.assert_error('/listen-credit', 404, 'unknown_group', action='status',
                          group_id='group:missing', station='east')
        self.assert_error('/listen-credit', 404, 'unknown_segment', action='play',
                          group_id=self.group_id, station='east', request_id='bad',
                          segment_number=99)

    def test_replay_same_request_keeps_sequence_changed_params_conflict(self):
        sponsor.discard_reply(self.desk, '/listen-credit', action='play',
                              group_id=self.group_id, station='east',
                              request_id='lost', segment_number=1)
        self.desk.reopen()
        first = self.desk.call('/listen-credit', action='play', group_id=self.group_id,
                               station='east', request_id='lost', segment_number=1)
        self.assertEqual(first['receipt']['sequence'], 1)
        again = self.desk.call('/listen-credit', action='play', group_id=self.group_id,
                               station='east', request_id='lost', segment_number=1)
        self.assertEqual(again['receipt'], first['receipt'])
        self.assert_error('/listen-credit', 409, 'request_conflict', action='play',
                          group_id=self.group_id, station='east', request_id='lost',
                          segment_number=2)

    def test_retired_copy_gives_no_supplement_play(self):
        pair = self.initial_pair()
        authorization = self.authorize(pair)
        permit = self.desk.permit(self.copies['west'], 'retire-for-credit')
        self.assertEqual(permit['status'], 'issued')
        self.desk.link('west', False)
        self.desk.execute(permit['permit'])
        self.assert_error('/listen-credit', 409, 'no_playable_copy', action='play',
                          group_id=self.group_id, station='west', request_id='supp',
                          segment_number=2, authorization=authorization)
        status = self.desk.call('/listen-credit', action='status',
                                group_id=self.group_id, station='west')
        self.assertIsNone(status['supplement_receipt'])

    def test_after_closing_only_status_and_replay(self):
        pair = self.initial_pair()
        authorization = self.authorize(pair)
        supplement = self.desk.call('/listen-credit', action='play', group_id=self.group_id,
                                    station='west', request_id='supp', segment_number=2,
                                    authorization=authorization)
        self.desk.link('east', True)
        self.desk.link('west', True)
        self.desk.book()
        # 收账后新办拒绝。
        self.assert_error('/listen-credit', 409, 'shift_closed', action='play',
                          group_id=self.group_id, station='east', request_id='late',
                          segment_number=2)
        # 查询与成功原号复领保留。
        replay = self.desk.call('/listen-credit', action='play', group_id=self.group_id,
                                station='west', request_id='supp', segment_number=2,
                                authorization=authorization)
        self.assertEqual(replay['receipt'], supplement['receipt'])
        status = self.desk.call('/listen-credit', action='status',
                                group_id=self.group_id, station='west')
        self.assertEqual(status['supplement_receipt'], supplement['receipt'])

    def test_ordinary_play_and_book_unaffected(self):
        # 赞助账独立：普通整版领播、退用和原班册照常。
        heard = self.desk.play('east', self.edition)
        self.assertEqual(heard['audio'], '请看石桥。渡口在下游。请看石桥。')
        self.initial_pair()
        self.desk.link('east', True)
        self.desk.link('west', True)
        book = self.desk.book()
        self.assertEqual(book['status'], 'signed')
        self.assertEqual([play['copy_id'] for play in book['plays']],
                         [heard['play']['copy_id']])
