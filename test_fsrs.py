"""FSRS integration regressions using disposable SQLite databases."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fsrs import Card, Rating, Scheduler
from study import Study, DECK
from bridge import Bridge

DAY = 86400
START = 1750000000


def reference(history):
    scheduler = Scheduler(desired_retention=.9, learning_steps=(timedelta(minutes=10),),
                          relearning_steps=(timedelta(minutes=10),), enable_fuzzing=False)
    card = Card(card_id=1)
    for at, rating in history:
        card, _ = scheduler.review_card(card, rating, datetime.fromtimestamp(at, timezone.utc))
    return card


class FsrsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'study.sqlite'
        self.s = Study(self.path)
        self.addCleanup(lambda: self.s.db.close())

    def restart(self):
        self.s.db.close()
        self.s = Study(self.path)
        return self.s

    def test_replay_by_timestamp_and_global_word_preserves_all_old_columns(self):
        s = self.s
        s.choose('cet4', 2, 2, False)
        s.choose('cet6', 1, 1, False)
        other = DECK[0]['word']
        seen = START + 3*DAY
        with s.db:
            s.db.execute("DROP TABLE fsrs_memory")
            s.db.executemany("INSERT INTO cards VALUES (?,?,?,?,?,?,?,?)", [
                ('cet6:abandon', 2, seen, 1, 0, 2, 4, 0),
                ('cet4:abandon', 2, seen, 1, 0, 2, 3, 0),
                (other, 0, START, 0, 0, 0, 1, 1)])
            s.db.executemany("INSERT INTO answers VALUES (?,?,?,?)", [
                ('cet6:abandon','known',START+DAY,'2025-06-16'),
                (other,'mastered',START,'2025-06-15'),
                ('cet4:abandon','again',START,'2025-06-15'),
                ('cet6:abandon','hard',START,'2025-06-15')])
        def original():
            return [[tuple(r) for r in self.s.db.execute('SELECT rowid,* FROM '+table+' ORDER BY rowid')]
                    for table in ('answers','cards','vocab_card_map','vocab_global','plans','settings')]
        before = original()
        s = self.restart()
        self.assertEqual(before, original())
        expected = reference([(START, Rating.Again), (START, Rating.Hard), (START+DAY, Rating.Good)])
        self.assertIsNone(s.next_card(seen-1))
        self.assertEqual(s.snapshot(START)['nextDue'], seen)
        card = s.next_card(seen)
        self.assertEqual(card['memory']['reviews'], 3)
        self.assertEqual(card['memory']['stability'], round(expected.stability, 2))
        self.assertEqual(card['memory']['difficulty'], round(expected.difficulty, 2))
        self.assertEqual(s.snapshot(seen)['fsrs']['words'], 1)
        self.assertEqual(s.snapshot(seen)['fsrs']['ratings'], 3)
        self.assertEqual(s.snapshot(seen)['vocab']['mastered'], 1)
        with patch('memory_schedule.review', side_effect=AssertionError('history replayed twice')):
            s = self.restart()
        self.assertEqual(before, original())
        predicted = reference([(START, Rating.Again), (START, Rating.Hard),
                               (START+DAY, Rating.Good), (seen, Rating.Good)])
        delay = s.rate(card['id'],card['version'],'known',seen)
        self.assertEqual(delay, int(predicted.due.timestamp())-seen)
        self.assertEqual(delay, card['intervals'][2])
        s.choose('cet4',2,2,False)
        later = self.restart().snapshot(seen)
        self.assertEqual(later['nextDue'], seen+delay)
        self.assertEqual(later['deck'][0]['memory']['reviews'],4)
        self.assertEqual(later['fsrs']['ratings'],4)

    def test_previews_match_official_scheduler_and_actual_writes(self):
        s = self.s
        s.choose('dev',1,1,False)
        history = []
        source = [('known',Rating.Good),('again',Rating.Again),('hard',Rating.Hard),
                  ('known',Rating.Good),('known',Rating.Good),('known',Rating.Good)]
        now = START
        for i,(action,rating) in enumerate(source):
            if i in (1,4):
                now += 3*DAY + 2700
            card = s.next_card(now)
            expected = [int(reference(history+[(now, r)]).due.timestamp())-now
                        for r in (Rating.Again, Rating.Hard, Rating.Good)]
            self.assertEqual(card['intervals'], expected)
            self.assertEqual(card, s.snapshot(now)['next'])
            self.assertEqual(s.snapshot(now)['fsrs']['ratings'], i)
            actual = s.rate(card['id'],card['version'],action,now)
            history.append((now,rating))
            self.assertEqual(actual, expected[int(rating)-1])
            self.assertEqual(s.snapshot(now)['nextDue'],now+actual)
            self.assertIsNone(s.next_card(now+actual-1))
            now += actual
        self.assertEqual(self.restart().next_card(now)['memory']['reviews'], len(source))

    def test_time_between_answers_changes_next_interval(self):
        s = self.s
        ids = [c['word'] for c in DECK[:2]]
        for key in ids:
            s.rate(key,0,'known',START)
        quick = s.rate(ids[0],1,'known',START+DAY)
        late = s.rate(ids[1],1,'known',START+9*DAY)
        self.assertGreater(late,quick)
        self.assertNotEqual(quick, DAY)

    def test_master_unmaster_and_rollback_to_legacy_binary(self):
        s = self.s
        s.choose('dev',1,1,False)
        c = s.next_card(START)
        s.rate(c['id'],0,'known',START)
        s.master(c['id'],1,START+1)
        s = self.restart()
        self.assertIsNone(s.next_card(START+100*DAY))
        self.assertEqual(s.snapshot(START)['fsrs']['ratings'],1)
        self.assertEqual(sum(s.snapshot(START)['fsrs']['stability']),0)
        s.unmaster(c['id'],START+2)
        self.assertEqual(s.next_card(START+2)['memory']['reviews'],1)
        # An older executable adds a rating without knowing about the FSRS table.
        with s.db:
            s.db.execute("INSERT INTO answers VALUES (?,'hard',?,'2025-06-16')",(c['id'],START+DAY))
            s.db.execute("UPDATE cards SET due=? WHERE word=?",(START+2*DAY,c['id']))
        s = self.restart()
        state = s.snapshot(START+2*DAY)
        self.assertEqual(state['nextDue'], START+2*DAY)
        self.assertEqual(state['next']['memory']['reviews'],2)
        self.assertEqual(s.db.execute('SELECT count(*) FROM answers').fetchone()[0],3)

    def test_failed_write_and_stale_grade_do_not_advance_model(self):
        s = self.s
        app = Bridge(s,'http://127.0.0.1',popup_owner=False)
        c = s.next_card()
        args = dict(word=c['id'],version=c['version'],grade='known')
        with patch('memory_schedule.store',side_effect=sqlite3.OperationalError('test')):
            with self.assertRaises(sqlite3.OperationalError):
                app.apply('/rate',args)
        self.assertEqual(s.next_card()['id'],c['id'])
        self.assertEqual(s.snapshot()['today'],0)
        self.assertEqual(s.snapshot()['fsrs']['ratings'],0)
        self.assertEqual(app.apply('/rate',args)['seconds'],c['intervals'][2])
        with self.assertRaises(ValueError):
            app.apply('/rate',args)
        self.assertEqual(s.snapshot()['fsrs']['ratings'],1)
        self.assertEqual(s.db.execute('SELECT count(*) FROM answers').fetchone()[0],1)

    def test_saved_stage_without_review_log_keeps_due_and_has_no_invented_answers(self):
        s = self.s
        k = s.next_card(START)['id']
        with s.db:
            s.db.execute('INSERT INTO cards VALUES (?,?,?,0,0,2,2,0)',(k,3,START+DAY))
        s = self.restart()
        self.assertEqual(s.snapshot(START)['nextDue'], START+DAY)
        self.assertEqual(s.snapshot(START)['fsrs']['ratings'],0)
        c = s.next_card(START+DAY)
        self.assertEqual(c['memory']['stability'],7)
        self.assertEqual(c['memory']['reviews'],0)
        self.assertGreater(s.rate(k,2,'known',START+DAY),DAY)
        self.assertEqual(s.db.execute('SELECT count(*) FROM answers').fetchone()[0],1)
