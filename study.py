"""Shared local deck and spaced practice schedule."""
from __future__ import annotations

import csv
import io
import json
import random
import re
import unicodedata
import zipfile
from functools import lru_cache

import sqlite3
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from playlist import make_book, fetch_netease_playlist, netease_playlist_id, classify_card
import memory_schedule as fsrs

with Path(__file__).with_name("words.tsv").open(encoding="utf-8-sig") as f:
    DECK = list(csv.DictReader(f, delimiter="\t"))
ARCHIVE = Path(__file__).with_name('books.zip')
with zipfile.ZipFile(ARCHIVE) as z:
    BOOKS = {b['id']: b for b in [dict(id='dev', name='开发英语', lang='en', size=len(DECK)),
                                   *json.loads(z.read('catalog.json'))]}
PAGE = 50


@lru_cache(maxsize=3)
def entries(book):
    """Load only the current book and recent previews. Preserve legacy progress keys."""
    if book == 'dev':
        return [dict(c, id=c['word'], number=n, gloss='') for n,c in enumerate(DECK,1)]
    with zipfile.ZipFile(ARCHIVE) as z:
        rows = json.loads(z.read(book+'.json'))
    return [dict(id=book+':'+key, number=n, word=w, ipa=ipa, pos=p, meaning=m, example=ex, gloss=zh)
            for n,(key,w,ipa,p,m,ex,zh) in enumerate(rows,1)]


def validate(book, start, end):
    if not isinstance(book,str) or book not in BOOKS:
        raise ValueError('请选择词书')
    if type(start) != int or type(end) != int or not 1 <= start <= end <= BOOKS[book]['size']:
        raise ValueError('请检查起始和结束序号')


def passes_difficulty(card, thresholds, lang='en'):
    """A word in several exams counts at its lowest known level."""
    lang = card.get('lang') or lang
    cutoff = thresholds.get(lang, 0)
    if not cutoff:
        return True
    rank = card.get('level_rank')
    if rank is None:
        rank = classify_card(dict(card, lang=lang))['level_rank']
    return not rank or rank > cutoff


@lru_cache(maxsize=8)
def skipped_ids(book, cutoff):
    """The built-in books are immutable. Preview and study use the same ids."""
    if not cutoff:
        return frozenset()
    lang = BOOKS[book]['lang']
    thresholds = {lang: cutoff}
    return frozenset(c['id'] for c in entries(book) if not passes_difficulty(c, thresholds, lang))


def preview(book, start, end, query='', offset=0, thresholds=None):
    validate(book,start,end)
    if not isinstance(query,str) or len(query)>64 or type(offset)!=int or not 0<=offset<BOOKS[book]['size']:
        raise ValueError('请检查检索条件')
    term = query.strip().casefold()
    lang = BOOKS[book]['lang']
    rows = entries(book)[start-1:end]
    excluded = skipped_ids(book, (thresholds or {}).get(lang, 0))
    if excluded:
        rows = [c for c in rows if c['id'] not in excluded]
    eligible = len(rows)
    if term:
        rows = [c for c in rows if any(term in c[k].casefold() for k in ('word','ipa','meaning'))]
    page = [dict(c, lang=lang, starred=False, user_tags=[],
                 **classify_card(dict(c, lang=lang))) for c in rows[offset:offset+5]]
    return dict(count=len(rows), items=page, eligible=eligible)


from agent_catalog import LABELS
DEFAULTS = dict(auto=True,motion=True,**dict.fromkeys(LABELS,True))
STUDY_MODES = ('normal', 'spell', 'dictation', 'cloze')
DAILY_GOAL_DEFAULT = 20
DAILY_GOAL_MIN = 1
DAILY_GOAL_MAX = 500


def _norm_answer(value):
    return (unicodedata.normalize('NFKC', (value or '').replace('〜', '').replace('～', ''))
            .strip().casefold())


def _vocab_term(lang, value):
    """Return a stable, book-independent spelling for a vocabulary entry."""
    text = unicodedata.normalize('NFKC', str(value or '')).strip()
    text = ' '.join(text.split())
    if lang != 'ja':
        text = text.casefold()
    return text


def _vocab_key(lang, value):
    language = str(lang or 'en').strip().casefold() or 'en'
    return language + ':' + _vocab_term(language, value)


def answer_correct(card, answer):
    """Compare a typed answer with a card using the shared web/desktop rules."""
    if not isinstance(answer, str):
        return False
    cleaned = answer.strip()
    if not cleaned:
        return False
    word = (card.get('word') or '').strip()
    if not word:
        return False
    if card.get('lang') == 'ja':
        accepted = {_norm_answer(word)}
        reading = (card.get('ipa') or '').strip()
        if reading:
            accepted.add(_norm_answer(reading))
        return _norm_answer(cleaned) in accepted
    return (unicodedata.normalize('NFKC', cleaned).casefold()
            == unicodedata.normalize('NFKC', word).casefold())


def cloze_sentence(card, example=None, match=None):
    """Return the example sentence with the target word blanked, or None."""
    sample = example if example is not None else (card.get('example') or '')
    if not isinstance(sample, str) or not sample:
        return None
    span = match if match is not None else card.get('match')
    if (isinstance(span, (list, tuple)) and len(span) == 2
            and all(type(v) is int for v in span) and 0 <= span[0] < span[1] <= len(sample)):
        return sample[:span[0]] + '______' + sample[span[1]:]
    term = (card.get('word') or '').strip().strip('〜～')
    if not term:
        return None
    if card.get('lang') == 'ja':
        pattern = re.compile(re.escape(term), re.IGNORECASE)
    else:
        pattern = re.compile(r'\b' + re.escape(term) + r'\b', re.IGNORECASE)
    found = pattern.search(sample)
    if not found:
        return None
    return sample[:found.start()] + '______' + sample[found.end():]


def card_examples(item):
    """Normalized example list for a card, keeping the legacy first-example fields."""
    result = []
    raw = item.get('examples')
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict):
                text = entry.get('text')
                if isinstance(text, str) and text.strip():
                    result.append(dict(text=text, match=entry.get('match'), track=entry.get('track')))
    if not result and isinstance(item.get('example'), str) and item['example'].strip():
        result.append(dict(text=item['example'], match=item.get('match'), track=item.get('track')))
    return result[:5]


class Study:
    def __init__(self, file):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(file, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS cards (
          word TEXT PRIMARY KEY, stage INTEGER, due INTEGER, mistakes INTEGER,
          trouble INTEGER, streak INTEGER, version INTEGER, mastered INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS answers (word TEXT, grade TEXT, at INTEGER, day TEXT);
        CREATE TABLE IF NOT EXISTS word_meta (
          word TEXT PRIMARY KEY, starred INTEGER DEFAULT 0, tags TEXT DEFAULT '[]');
        CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, val INTEGER);
        CREATE TABLE IF NOT EXISTS plans (
          book TEXT PRIMARY KEY, first INTEGER, last INTEGER, seed INTEGER);
        CREATE TABLE IF NOT EXISTS active (slot INTEGER PRIMARY KEY, book TEXT);
        CREATE INDEX IF NOT EXISTS history_days ON answers(day,word);
        CREATE TABLE IF NOT EXISTS playlist_books (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, tracks INTEGER NOT NULL,
          fingerprint TEXT NOT NULL UNIQUE, missing TEXT NOT NULL, source_id TEXT);
        CREATE TABLE IF NOT EXISTS playlist_words (
          book INTEGER NOT NULL, word TEXT NOT NULL, rank INTEGER NOT NULL, card TEXT NOT NULL,
          PRIMARY KEY (book, word));
        CREATE INDEX IF NOT EXISTS playlist_words_word ON playlist_words(word);
        CREATE TABLE IF NOT EXISTS vocab_global (
          vocab_key TEXT PRIMARY KEY, lang TEXT NOT NULL, term TEXT NOT NULL,
          first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS vocab_card_map (
          card_id TEXT PRIMARY KEY, vocab_key TEXT NOT NULL, lang TEXT NOT NULL, term TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS vocab_card_map_key ON vocab_card_map(vocab_key);
        """)
        playlist_columns = {row['name'] for row in self.db.execute('PRAGMA table_info(playlist_books)')}
        if 'source_id' not in playlist_columns:
            self.db.execute('ALTER TABLE playlist_books ADD COLUMN source_id TEXT')
        card_columns = {row['name'] for row in self.db.execute('PRAGMA table_info(cards)')}
        if 'mastered' not in card_columns:
            self.db.execute('ALTER TABLE cards ADD COLUMN mastered INTEGER DEFAULT 0')
        self.db.execute('CREATE UNIQUE INDEX IF NOT EXISTS playlist_books_source_id '
                        'ON playlist_books(source_id) WHERE source_id IS NOT NULL')
        self.settings = DEFAULTS.copy()
        self.daily_goal = DAILY_GOAL_DEFAULT
        self.study_mode = 'normal'
        for k, v in self.db.execute("SELECT name,val FROM settings"):
            if k in DEFAULTS:
                self.settings[k] = bool(v)
            elif k == 'daily_goal':
                try:
                    goal = int(v)
                except (TypeError, ValueError):
                    goal = DAILY_GOAL_DEFAULT
                self.daily_goal = goal if DAILY_GOAL_MIN <= goal <= DAILY_GOAL_MAX else DAILY_GOAL_DEFAULT
            elif k == 'study_mode':
                self.study_mode = v if isinstance(v, str) and v in STUDY_MODES else 'normal'

        self.plans = {k:dict(book=k, start=1, end=b['size'], seed=0) for k,b in BOOKS.items()}
        for key,first,last,seed in self.db.execute('SELECT book,first,last,seed FROM plans'):
            if key in BOOKS:
                last = min(last,BOOKS[key]['size'])
                self.plans[key].update(start=min(first,last), end=last, seed=seed)
        row = self.db.execute('SELECT book FROM active WHERE slot=1').fetchone()
        self.revision = self.plan_revision = 0
        row_priority = self.db.execute("SELECT val FROM settings WHERE name='playlist_priority'").fetchone()
        self.priority = row_priority['val'] if row_priority else 0
        row_filter = self.db.execute("SELECT val FROM settings WHERE name='playlist_hide_low'").fetchone()
        legacy_hide = int(bool(row_filter['val'])) if row_filter else 0
        row_ja = self.db.execute("SELECT val FROM settings WHERE name='playlist_skip_below_ja'").fetchone()
        row_en = self.db.execute("SELECT val FROM settings WHERE name='playlist_skip_below_en'").fetchone()
        self.skip_below = {
            'ja': max(0, min(4, int(row_ja['val']))) if row_ja is not None else (2 if legacy_hide else 0),
            'en': max(0, min(3, int(row_en['val']))) if row_en is not None else (2 if legacy_hide else 0),
        }
        self.hide_low_difficulty = bool(self.skip_below['ja'] or self.skip_below['en'])
        self._priority_source = self._playlist_cards(self.priority)
        self._migrate_vocab()
        self._activate(self.plans[row[0] if row and row[0] in BOOKS else 'dev'])
        fsrs.migrate(self.db)

    def _vocab_item_from_id(self, card_id):
        """Recover enough metadata for old answer rows during the one-time migration."""
        if not isinstance(card_id, str) or not card_id:
            return None
        row = self.db.execute('SELECT card FROM playlist_words WHERE word=? LIMIT 1', (card_id,)).fetchone()
        if row:
            try:
                item = json.loads(row['card'])
                if isinstance(item, dict) and item.get('word'):
                    return item
            except (TypeError, ValueError):
                pass
        if ':' in card_id:
            book, term = card_id.split(':', 1)
            if book in BOOKS and term:
                return dict(word=term, lang=BOOKS[book]['lang'])
        return dict(word=card_id, lang='en')

    def _ensure_vocab(self, card_id, item=None, now=None):
        if not isinstance(card_id, str) or not card_id:
            return None
        row = self.db.execute('SELECT vocab_key FROM vocab_card_map WHERE card_id=?', (card_id,)).fetchone()
        if row:
            return row['vocab_key']
        item = item if isinstance(item, dict) else self._vocab_item_from_id(card_id)
        if not item:
            return None
        lang = str(item.get('lang') or BOOKS.get(self.book, {}).get('lang') or 'en').casefold()
        term = _vocab_term(lang, item.get('word') or card_id)
        if not term:
            return None
        key = _vocab_key(lang, term)
        stamp = int(time.time() if now is None else now)
        self.db.execute(
            'INSERT OR IGNORE INTO vocab_card_map(card_id,vocab_key,lang,term) VALUES (?,?,?,?)',
            (card_id, key, lang, term))
        self.db.execute(
            'INSERT OR IGNORE INTO vocab_global(vocab_key,lang,term,first_seen,last_seen) VALUES (?,?,?,?,?)',
            (key, lang, term, stamp, stamp))
        self.db.execute('UPDATE vocab_global SET last_seen=? WHERE vocab_key=?', (stamp, key))
        return key

    def _index_scope(self, *, filter_only=False):
        """Only rebuild the spelling index when the active word range changes."""
        self.priority_cards = {k: c for k, c in self._priority_source.items()
                               if passes_difficulty(c, self.skip_below)}
        excluded = skipped_ids(self.book, self.skip_below[BOOKS[self.book]['lang']])
        self.current = {k: c for k, c in self._range.items() if k not in excluded}
        self._active = self.priority_cards.copy()
        self._active.update((k, v) for k, v in self.current.items() if k not in self.priority_cards)
        # Preserve original book numbers for exports and range selection.
        self._positions = {}
        for group, original in ((self.current, self._range), (self.priority_cards, self._priority_source)):
            if len(group) != len(original):
                self._positions.update((k, (n, len(group))) for n, k in enumerate(group, 1)
                                       if self._active[k] is group[k])
        mapped = dict(self.db.execute('SELECT card_id, vocab_key FROM vocab_card_map'))
        self._active_keys = {k: mapped.get(k) or self._ensure_vocab(k, item)
                             for k, item in self._active.items()}
        primary = self.priority_cards if self.priority else self.current
        self._current_keys = {self._active_keys[k] for k in primary}
        self._scope_keys = set(self._active_keys.values())
        if not filter_only:
            self._playlist_info = None
        self.plan_revision += 1
        self.revision += 1

    def _migrate_vocab(self):
        """Map only previously unseen ids, including imported cards."""
        with self.db:
            for row in self.db.execute("""SELECT c.word FROM
                    (SELECT word FROM cards UNION SELECT word FROM answers) c LEFT JOIN vocab_card_map m
                    ON c.word=m.card_id WHERE m.card_id IS NULL""").fetchall():
                self._ensure_vocab(row['word'])
            for row in self.db.execute("""SELECT w.word,w.card FROM playlist_words w LEFT JOIN vocab_card_map m
                    ON w.word=m.card_id WHERE m.card_id IS NULL""").fetchall():
                try:
                    item = json.loads(row['card'])
                except (TypeError, ValueError):
                    item = None
                self._ensure_vocab(row['word'], item)

    def _global_state(self, key):
        if not key:
            return None
        rows = self.db.execute(
            """SELECT c.stage,c.due,c.mistakes,c.trouble,c.streak,c.mastered
               FROM cards c JOIN vocab_card_map m ON m.card_id=c.word
               WHERE m.vocab_key=?""", (key,)).fetchall()
        if not rows:
            return None
        due = [r['due'] for r in rows if r['due'] is not None]
        return dict(stage=max(int(r['stage'] or 0) for r in rows),
                    due=min(due) if due else 0,
                    mistakes=max(int(r['mistakes'] or 0) for r in rows),
                    trouble=max(int(r['trouble'] or 0) for r in rows),
                    streak=max(int(r['streak'] or 0) for r in rows),
                    mastered=max(int(r['mastered'] or 0) for r in rows))

    def _touch_vocab(self, key, now, state=None):
        if key:
            self.db.execute('UPDATE vocab_global SET last_seen=? WHERE vocab_key=?', (int(now), key))
            # A word learned in one book keeps the same visible SRS state in every book.
            state = state or self._global_state(key)
            if state:
                self.db.execute(
                    """UPDATE cards SET stage=?,due=?,mistakes=?,trouble=?,streak=?,mastered=?
                       WHERE word IN (SELECT card_id FROM vocab_card_map WHERE vocab_key=?)""",
                    (state['stage'], state['due'], state['mistakes'], state['trouble'],
                     state['streak'], state['mastered'], key))

    def _progress(self):
        """Batch shared SRS data for learned words. Versions stay with the original card id."""
        states = {}
        versions = {}
        for row in self.db.execute("""SELECT c.*, m.vocab_key, f.state, f.step, f.difficulty,
                                        f.stability, f.last_review, f.reviews FROM cards c
                                        JOIN vocab_card_map m ON m.card_id=c.word
                                        LEFT JOIN fsrs_memory f ON f.vocab_key=m.vocab_key"""):
            key = row['vocab_key']
            versions[row['word']] = row['version']
            if key not in states:
                states[key] = dict(_memory=fsrs.Memory.read(row),
                                   stage=row['stage'] or 0, due=row['due'], mistakes=row['mistakes'] or 0,
                                   trouble=row['trouble'] or 0, streak=row['streak'] or 0, mastered=row['mastered'] or 0)
                continue
            state = states[key]
            for name in ('stage', 'mistakes', 'trouble', 'streak', 'mastered'):
                state[name] = max(state[name], row[name] or 0)
            if row['due'] is not None and (state['due'] is None or row['due'] < state['due']):
                state['due'] = row['due']
        active_rows = {card: dict(states[key], version=versions.get(card, 0), due=states[key]['due'] or 0)
                       for card, key in self._active_keys.items() if key in states}
        return active_rows, states

    def _vocab_stats(self, now, states=None):
        if states is None:
            _, states = self._progress()
        total = self.db.execute('SELECT count(*) FROM vocab_global').fetchone()[0]
        answers = dict(self.db.execute("""SELECT m.vocab_key, count(*)
                 FROM answers a JOIN vocab_card_map m ON m.card_id=a.word GROUP BY m.vocab_key"""))
        learned = mastered = familiar = review = current_learned = current_mastered = 0
        for key in states.keys() | answers.keys():
            record = states.get(key, {})
            count = answers.get(key, 0)
            is_mastered = bool(record.get('mastered'))
            if not (count or record.get('stage') or is_mastered):
                continue
            learned += 1
            if key in self._current_keys:
                current_learned += 1
                current_mastered += int(is_mastered)
            if is_mastered:
                mastered += 1
            elif record.get('stage', 0) >= 2 or count >= 2:
                familiar += 1
            if not is_mastered and record.get('due') is not None and record['due'] <= now:
                review += 1
        estimate_raw = mastered + familiar * 0.5 + max(0, learned - mastered - familiar) * 0.15
        estimate = max(10, int(round(estimate_raw / 10.0) * 10)) if estimate_raw else 0
        return dict(total=total, learned=learned, mastered=mastered, review=review,
                    estimated=estimate, current=dict(total=len(self._current_keys), learned=current_learned,
                                                     mastered=current_mastered))

    def _activate(self, plan):
        self.book = plan['book']
        self.plans[self.book] = plan
        rows = entries(self.book)[plan['start']-1:plan['end']]
        if plan['seed']:
            random.Random(plan['seed']).shuffle(rows)
        self._range = {c['id']:c for c in rows}
        with self.db:
            self._index_scope()

    def choose(self, book, start, end, shuffle):
        validate(book,start,end)
        if type(shuffle) != bool:
            raise ValueError('请选择学习顺序')
        with self.lock:
            seed = (self.plans[book]['seed'] or random.randrange(1,2**31)) if shuffle else 0
            entries(book)
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO plans VALUES (?,?,?,?)',(book,start,end,seed))
                self.db.execute('INSERT OR REPLACE INTO active VALUES (1,?)',(book,))
                self.db.execute("DELETE FROM settings WHERE name='playlist_priority'")
            self.priority, self._priority_source = 0, {}
            self._activate(dict(book=book, start=start, end=end, seed=seed))

    def configure(self, values):
        if not isinstance(values, dict) or not values:
            raise ValueError('设置为空')
        updates = {}
        for k, v in values.items():
            if k in DEFAULTS:
                if type(v) is not bool:
                    raise ValueError('设置无效')
                updates[k] = int(v)
            elif k == 'daily_goal':
                if type(v) is not int or not DAILY_GOAL_MIN <= v <= DAILY_GOAL_MAX:
                    raise ValueError('每日目标需在 1 到 500 之间')
                updates[k] = v
            elif k == 'study_mode':
                if not isinstance(v, str) or v not in STUDY_MODES:
                    raise ValueError('练习模式无效')
                updates[k] = v
            else:
                raise ValueError('设置无效')
        with self.lock:
            with self.db:
                self.db.executemany("INSERT OR REPLACE INTO settings VALUES (?,?)", updates.items())
            for k, v in updates.items():
                if k in DEFAULTS:
                    self.settings[k] = bool(v)
                elif k == 'daily_goal':
                    self.daily_goal = v
                elif k == 'study_mode':
                    self.study_mode = v

    def import_playlist(self, data, source_id=None):
        name, tracks, fingerprint, cards, missing = make_book(data)
        with self.lock, self.db:
            existing = self.db.execute('SELECT id FROM playlist_books WHERE source_id=?',
                                       (source_id,)).fetchone() if source_id is not None else None
            if existing is None:
                existing = self.db.execute('SELECT id FROM playlist_books WHERE fingerprint=?',
                                           (fingerprint,)).fetchone()
            if existing is None and source_id is not None:
                # Upgrade an older NetEase import that stopped at the former 120-song limit.
                existing = self.db.execute(
                    """SELECT b.id FROM playlist_books b JOIN playlist_words w ON w.book=b.id
                       WHERE b.source_id IS NULL AND b.name=? AND b.tracks=120
                       GROUP BY b.id HAVING count(w.word)=600 LIMIT 1""", (name,)).fetchone()
            if existing:
                book = existing['id']
                self.db.execute(
                    'UPDATE playlist_books SET name=?, tracks=?, fingerprint=?, missing=?, source_id=? WHERE id=?',
                    (name, tracks, fingerprint, json.dumps(missing, ensure_ascii=False), source_id, book))
                self.db.execute('DELETE FROM playlist_words WHERE book=?', (book,))
            else:
                book = self.db.execute(
                    'INSERT INTO playlist_books (name, tracks, fingerprint, missing, source_id) VALUES (?,?,?,?,?)',
                    (name, tracks, fingerprint, json.dumps(missing, ensure_ascii=False), source_id)).lastrowid
            self.db.executemany('INSERT INTO playlist_words VALUES (?,?,?,?)', (
                (book, card['id'], rank, json.dumps(card, ensure_ascii=False))
                for rank, card in enumerate(cards)))
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('playlist_priority',?)", (book,))
            self.priority, self._priority_source = book, self._playlist_cards(book)
            self._index_scope()
        return dict(id=book, name=name, count=len(cards), tracks=tracks, missing=missing)

    def import_netease(self, data):
        if not isinstance(data, dict):
            raise ValueError('网易云导入数据格式不正确')
        url, language = data.get('url'), data.get('language', 'both')
        payload, song_count, missing = fetch_netease_playlist(url, language)
        source_id = netease_playlist_id(url)
        result = self.import_playlist(payload, source_id)
        result.update(source='netease', tracks=song_count, fetched_missing=len(missing))
        return result

    @staticmethod
    def _decode_meta(row):
        if not row:
            return False, []
        try:
            tags = json.loads(row['tags'] or '[]')
        except (TypeError, ValueError):
            tags = []
        if not isinstance(tags, list):
            tags = []
        return bool(row['starred']), [tag for tag in tags if isinstance(tag, str)][:8]

    def _meta(self, word):
        row = self.db.execute('SELECT starred, tags FROM word_meta WHERE word=?', (word,)).fetchone()
        return self._decode_meta(row)

    def _metadata(self):
        return {r['word']: self._decode_meta(r) for r in self.db.execute('SELECT * FROM word_meta')}

    def _save_meta(self, word, starred, tags):
        self.db.execute('INSERT OR REPLACE INTO word_meta (word,starred,tags) VALUES (?,?,?)',
                        (word, int(bool(starred)), json.dumps(tags, ensure_ascii=False)))

    @staticmethod
    def _valid_word(word):
        return isinstance(word, str) and 0 < len(word) <= 320

    def set_starred(self, word, starred):
        if not self._valid_word(word) or type(starred) is not bool:
            raise ValueError('星标参数不正确')
        with self.lock, self.db:
            _, tags = self._meta(word)
            self._save_meta(word, starred, tags)
            self.revision += 1
        return dict(ok=True, word=word, starred=starred)

    def set_user_tags(self, word, tags):
        if not self._valid_word(word) or not isinstance(tags, list):
            raise ValueError('标签格式不正确')
        cleaned = []
        for item in tags:
            if not isinstance(item, str):
                raise ValueError('标签格式不正确')
            tag = item.strip()[:16].strip()
            if not tag or tag in cleaned:
                continue
            cleaned.append(tag)
            if len(cleaned) == 8:
                break
        with self.lock, self.db:
            starred, _ = self._meta(word)
            self._save_meta(word, starred, cleaned)
            self.revision += 1
        return dict(ok=True, word=word, tags=cleaned)

    def _playlist_cards(self, book):
        rows = self.db.execute(
            """SELECT w.card, w.rank, b.name FROM playlist_words w
               JOIN playlist_books b ON b.id=w.book WHERE w.book=? ORDER BY w.rank""", (book,)
        ).fetchall()
        cards = {}
        meta = self._metadata()
        for row in rows:
            raw = json.loads(row['card'])
            card = dict(raw, number=row['rank']+1, book=row['name'],
                        playlist=book, bookSize=len(rows), gloss='')
            # Always refresh tags from the current lexicon so older imports gain complete exam/JLPT badges.
            card.update(classify_card(card))
            starred, tags = meta.get(card['id'], (False, []))
            card.update(starred=starred, user_tags=tags)
            cards[card['id']] = card
        return cards

    def playlist_detail(self, book):
        if type(book) != int or book <= 0:
            raise ValueError('无效词书')
        with self.lock:
            meta = self.db.execute('SELECT name, missing FROM playlist_books WHERE id=?', (book,)).fetchone()
            if not meta:
                raise ValueError('找不到该词书')
            cards = self._playlist_cards(book)
            return dict(name=meta['name'], missing=json.loads(meta['missing']), cards=list(cards.values()))

    def mastered_page(self, page=0):
        if type(page) is not int or page < 0:
            raise ValueError('无效页码')
        with self.lock:
            rows, _ = self._progress()
            meta = self._metadata()
            keys = [key for key, row in rows.items() if row['mastered']]
            max_page = max(0, (len(keys) - 1) // PAGE)
            page = min(page, max_page)
            items = [self._card(self._active[key], rows[key], meta) for key in keys[page*PAGE:(page+1)*PAGE]]
            return dict(count=len(keys), page=page, pageSize=PAGE, items=items)

    def master(self, word, version, now=None):
        now = int(time.time() if now is None else now)
        with self.lock, self.db:
            if (not isinstance(word, str) or type(version) != int
                    or word not in self._active):
                raise ValueError("词书或范围已更改，请刷新")
            row = self.db.execute('SELECT * FROM cards WHERE word=?', (word,)).fetchone()
            if version != (row['version'] if row else 0):
                raise ValueError('这张词卡已在另一处评分，请刷新')
            item = self.priority_cards.get(word) or self.current.get(word)
            key = self._ensure_vocab(word, item, now)
            shared = self._global_state(key) or {}
            stage = max(int(row['stage']) if row else 0, int(shared.get('stage', 0)))
            due = row['due'] if row and row['due'] is not None else shared.get('due', now)
            mistakes = max(int(row['mistakes']) if row else 0, int(shared.get('mistakes', 0)))
            streak = max(int(row['streak']) if row else 0, int(shared.get('streak', 0)))
            self.db.execute(
                """INSERT OR REPLACE INTO cards
                   (word,stage,due,mistakes,trouble,streak,version,mastered)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (word, stage, due, mistakes, 0, streak, version+1, 1))
            self.db.execute('INSERT INTO answers VALUES (?,?,?,?)',
                            (word, 'mastered', now, date.fromtimestamp(now).isoformat()))
            self._touch_vocab(key, now, dict(stage=stage, due=due, mistakes=mistakes,
                                            trouble=0, streak=streak, mastered=1))
            self.revision += 1
        return dict(ok=True, word=word)

    def unmaster(self, word, now=None):
        now = int(time.time() if now is None else now)
        with self.lock, self.db:
            if not isinstance(word, str) or not word:
                raise ValueError('无效词卡')
            row = self.db.execute('SELECT * FROM cards WHERE word=?', (word,)).fetchone()
            item = self.priority_cards.get(word) or self.current.get(word)
            if row:
                key = self._ensure_vocab(word, item, now)
                shared = self._global_state(key) or {}
            else:
                key = self._active_keys.get(word)
                if not key:
                    mapped = self.db.execute(
                        'SELECT vocab_key FROM vocab_card_map WHERE card_id=?', (word,)
                    ).fetchone()
                    key = mapped['vocab_key'] if mapped else None
                shared = self._global_state(key) if key else None
                if not shared:
                    raise ValueError('找不到该词卡')
                key = self._ensure_vocab(word, item, now)
            stage = max(int(row['stage'] or 0) if row else 0, int(shared.get('stage', 0)))
            due = row['due'] if row and row['due'] is not None else shared.get('due', now)
            if due is None or due > now:
                due = now
            mistakes = max(int(row['mistakes'] or 0) if row else 0, int(shared.get('mistakes', 0)))
            trouble = max(int(row['trouble'] or 0) if row else 0, int(shared.get('trouble', 0)))
            streak = max(int(row['streak'] or 0) if row else 0, int(shared.get('streak', 0)))
            if row:
                self.db.execute('UPDATE cards SET mastered=0, due=?, version=? WHERE word=?',
                                (due, row['version']+1, word))
            else:
                self.db.execute(
                    """INSERT INTO cards
                       (word,stage,due,mistakes,trouble,streak,version,mastered)
                       VALUES (?,?,?,?,?,?,1,0)""",
                    (word, stage, due, mistakes, trouble, streak))
            self._touch_vocab(key, now, dict(stage=stage, due=due, mistakes=mistakes,
                                            trouble=trouble, streak=streak, mastered=0))
            self.revision += 1
        return dict(ok=True, word=word)

    def set_priority(self, book):
        if type(book) != int or book < 0:
            raise ValueError('无效词书')
        with self.lock:
            if book and not self.db.execute('SELECT 1 FROM playlist_books WHERE id=?', (book,)).fetchone():
                raise ValueError('找不到该词书')
            if self.priority == book:
                return
            cards = self._playlist_cards(book)
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO settings VALUES ('playlist_priority',?)", (book,))
                self.priority, self._priority_source = book, cards
                self._index_scope()

    def set_playlist_filter(self, hide_low=None, ja=None, en=None):
        if hide_low is not None and type(hide_low) is not bool:
            raise ValueError('无效难度筛选')
        if ja is not None and (type(ja) is not int or not 0 <= ja <= 4):
            raise ValueError('无效的日语难度等级')
        if en is not None and (type(en) is not int or not 0 <= en <= 3):
            raise ValueError('无效的英语难度等级')
        with self.lock, self.db:
            updated = self.skip_below.copy() if hide_low is None else dict.fromkeys(('ja', 'en'), 2 if hide_low else 0)
            if ja is not None:
                updated['ja'] = ja
            if en is not None:
                updated['en'] = en
            if updated == self.skip_below:
                return
            new_ja, new_en = updated['ja'], updated['en']
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('playlist_skip_below_ja',?)", (new_ja,))
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('playlist_skip_below_en',?)", (new_en,))
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('playlist_hide_low',?)", (int(bool(new_ja or new_en)),))
            self.skip_below = {'ja': new_ja, 'en': new_en}
            self.hide_low_difficulty = bool(new_ja or new_en)
            self._index_scope(filter_only=True)

    def delete_playlist(self, book):
        if type(book) != int or book <= 0:
            raise ValueError('无效词书')
        with self.lock, self.db:
            row = self.db.execute('SELECT name FROM playlist_books WHERE id=?', (book,)).fetchone()
            if not row:
                raise ValueError('找不到该词书')
            self.db.execute('DELETE FROM playlist_words WHERE book=?', (book,))
            self.db.execute('DELETE FROM playlist_books WHERE id=?', (book,))
            if self.priority == book:
                self.db.execute("DELETE FROM settings WHERE name='playlist_priority'")
                self.priority, self._priority_source = 0, {}
            self._index_scope()
            return row['name']

    def pronunciation(self, key, mode='word', example_index=0):
        if not isinstance(key, str) or len(key) > 160:
            raise ValueError('无效词卡')
        if mode not in ('word', 'example'):
            raise ValueError('无效发音模式')
        with self.lock:
            item = self.priority_cards.get(key) or self.current.get(key)
            if not item:
                # Allow pronouncing words from an opened playlist detail view even when filtered/inactive.
                row = self.db.execute('SELECT card FROM playlist_words WHERE word=? LIMIT 1', (key,)).fetchone()
                item = json.loads(row['card']) if row else None
            lang = item.get('lang', BOOKS[self.book]['lang']) if item else None
        if not item:
            raise ValueError('找不到该词卡')
        if mode == 'word':
            text = (item.get('ipa') or item['word']).strip('〜～') if lang == 'ja' else item['word']
            return text, lang
        examples = card_examples(item)
        if not examples:
            raise ValueError('该词条没有例句')
        if type(example_index) is not int:
            raise ValueError('无效例句序号')
        if not 0 <= example_index < len(examples):
            example_index = 0
        text = examples[example_index].get('text')
        if not isinstance(text, str) or not text.strip():
            raise ValueError('该词条没有例句')
        return text, lang

    def rate(self, word, version, grade, now=None):
        now = int(time.time() if now is None else now)
        with self.lock, self.db:
            if not isinstance(word, str) or type(version) != int or word not in self._active:
                raise ValueError("词书或范围已更改，请刷新")
            row = self.db.execute("SELECT * FROM cards WHERE word=?", (word,)).fetchone()
            if version != (row['version'] if row else 0):
                raise ValueError('这张词卡已在另一处评分，请刷新')
            item = self.priority_cards.get(word) or self.current.get(word)
            key = self._ensure_vocab(word, item, now)
            shared = self._global_state(key) or {}
            memory = fsrs.Memory.read(self.db.execute(
                'SELECT * FROM fsrs_memory WHERE vocab_key=?', (key,)).fetchone())
            memory, seconds = fsrs.review(memory, grade, now, shared.get('due') or now)
            # Keep the old familiarity counter for vocabulary statistics and
            # rollback. It never determines the next review time.
            previous_stage = int(shared.get('stage', 0))
            stage = (min(6, previous_stage+1) if grade == 'known'
                     else max(0, previous_stage-1) if grade == 'hard' else 0)
            mistakes = max(int(row['mistakes']) if row else 0, int(shared.get('mistakes', 0))) + int(grade == 'again')
            previous_streak = max(int(row['streak']) if row else 0, int(shared.get('streak', 0)))
            streak = previous_streak + 1 if grade == 'known' else 0
            trouble = int(grade == 'again' or (shared.get('trouble', 0) and streak < 2))
            mastered = max(int(row['mastered']) if row else 0, int(shared.get('mastered', 0)))
            self.db.execute(
                """INSERT OR REPLACE INTO cards
                   (word,stage,due,mistakes,trouble,streak,version,mastered)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (word, stage, now+seconds, mistakes, trouble, streak, version+1, mastered))
            logged = self.db.execute("INSERT INTO answers VALUES (?,?,?,?)",
                                     (word, grade, now, date.fromtimestamp(now).isoformat()))
            fsrs.store(self.db, key, memory, logged.lastrowid)
            self._touch_vocab(key, now, dict(stage=stage, due=now+seconds, mistakes=mistakes,
                                            trouble=trouble, streak=streak, mastered=mastered))
            self.revision += 1
            return seconds

    def _card(self, item, record=None, meta=None, now=None):
        r = dict(record) if record else dict(stage=0, due=0, version=0, trouble=0, mistakes=0)
        r.pop('word', None)
        memory = r.pop('_memory', None)
        if now is None:
            now = int(time.time())
        b = BOOKS[self.book]
        card = dict({'book': b['name'], 'lang': b['lang']}, **item, **r, revision=self.revision,
                    plan_revision=self.plan_revision,
                    intervals=fsrs.preview(memory, now))
        if memory:
            card['memory'] = dict(reviews=memory.reviews, lastReview=memory.last_review,
                                  stability=round(memory.stability, 2), difficulty=round(memory.difficulty, 2))
        if card['id'] in self._positions:
            card['studyNumber'], card['studySize'] = self._positions[card['id']]
        if 'level_tags' not in card or card.get('level_tags') == ['JLPT']:
            card.update(classify_card(card))
        if not card.get('examples'):
            examples = card_examples(card)
            if examples:
                card['examples'] = examples
        starred, tags = self._meta(card['id']) if meta is None else meta.get(card['id'], (False, []))
        card.update(starred=starred, user_tags=tags)
        return card

    def still_valid(self, card):
        """A grade in another session keeps unrelated pending words intact."""
        with self.lock:
            if card['plan_revision'] != self.plan_revision:
                return False
            if card['revision'] != self.revision:
                row = self.db.execute('SELECT version FROM cards WHERE word=?',(card['id'],)).fetchone()
                if (row[0] if row else 0) != card['version']:
                    return False
                card['revision'] = self.revision
            return True

    def _next_key(self, rows, now, reserved):
        # Due words first, then new words, respecting playlist and book order.
        due = [k for k, row in rows.items() if not row['mastered'] and row['due'] <= now]
        def order(k):
            return k not in self.priority_cards, rows[k]['due']
        key = min((k for k in due if k not in reserved), key=order, default=None)
        if key is None:
            key = next((k for k in self._active if k not in rows and k not in reserved), None)
        if key is None and reserved:
            # With a single remaining card, its version prevents duplicate grades.
            key = min(due, key=order) if due else next((k for k in self._active if k not in rows), None)
        return key

    def next_card(self, now=None, reserved=()):
        """Popup reads never need book details, charts or global vocabulary totals."""
        now = int(time.time() if now is None else now)
        with self.lock:
            rows, _ = self._progress()
            key = self._next_key(rows, now, reserved)
            return self._card(self._active[key], rows.get(key), now=now) if key else None

    def _playlist_summaries(self):
        # Import, deletion and priority changes all rebuild the scope. A grade
        # never changes the languages or track counts of a playlist.
        if self._playlist_info is None:
            playlists = [dict(row) for row in self.db.execute(
                """SELECT b.id, b.name, b.tracks, b.missing, count(w.word) AS count,
                          group_concat(DISTINCT json_extract(w.card, '$.lang')) AS langs
                   FROM playlist_books b JOIN playlist_words w ON w.book=b.id
                   GROUP BY b.id ORDER BY b.id DESC""")]
            for playlist in playlists:
                playlist['missing'] = json.loads(playlist['missing'])
                playlist['langs'] = sorted(filter(None, (playlist['langs'] or '').split(',')))
            self._playlist_info = playlists
        return [dict(p, missing=list(p['missing']), langs=list(p['langs'])) for p in self._playlist_info]

    def snapshot(self, now=None, review=0, mistake=0, reserved=()):
        now = int(time.time() if now is None else now)
        today = date.fromtimestamp(now)
        with self.lock:
            active = self._active
            all_rows, states = self._progress()
            meta = self._metadata()
            rows = {key: row for key, row in all_rows.items() if not (row['mastered'] or 0)}
            mastered_rows = {key: row for key, row in all_rows.items() if (row['mastered'] or 0)}
            history = dict(self.db.execute("SELECT day, count(distinct word) FROM answers GROUP BY day"))
            streak = 0
            day = today if today.isoformat() in history else today - timedelta(days=1)
            while day.isoformat() in history:
                streak += 1
                day -= timedelta(days=1)
            ranked = sorted(rows, key=lambda key: (rows[key]['due'] > now,
                            key not in self.priority_cards, rows[key]['due']))
            wrong = [key for key in ranked if rows[key]['trouble']]
            pending = sum(rows[key]['due'] <= now for key in ranked)
            next_key = self._next_key(all_rows, now, reserved)
            review = max(0, min(review, (len(ranked)-1)//PAGE))
            mistake = max(0, min(mistake, (len(wrong)-1)//PAGE))
            deck = [self._card(active[k], rows[k], meta, now) for k in ranked[review*PAGE:(review+1)*PAGE]]
            mistakes = [self._card(active[k], rows[k], meta, now) for k in wrong[mistake*PAGE:(mistake+1)*PAGE]]
            books = [dict(b, start=self.plans[k]['start'], end=self.plans[k]['end'],
                          shuffle=bool(self.plans[k]['seed'])) for k, b in BOOKS.items()]
            playlists = self._playlist_summaries()
            mastered_keys = list(mastered_rows)
            mastered_list = [self._card(active[key], mastered_rows[key], meta, now)
                             for key in mastered_keys[:PAGE]]
            heatmap = []
            cursor = today - timedelta(days=83)
            while cursor <= today:
                key = cursor.isoformat()
                heatmap.append(dict(day=key, count=int(history.get(key, 0))))
                cursor += timedelta(days=1)
            forecast_counts = [0] * 7
            for row in rows.values():
                due = row['due']
                if due is None:
                    continue
                offset = (date.fromtimestamp(due) - today).days
                bucket = 0 if offset <= 0 else offset
                if 0 <= bucket < 7:
                    forecast_counts[bucket] += 1
            weekday_names = '一二三四五六日'
            forecast = [dict(
                day=(today + timedelta(days=i)).isoformat(),
                label=('今天' if i == 0 else '明天' if i == 1
                       else '周' + weekday_names[(today + timedelta(days=i)).weekday()]),
                count=forecast_counts[i]) for i in range(7)]
            starred_count = 0
            user_tags = []
            if meta:
                for word in active:
                    if word not in meta:
                        continue
                    starred, tags = meta[word]
                    starred_count += int(starred)
                    for tag in tags:
                        if tag and tag not in user_tags:
                            user_tags.append(tag)
            vocab = self._vocab_stats(now, states)
            return dict(deck=deck, mistakes=mistakes, settings=self.settings.copy(),
                        next=self._card(active[next_key], rows.get(next_key), meta, now) if next_key else None,
                        fsrs=fsrs.summary(states, self._scope_keys),
                        nextDue=min((row['due'] for row in rows.values()), default=None),
                        today=history.get(today.isoformat(),0), streak=streak, pending=pending,
                        learned=len(ranked), total=len(active), trouble=len(wrong), now=now, books=books,
                        active=self.book, revision=self.revision, reviewPage=review, mistakePage=mistake,
                        pageSize=PAGE, playlists=playlists, priority=self.priority,
                        hideLowDifficulty=self.hide_low_difficulty, skipBelow=self.skip_below.copy(),
                        eligible=dict(priority=len(self.priority_cards), builtIn=len(self.current),
                                      fallback=len(active)-len(self.priority_cards)),
                        masteredCount=len(mastered_keys), masteredList=mastered_list,
                        starredCount=starred_count, userTags=user_tags,
                        dailyGoal=self.daily_goal, studyMode=self.study_mode,
                        heatmap=heatmap, forecast=forecast, vocab=vocab)

    def _export_cards(self, scope):
        if not isinstance(scope, str) or not scope:
            raise ValueError('无效导出范围')
        with self.lock:
            active = self._active
            rows, _ = self._progress()
            meta = self._metadata()
            if scope == 'mistakes':
                cards = [self._card(active[k], rows[k], meta) for k in active
                         if k in rows and not (rows[k]['mastered'] or 0) and rows[k]['trouble']]
            elif scope == 'starred':
                cards = [self._card(active[k], rows.get(k), meta) for k in active if k in meta and meta[k][0]]
            elif scope == 'mastered':
                cards = [self._card(active[k], rows[k], meta) for k in active
                         if k in rows and (rows[k]['mastered'] or 0)]
            elif scope == 'all':
                cards = [self._card(active[k], rows.get(k), meta) for k in active]
            elif scope.startswith('playlist:'):
                raw = scope.split(':', 1)[1]
                if not raw.isdigit() or int(raw) <= 0:
                    raise ValueError('无效导出范围')
                book = int(raw)
                if not self.db.execute('SELECT 1 FROM playlist_books WHERE id=?', (book,)).fetchone():
                    raise ValueError('找不到该词书')
                cards = list(self._playlist_cards(book).values())
            else:
                raise ValueError('无效导出范围')
            return cards

    def export(self, scope, fmt):
        if fmt not in ('csv', 'anki', 'md'):
            raise ValueError('无效导出格式')
        cards = self._export_cards(scope)
        header = ['单词', '读音', '词性', '释义', '例句', '标签']

        def row(card):
            exam = [t for t in (card.get('level_tags') or []) if t and t != 'JLPT']
            tags = []
            for tag in exam + list(card.get('user_tags') or []):
                if tag and tag not in tags:
                    tags.append(tag)
            return [str(card.get(k) or '').strip()
                    for k in ('word', 'ipa', 'pos', 'meaning', 'example')] + [' '.join(tags)]

        def clean_cell(value):
            return re.sub(r'\s+', ' ', str(value)).strip()

        if fmt == 'csv':
            out = io.StringIO(newline='')
            writer = csv.writer(out)
            writer.writerow(header)
            for card in cards:
                writer.writerow([clean_cell(cell) for cell in row(card)])
            return ('\ufeff' + out.getvalue()).encode('utf-8')
        if fmt == 'anki':
            lines = ['\t'.join(clean_cell(cell) for cell in row(card)) for card in cards]
            return ('\n'.join(lines) + ('\n' if lines else '')).encode('utf-8')

        def md_escape(cell):
            return clean_cell(cell).replace('|', '\\|')

        lines = ['| ' + ' | '.join(header) + ' |',
                 '| ' + ' | '.join(['---'] * len(header)) + ' |']
        lines.extend('| ' + ' | '.join(md_escape(cell) for cell in row(card)) + ' |'
                     for card in cards)
        return ('\n'.join(lines) + '\n').encode('utf-8')
