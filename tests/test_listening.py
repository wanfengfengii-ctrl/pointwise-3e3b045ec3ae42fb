from app.demo import pieces_for
from tests.fixture import DeskTests


class ListeningTests(DeskTests):
    def test_installed_edition_plays(self):
        edition = self.desk.publish()
        pieces = pieces_for(edition, self.desk.sample['audio'])
        first = self.desk.install('east', edition, pieces=pieces[1:])
        self.assertEqual(first['missing'], [1])
        arrived = self.desk.install('east', edition, pieces=[pieces[0], pieces[1]])
        self.assertEqual(arrived['status'], 'confirmed')
        played = self.desk.play('east', edition)
        self.assertEqual(played['status'], 'played')
        self.assertEqual(played['play']['segments'], edition['segments'])
        self.assertEqual(self.desk.events('east')['plays'], [played['play']])
        self.evidence('v3', {'arrival_numbers': [2, 1, 2]}, 2000, arrived['audition']['duration_ms'],
                      ['east:bridge-mandarin-1', 1, '石桥建于清末。河湾原有渡口。'],
                      [played['play']['copy_id'], played['play']['sequence'], played['audio']],
                      ['app/install/copies.py', 'app/install/auditions.py', 'app/player/playback.py'],
                      '按正式段号先放石桥后放渡口，本站首场记一号')

    def test_station_source(self):
        edition = self.desk.publish()
        east = self.desk.install('east', edition, install_id='east-main')['copy']
        west = self.desk.install('west', edition, install_id='west-main')['copy']
        self.desk.link('west', False)
        for station, copy in (('east', east), ('west', west)):
            played = self.desk.play(station, edition)['play']
            self.assertEqual((played['station'], played['copy_id'], played['sequence']),
                             (station, copy['copy_id'], 1))
            self.assertEqual(self.desk.events(station)['plays'], [played])

    def test_missing_segment_cannot_play(self):
        edition = self.desk.publish()
        pieces = pieces_for(edition, self.desk.sample['audio'])
        installed = self.desk.install('east', edition, pieces=pieces[:1])
        self.assertEqual(installed['status'], 'waiting_segments')
        self.assertNotIn('copy', installed)
        played = self.desk.play('east', edition)
        self.assertEqual(played['reason'], 'no_playable_copy')
        self.evidence('v4', {'arrival_numbers': [1]}, [2], installed['missing'],
                      ['unavailable', 0], [played['status'], len(self.desk.events('east')['plays'])],
                      ['app/install/checks.py', 'app/install/copies.py', 'app/player/playback.py'],
                      '正式清单有两件，只有第一件时不能形成实播')

    def test_mixed_revision(self):
        edition = self.desk.publish()
        original = pieces_for(edition, self.desk.sample['audio'])
        mixed = [original[0], {**original[1], 'revision_id': 'bridge-mandarin-2'}]
        self.desk.install('west', edition)
        arguments = {'station': 'east', 'edition_id': edition['edition_id'], 'install_id': 'east-mixed'}
        self.assert_error('/install', 422, 'mixed_revision', **arguments, pieces=mixed)
        wrong_source = [original[0], {**original[1], 'source': 'different-ferry'}]
        self.assert_error('/install', 422, 'mixed_revision', **arguments, pieces=wrong_source)
        self.assertEqual(self.desk.play('east', edition)['status'], 'unavailable')
        self.assertEqual(self.desk.events('east')['plays'], [])
        self.assertEqual(self.desk.play('west', edition)['play']['station'], 'west')

    def test_audition_failed(self):
        edition = self.desk.publish()
        original = pieces_for(edition, self.desk.sample['audio'])
        failed = self.desk.install('east', edition, pieces=[original[0], {**original[1], 'audio': None}])
        self.assertEqual((failed['status'], failed['error'], failed['number']),
                         ('audition_failed', 'unreadable_piece', 2))
        self.assertNotIn('copy', failed)
        self.assertEqual(self.desk.play('east', edition)['status'], 'unavailable')
        self.assertEqual(self.desk.events('east')['plays'], [])
        fixed = self.desk.install('east', edition, pieces=original[1:])
        self.assertEqual(fixed['status'], 'confirmed')
        self.assertEqual(self.desk.play('east', edition)['play']['sequence'], 1)
