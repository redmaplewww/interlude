"""FSRS-6 scheduling for one global word across every copy of that word."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import NamedTuple

from fsrs import Card, Rating, Scheduler, State

RATINGS = {'again': Rating.Again, 'hard': Rating.Hard, 'known': Rating.Good}
STEP = (timedelta(minutes=10),)
SCHEDULER = Scheduler(desired_retention=.90, learning_steps=STEP, relearning_steps=STEP,
                      enable_fuzzing=False)
DAY = 86400


class Memory(NamedTuple):
    state: int
    step: int | None
    stability: float
    difficulty: float
    last_review: int
    reviews: int

    @classmethod
    def read(cls, row):
        if row is None or row['state'] is None:
            return None
        return cls(*(row[name] for name in cls._fields))


def utc(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc)


def to_card(memory, due):
    # The persisted identity is vocab_key. The library's temporary card ID is
    # never used to join histories. Avoid its clock-based ID and 1 ms sleep.
    if memory is None:
        return Card(card_id=0, due=utc(due))
    return Card(card_id=0, state=State(memory.state), step=memory.step,
                stability=memory.stability, difficulty=memory.difficulty,
                last_review=utc(memory.last_review), due=utc(due))


def review(memory, grade, stamp, due=0):
    if not isinstance(grade, str) or grade not in RATINGS:
        raise ValueError('无效评分')
    when = utc(stamp)
    outcome, _ = SCHEDULER.review_card(to_card(memory, due), RATINGS[grade], when)
    updated = Memory(int(outcome.state), outcome.step, outcome.stability, outcome.difficulty,
                     stamp, memory.reviews + 1 if memory else 1)
    return updated, int((outcome.due - when).total_seconds())


@lru_cache(maxsize=2048)
def _intervals(memory, now):
    return tuple(review(memory, grade, now)[1] for grade in RATINGS)


def preview(memory, now):
    # All unseen cards share one preview. For a learned word, FSRS-6 uses
    # elapsed whole days, never calendar boundaries, for the prediction.
    at = 0 if memory is None else memory.last_review + max(0, (now-memory.last_review)//DAY)*DAY
    return list(_intervals(memory, at))


def store(db, key, memory, answer_id):
    db.execute("""INSERT OR REPLACE INTO fsrs_memory
                  (vocab_key,state,step,stability,difficulty,last_review,reviews,last_answer)
                  VALUES (?,?,?,?,?,?,?,?)""", (key, *memory, answer_id))


def migrate(db):
    """Replay in real order, without ever rewriting an existing deadline or answer.

    The high-water mark and count also catch ratings entered with an older
    executable after rollback. Only affected words need replay on startup.
    """
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS fsrs_memory (
            vocab_key TEXT PRIMARY KEY, state INTEGER NOT NULL, step INTEGER,
            stability REAL NOT NULL, difficulty REAL NOT NULL, last_review INTEGER NOT NULL,
            reviews INTEGER NOT NULL, last_answer INTEGER NOT NULL)""")
        records = db.execute("""WITH rated AS (
            SELECT m.vocab_key AS k, a.rowid AS n, a.at AS stamp, a.grade AS grade
            FROM answers a JOIN vocab_card_map m ON m.card_id=a.word
            WHERE a.grade IN ('again','hard','known')
        ), changed AS (
            SELECT k FROM rated LEFT JOIN fsrs_memory f ON f.vocab_key=k
            GROUP BY k HAVING count(*)<>coalesce(f.reviews,0) OR max(n)<>coalesce(f.last_answer,0)
        )
        SELECT k,n,stamp,grade FROM rated JOIN changed USING(k) ORDER BY k,stamp,n""")
        previous = None
        memory = None
        last = 0
        for key, rowid, stamp, grade in records:
            if key != previous:
                if previous is not None:
                    store(db, previous, memory, last)
                previous, memory, last = key, None, 0
            memory, _ = review(memory, grade, int(stamp))
            last = max(last, rowid)
        if previous is not None:
            store(db, previous, memory, last)

        # Very old installations may have an interval and stage but no answers.
        # Seed their former interval without inventing any rating or altering due.
        legacy_days = (1, 3, 7, 14, 30, 60)
        for key, stage, due in db.execute("""SELECT m.vocab_key,max(c.stage),min(c.due)
            FROM cards c JOIN vocab_card_map m ON m.card_id=c.word
            LEFT JOIN fsrs_memory f ON f.vocab_key=m.vocab_key
            WHERE f.vocab_key IS NULL AND c.stage>0 AND c.due>0 GROUP BY m.vocab_key"""):
            days = legacy_days[min(stage, len(legacy_days))-1]
            store(db, key, Memory(int(State.Review), None, float(days), 5., due-days*DAY, 0), 0)


def summary(states, active_keys):
    """Only count shared words once, even with two active editions of a book."""
    bins = [0] * 5
    words = ratings = 0
    for key, record in states.items():
        memory = record.get('_memory')
        if not memory or not memory.reviews:
            continue
        words += 1
        ratings += memory.reviews
        if key in active_keys and not record['mastered']:
            bins[sum(memory.stability >= cut for cut in (1, 3, 7, 30))] += 1
    return dict(model='FSRS 6', retention=round(SCHEDULER.desired_retention*100),
                words=words, ratings=ratings, stability=bins)
