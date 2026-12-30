"""Domain micro-tutor persistence, card selection and FSRS-6 scheduling."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path

from memory_schedule import Memory, preview, review
from topic_spec import PackValidationError, lint_topic_pack, public_report

LOG = logging.getLogger(__name__)
DEFAULT_DOMAIN = 'agent-dev'
DEFAULT_MODULE_FILTER = 'all'
DEFAULT_DAILY_GOAL = 5
MIN_DAILY_GOAL = 1
MAX_DAILY_GOAL = 50
GRADES = ('again', 'hard', 'known')
STATUS_FILTERS = ('all', 'unseen', 'learning', 'due', 'weak', 'starred', 'noted', 'mastered')
HEATMAP_DAYS = 84
FORECAST_DAYS = 7
PASS_LINE = 80


def format_interval(seconds: int | float) -> str:
    """Human readable FSRS interval shared by the popup and the web page."""
    sec = max(0, float(seconds or 0))
    if sec < 3600:
        return f'{max(1, round(sec / 60))}分钟'
    if sec < 86400:
        return f'{max(1, round(sec / 3600))}小时'
    return f'{max(1, round(sec / 86400))}天'


def _require_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'知识包字段缺失：{label}')


def _validate_quiz(quiz, label):
    if not isinstance(quiz, dict):
        raise ValueError(f'知识包字段缺失：{label}')
    _require_text(quiz.get('stem'), f'{label}.stem')
    options = quiz.get('options')
    if not isinstance(options, list) or not 2 <= len(options) <= 4:
        raise ValueError(f'选项数量不正确：{label}')
    keys = []
    for idx, item in enumerate(options):
        if not isinstance(item, dict):
            raise ValueError(f'选项格式不正确：{label}[{idx}]')
        _require_text(item.get('key'), f'{label}.options[{idx}].key')
        _require_text(item.get('text'), f'{label}.options[{idx}].text')
        key = item['key'].strip()
        if key in keys:
            raise ValueError(f'选项键重复：{label}')
        keys.append(key)
    answer = quiz.get('answer')
    _require_text(answer, f'{label}.answer')
    if answer.strip() not in keys:
        raise ValueError(f'答案不在选项中：{label}')
    _require_text(quiz.get('explain'), f'{label}.explain')


def _validate_domain(raw):
    if not isinstance(raw, dict):
        raise ValueError('学习方向格式不正确')
    _require_text(raw.get('id'), 'domain.id')
    _require_text(raw.get('name'), 'domain.name')
    domain_id = raw['id'].strip()
    modules = raw.get('modules')
    cards = raw.get('cards')
    if not isinstance(modules, list) or not modules:
        raise ValueError('学习方向缺少模块：' + domain_id)
    if not isinstance(cards, list) or not cards:
        raise ValueError('学习方向缺少卡片：' + domain_id)

    clean_modules = []
    module_ids = set()
    for idx, module in enumerate(modules):
        if not isinstance(module, dict):
            raise ValueError('模块格式不正确')
        _require_text(module.get('id'), 'module.id')
        _require_text(module.get('name'), 'module.name')
        mid = module['id'].strip()
        if mid in module_ids:
            raise ValueError('模块编号重复：' + mid)
        module_ids.add(mid)
        order = module.get('order', idx + 1)
        if type(order) is not int:
            raise ValueError('模块顺序不正确：' + mid)
        short_name = module.get('short_name') or module['name']
        summary = module.get('summary') or ''
        if not isinstance(short_name, str) or not isinstance(summary, str):
            raise ValueError('模块说明格式不正确：' + mid)
        clean = copy.deepcopy(module)
        clean.update(id=mid, name=module['name'].strip(), order=order,
                     short_name=short_name, summary=summary)
        clean_modules.append(clean)
    clean_modules.sort(key=lambda m: (m['order'], m['id']))
    module_ids = {m['id'] for m in clean_modules}

    clean_cards = []
    card_ids = set()
    for card in cards:
        if not isinstance(card, dict):
            raise ValueError('卡片格式不正确')
        for field in ('id', 'domain', 'module_id', 'code', 'title', 'summary', 'gotcha'):
            _require_text(card.get(field), f'card.{field}')
        cid = card['id'].strip()
        if cid in card_ids:
            raise ValueError('卡片编号重复：' + cid)
        card_ids.add(cid)
        if card['domain'].strip() != domain_id:
            raise ValueError('卡片不属于当前学习方向：' + cid)
        if card['module_id'].strip() not in module_ids:
            raise ValueError('卡片所属模块不存在：' + cid)
        if type(card.get('order')) is not int:
            raise ValueError('卡片顺序不正确：' + cid)
        keywords = card.get('keywords')
        if not isinstance(keywords, list):
            raise ValueError('关键词格式不正确：' + cid)
        for idx, kw in enumerate(keywords):
            if not isinstance(kw, dict):
                raise ValueError(f'关键词格式不正确：{cid}[{idx}]')
            _require_text(kw.get('term'), f'{cid}.keywords[{idx}].term')
            _require_text(kw.get('def'), f'{cid}.keywords[{idx}].def')
        _validate_quiz(card.get('quiz_a'), f'{cid}.quiz_a')
        _validate_quiz(card.get('quiz_b'), f'{cid}.quiz_b')
        example = card.get('example')
        if example is None:
            example = {'bad': '', 'good': ''}
        if not isinstance(example, dict):
            raise ValueError('卡片示例格式不正确：' + cid)
        example_bad = example.get('bad', '')
        example_good = example.get('good', '')
        if not isinstance(example_bad, str) or not isinstance(example_good, str):
            raise ValueError('卡片示例格式不正确：' + cid)
        related_ids = card.get('related_ids')
        if related_ids is None:
            related_ids = []
        if not isinstance(related_ids, list):
            raise ValueError('卡片关联格式不正确：' + cid)
        clean_related = []
        for idx, rid in enumerate(related_ids):
            if not isinstance(rid, str) or not rid.strip():
                raise ValueError(f'卡片关联格式不正确：{cid}[{idx}]')
            clean_related.append(rid.strip())
        clean = copy.deepcopy(card)
        clean.update(id=cid, domain=domain_id, module_id=card['module_id'].strip(),
                     code=card['code'].strip(),
                     example={'bad': example_bad, 'good': example_good},
                     related_ids=clean_related)
        clean_cards.append(clean)
    clean_cards.sort(key=lambda c: (c['order'], c['id']))

    tagline = raw.get('tagline') or ''
    if not isinstance(tagline, str):
        raise ValueError('方向简介格式不正确')
    sources = raw.get('sources') or []
    if not isinstance(sources, list):
        raise ValueError('方向来源格式不正确')
    clean = copy.deepcopy(raw)
    clean.update(id=domain_id, name=raw['name'].strip(), tagline=tagline,
                 sources=copy.deepcopy(sources), modules=clean_modules, cards=clean_cards)
    return clean


def validate_pack(raw):
    """Validate a built-in/extension topic pack and return normalized domains."""
    if isinstance(raw, list):
        domains = raw
    elif isinstance(raw, dict) and 'domains' in raw:
        domains = raw['domains']
    elif isinstance(raw, dict):
        domains = [raw]
    else:
        raise ValueError('知识包格式不正确')
    if not isinstance(domains, list) or not domains:
        raise ValueError('知识包缺少学习方向')
    return [_validate_domain(item) for item in domains]


def _merge_domain(existing, incoming):
    """Merge an extension domain into a loaded domain by module/card id."""
    merged = copy.deepcopy(existing)
    merged['name'] = incoming.get('name') or existing['name']
    merged['tagline'] = incoming.get('tagline') or existing.get('tagline', '')
    if incoming.get('sources'):
        merged['sources'] = copy.deepcopy(incoming['sources'])
    modules = OrderedDict((m['id'], copy.deepcopy(m)) for m in existing['modules'])
    for module in incoming['modules']:
        modules[module['id']] = copy.deepcopy(module)
    cards = OrderedDict((c['id'], copy.deepcopy(c)) for c in existing['cards'])
    for card in incoming['cards']:
        cards[card['id']] = copy.deepcopy(card)
    merged['modules'] = sorted(modules.values(), key=lambda m: (m['order'], m['id']))
    merged['cards'] = sorted(cards.values(), key=lambda c: (c['order'], c['id']))
    return merged


def _inline_text(value):
    return re.sub(r'\s+', ' ', str(value if value is not None else '')).strip()


def _split_trailing_attrs(text):
    """Split optional trailing ``[id: slug | 简称: 短名]`` annotation."""
    raw = (text or '').strip()
    match = re.match(r'^(.*?)\s*\[\s*([^\]]+)\]\s*$', raw)
    if not match:
        return raw, {}
    main = match.group(1).strip()
    inner = match.group(2).strip()
    attrs = {}
    for part in re.split(r'[|｜]', inner):
        pair = re.match(r'^\s*([A-Za-z_\u4e00-\u9fff]+)\s*[:：]\s*(.+?)\s*$', part)
        if not pair:
            return raw, {}
        key = pair.group(1).strip().lower()
        value = pair.group(2).strip()
        if key == 'id':
            attrs['id'] = value
        elif key in ('简称', '短名', 'short', 'short_name', 'shortname'):
            attrs['short_name'] = value
    return main, attrs


def _auto_module_short_name(name):
    for sep in ('·', '・'):
        if sep in name:
            tail = name.split(sep, 1)[1].strip()
            if tail:
                return tail[:8]
    return name


def _parse_keywords_md(value):
    result = []
    for part in re.split(r'[；;]', value or ''):
        part = part.strip()
        if not part:
            continue
        if '：' in part:
            term, definition = part.split('：', 1)
        elif ':' in part:
            term, definition = part.split(':', 1)
        else:
            term, definition = part, ''
        term = term.strip()
        definition = definition.strip() or term
        if term:
            result.append({'term': term, 'def': definition})
    return result


def _parse_inline_options(text):
    options = []
    pattern = re.compile(
        r'(?:^|[\s;；])([A-Da-d])\s*[.．、:：)）]\s*(.*?)'
        r'(?=(?:[\s;；]+[A-Da-d]\s*[.．、:：)）])|$)')
    for match in pattern.finditer(text or ''):
        key = match.group(1).strip().upper()
        val = match.group(2).strip()
        if key and val and not any(o['key'] == key for o in options):
            options.append({'key': key, 'text': val})
    return options


def _parse_markdown_pack(raw_text):
    """Parse a structured Markdown topic pack into validated domains."""
    text = str(raw_text or '').replace('\r\n', '\n').replace('\r', '\n')
    domain_name = ''
    domain_tagline = ''
    explicit_domain_id = None
    modules = []
    current_module = None
    current_card = None
    current_quiz = None
    quote_re = re.compile(r'^>\s*(.*)$')

    def ensure_module(name, explicit_id=None, explicit_short=None):
        nonlocal current_module
        for module in modules:
            if module['name'] == name:
                current_module = module
                return module
        module = {
            'id': (explicit_id or f'm{len(modules) + 1}').strip(), 'name': name,
            'order': len(modules) + 1,
            'short_name': (explicit_short or _auto_module_short_name(name)).strip(),
            'summary': '', 'cards': [],
        }
        modules.append(module)
        current_module = module
        return module

    def finalize_quiz():
        nonlocal current_quiz
        if current_quiz is None or current_card is None:
            current_quiz = None
            return
        quiz_state = current_quiz
        stem = _inline_text(' '.join(quiz_state['stem']))
        explain = _inline_text(' '.join(quiz_state['explain']))
        options = [{'key': item['key'], 'text': _inline_text(item['text'])}
                   for item in quiz_state['options']]
        answer = str(quiz_state['answer'] or '').strip()
        if answer:
            match = re.match(r'^(?:选\s*)?([A-Da-d])(?:\s|$|[.．、:：)）])', answer)
            if match:
                answer = match.group(1).upper()
            else:
                target = _inline_text(answer)
                hit = next((o['key'] for o in options
                            if o['text'] == target or target in o['text']), '')
                if hit:
                    answer = hit
        quiz = {'stem': stem, 'options': options, 'answer': answer, 'explain': explain}
        current_card['quiz_a' if quiz_state['variant'] == 'A' else 'quiz_b'] = quiz
        current_quiz = None

    def start_quiz(variant, rest):
        nonlocal current_quiz
        finalize_quiz()
        rest = rest.strip()
        rest = re.sub(r'^题干\s*[:：]\s*', '', rest)
        current_quiz = {
            'variant': variant, 'stem': [rest] if rest else [],
            'options': [], 'answer': '', 'explain': [],
        }

    def add_option(text):
        if current_quiz is None:
            return False
        match = re.match(r'^(?:选项\s*)?([A-Da-d])\s*[.．、:：)）]\s*(.+)$', text)
        if not match:
            return False
        key = match.group(1).upper()
        val = match.group(2).strip()
        if not any(o['key'] == key for o in current_quiz['options']):
            current_quiz['options'].append({'key': key, 'text': val})
        return True

    for raw_line in text.split('\n'):
        stripped = raw_line.strip()
        if not stripped:
            continue
        heading = re.match(r'^(#{1,3})\s+(.*)$', stripped)
        if heading:
            level = len(heading.group(1))
            content = heading.group(2).strip()
            if level == 1:
                finalize_quiz()
                current_card = None
                current_module = None
                domain_raw = re.sub(r'^方向\s*[:：]\s*', '', content).strip()
                main, attrs = _split_trailing_attrs(domain_raw)
                domain_name = main.strip()
                explicit_domain_id = attrs.get('id') or None
            elif level == 2:
                finalize_quiz()
                current_card = None
                module_raw = re.sub(r'^模块\s*[:：]\s*', '', content).strip()
                main, attrs = _split_trailing_attrs(module_raw)
                module_name = main.strip() or f'模块{len(modules) + 1}'
                ensure_module(module_name, attrs.get('id'), attrs.get('short_name'))
            else:
                finalize_quiz()
                title_raw = re.sub(r'^(?:卡片|标题)\s*[:：]\s*', '', content).strip()
                main, attrs = _split_trailing_attrs(title_raw)
                title = re.sub(r'^\d+\s*[｜|]\s*', '', main.strip()).strip()
                if not title:
                    continue
                if current_module is None:
                    ensure_module('基础模块')
                current_card = {
                    'title': title, 'summary': '', 'gotcha': '',
                    'example': {'bad': '', 'good': ''}, 'keywords': [],
                    'related_ids': [], 'note': '',
                    '_explicit_id': attrs.get('id') or '',
                }
                current_module['cards'].append(current_card)
            continue

        if current_card is None and current_module is None:
            quote = quote_re.match(stripped)
            if quote:
                value = re.sub(r'^(?:简介|说明)\s*[:：]\s*', '', quote.group(1)).strip()
                if value:
                    domain_tagline = value
                continue

        body = re.sub(r'^\s*[-*+]\s+', '', stripped)
        body = body.replace('**', '').replace('__', '').strip()
        if not body:
            continue

        quiz_start = re.match(
            r'^提问\s*([ABab])\s*(?:[（(][^）)]*[）)])?\s*[:：]?\s*(.*)$', body)
        if quiz_start:
            if current_card is not None:
                start_quiz(quiz_start.group(1).upper(), quiz_start.group(2))
            continue

        if current_card is None:
            summary_match = re.match(r'^(?:简介|说明|总结)\s*[:：]\s*(.*)$', body)
            if summary_match and current_module is not None:
                current_module['summary'] = _inline_text(summary_match.group(1))
            continue

        if current_quiz is not None:
            if re.match(r'^(原理|避坑|反例|正解|关键词|笔记)\s*[:：]', body):
                finalize_quiz()
            else:
                match = re.match(r'^题干\s*[:：]\s*(.*)$', body)
                if match:
                    if match.group(1).strip():
                        current_quiz['stem'].append(match.group(1).strip())
                    continue
                match = re.match(r'^选项\s*([A-Da-d])?\s*[:：]\s*(.*)$', body)
                if match:
                    if match.group(1):
                        key = match.group(1).upper()
                        val = match.group(2).strip()
                        if val and not any(o['key'] == key for o in current_quiz['options']):
                            current_quiz['options'].append({'key': key, 'text': val})
                    elif match.group(2).strip():
                        for opt in _parse_inline_options(match.group(2)):
                            if not any(o['key'] == opt['key'] for o in current_quiz['options']):
                                current_quiz['options'].append(opt)
                    continue
                if add_option(body):
                    continue
                match = re.match(r'^(?:正确)?答案\s*[:：]?\s*(.*)$', body)
                if match:
                    current_quiz['answer'] = match.group(1).strip()
                    continue
                match = re.match(r'^(?:答案)?(?:解析|解释|说明)\s*[:：]\s*(.*)$', body)
                if match:
                    if match.group(1).strip():
                        current_quiz['explain'].append(match.group(1).strip())
                    continue
                if raw_line[:1].isspace() and current_quiz['options'] and not current_quiz['answer']:
                    current_quiz['options'][-1]['text'] += ' ' + body
                elif not current_quiz['options'] and not current_quiz['answer']:
                    current_quiz['stem'].append(body)
                elif current_quiz['answer']:
                    current_quiz['explain'].append(body)
                else:
                    current_quiz['stem'].append(body)
                continue

        match = re.match(r'^(原理|避坑|反例|正解|关键词|笔记)\s*[:：]\s*(.*)$', body)
        if match:
            label, value = match.group(1), match.group(2).strip()
            if label == '原理':
                current_card['summary'] = _inline_text(value)
            elif label == '避坑':
                current_card['gotcha'] = _inline_text(value)
            elif label == '反例':
                current_card['example']['bad'] = _inline_text(value)
            elif label == '正解':
                current_card['example']['good'] = _inline_text(value)
            elif label == '关键词':
                current_card['keywords'].extend(_parse_keywords_md(value))
            elif label == '笔记':
                current_card['note'] = _inline_text(value)
            continue

        match = re.match(r'^(?:关联|相关)\s*[:：]\s*(.*)$', body)
        if match:
            current_card['related_ids'].extend(
                item for item in re.split(r'[、,，;；\s]+', match.group(1)) if item)
            continue

    finalize_quiz()
    if not domain_name:
        raise ValueError('Markdown 知识包缺少方向标题（# 方向：名称）')
    modules = [module for module in modules if module['cards']]
    if not modules:
        raise ValueError('Markdown 知识包缺少卡片（### 标题）')
    domain_id = explicit_domain_id or (
        'custom-' + hashlib.md5(domain_name.encode('utf-8')).hexdigest()[:8])
    total = sum(len(module['cards']) for module in modules)
    order = 0
    raw_cards = []
    seen_ids = set()
    for module in modules:
        for card in module['cards']:
            order += 1
            quiz_a = card.get('quiz_a')
            quiz_b = card.get('quiz_b')
            if quiz_a is None and quiz_b is not None:
                quiz_a = copy.deepcopy(quiz_b)
            if quiz_b is None and quiz_a is not None:
                quiz_b = copy.deepcopy(quiz_a)
            if quiz_a is None:
                raise ValueError('Markdown 卡片缺少提问块：' + card['title'])
            explicit_id = card.get('_explicit_id') or ''
            if explicit_id:
                cid = explicit_id
            else:
                digest = hashlib.md5((module['name'] + '|' + card['title']).encode('utf-8')).hexdigest()[:8]
                cid = f'{domain_id}:{digest}'
            base_cid = cid
            suffix = 2
            while cid in seen_ids:
                cid = f'{base_cid}-{suffix}'
                suffix += 1
            seen_ids.add(cid)
            entry = {
                'id': cid, 'domain': domain_id, 'module_id': module['id'],
                'order': order, 'code': f'{order:02d}/{total:02d}',
                'title': card['title'],
                'summary': card['summary'] or card['title'],
                'gotcha': card['gotcha'] or '注意避开常见误区。',
                'example': card['example'],
                'related_ids': card['related_ids'],
                'keywords': card['keywords'],
                'quiz_a': quiz_a, 'quiz_b': quiz_b,
            }
            if card.get('note'):
                entry['note'] = card['note']
            raw_cards.append(entry)
    raw_modules = [{
        'id': module['id'], 'name': module['name'], 'order': module['order'],
        'short_name': module.get('short_name') or module['name'],
        'summary': module.get('summary') or '',
    } for module in modules]
    return validate_pack({
        'id': domain_id, 'name': domain_name, 'tagline': domain_tagline,
        'modules': raw_modules, 'cards': raw_cards,
    })


class TopicStore:
    def __init__(self, db_path: str | Path = ':memory:', pack_path: str | Path | None = None,
                 extra_dirs: list[Path] | None = None):
        self.lock = threading.RLock()
        self.repo_root = Path(__file__).resolve().parent
        self.db_path = ':memory:' if str(db_path) == ':memory:' else str(db_path)
        db_file = None if self.db_path == ':memory:' else Path(self.db_path)
        if db_file is not None:
            db_file.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        if db_file is not None:
            self.db.execute('PRAGMA journal_mode=WAL')
        self._db_file = db_file
        self._extra_dirs = [Path(item) for item in (extra_dirs or [])]
        self._init_schema()
        self.domains = OrderedDict()
        self._core_builtin_domains = OrderedDict()
        self._file_domains = OrderedDict()
        self._file_overlays = OrderedDict()
        self._custom_domain_rows = []
        self._custom_card_rows = {}
        self._cards = {}
        self._load_pack(pack_path, extra_dirs, db_file)
        self._reconcile_prefs()

    # ------------------------------------------------------------------ storage
    def _init_schema(self):
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS topic_prefs (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    domain TEXT NOT NULL,
                    module_filter TEXT NOT NULL,
                    daily_goal INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS topic_progress (
                    card_id TEXT PRIMARY KEY,
                    state INTEGER,
                    step INTEGER,
                    stability REAL NOT NULL DEFAULT 0,
                    difficulty REAL NOT NULL DEFAULT 0,
                    last_review INTEGER NOT NULL DEFAULT 0,
                    reviews INTEGER NOT NULL DEFAULT 0,
                    lapses INTEGER NOT NULL DEFAULT 0,
                    due INTEGER NOT NULL DEFAULT 0,
                    quiz_cursor INTEGER NOT NULL DEFAULT 0,
                    mastered INTEGER NOT NULL DEFAULT 0,
                    starred INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS topic_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    card_id TEXT NOT NULL,
                    grade TEXT NOT NULL,
                    chosen TEXT NOT NULL DEFAULT '',
                    variant TEXT NOT NULL DEFAULT 'A',
                    correct INTEGER NOT NULL DEFAULT 0,
                    elapsed_ms INTEGER NOT NULL DEFAULT 0,
                    is_new INTEGER NOT NULL DEFAULT 0,
                    at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS topic_attempts_by_at ON topic_attempts(at);
                CREATE INDEX IF NOT EXISTS topic_attempts_by_card ON topic_attempts(card_id);
                CREATE TABLE IF NOT EXISTS topic_notes (
                    card_id TEXT PRIMARY KEY,
                    note TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS topic_custom_domains (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    tagline TEXT NOT NULL DEFAULT '',
                    modules_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS topic_custom_cards (
                    id TEXT PRIMARY KEY,
                    domain TEXT NOT NULL,
                    card_json TEXT NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL
                );
            """)
            if not self.db.execute('SELECT 1 FROM topic_prefs LIMIT 1').fetchone():
                self.db.execute('INSERT INTO topic_prefs VALUES(1,?,?,?)',
                                (DEFAULT_DOMAIN, DEFAULT_MODULE_FILTER, DEFAULT_DAILY_GOAL))

    def close(self):
        with self.lock:
            self.db.close()

    # ---------------------------------------------------------------- pack load
    def _load_pack(self, pack_path, extra_dirs, db_file):
        pack_file = Path(pack_path) if pack_path is not None else self.repo_root / 'topic_packs.json'
        if not pack_file.is_file():
            raise ValueError('内置领域知识包不存在：' + str(pack_file))
        try:
            raw = json.loads(pack_file.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise ValueError('领域知识包读取失败：' + str(exc)) from exc
        for domain in validate_pack(raw):
            self._core_builtin_domains[domain['id']] = domain
        self._file_domains, self._file_overlays, skipped = self._scan_file_packs()
        for item in skipped:
            LOG.warning('跳过无效的领域扩展包 %s：%s', item['file'], item['error'])
        self._load_custom_rows()
        self._apply_domains()

    def _merge_extra_only(self, base, incoming):
        """Incrementally merge a file extension into a read-only core domain."""
        merged = copy.deepcopy(base)
        module_ids = {m['id'] for m in merged['modules']}
        card_ids = {c['id'] for c in merged['cards']}
        for module in incoming['modules']:
            if module['id'] not in module_ids:
                merged['modules'].append(copy.deepcopy(module))
                module_ids.add(module['id'])
        for card in incoming['cards']:
            if card['id'] in card_ids or card['module_id'] not in module_ids:
                continue
            merged['cards'].append(copy.deepcopy(card))
            card_ids.add(card['id'])
        merged['modules'] = sorted(merged['modules'], key=lambda m: (m['order'], m['id']))
        merged['cards'] = sorted(merged['cards'], key=lambda c: (c['order'], c['id']))
        return merged

    def _scan_file_packs(self):
        file_domains = OrderedDict()
        overlays = OrderedDict()
        skipped = []
        dirs = [self.repo_root / 'topics']
        dirs.extend(self._extra_dirs)
        if self._db_file is not None:
            dirs.append(self._db_file.with_name('topics'))
        seen = set()
        for directory in dirs:
            try:
                key = str(Path(directory).resolve())
            except OSError:
                key = str(directory)
            if key in seen or not Path(directory).is_dir():
                continue
            seen.add(key)
            for ext_file in sorted(Path(directory).glob('*.json')):
                try:
                    payload = json.loads(ext_file.read_text(encoding='utf-8'))
                    domains = validate_pack(payload)
                except (OSError, ValueError, TypeError) as exc:
                    skipped.append({'file': ext_file.name, 'error': str(exc)})
                    continue
                for domain in domains:
                    did = domain['id']
                    if did in self._core_builtin_domains:
                        base = overlays.get(did) or self._core_builtin_domains[did]
                        overlays[did] = self._merge_extra_only(base, domain)
                    elif did in file_domains:
                        file_domains[did] = _merge_domain(file_domains[did], domain)
                    else:
                        file_domains[did] = copy.deepcopy(domain)
        return file_domains, overlays, skipped

    def builtin_domain_ids(self) -> frozenset[str]:
        return frozenset(self._core_builtin_domains)

    def primary_topics_dir(self) -> Path:
        if self._db_file is not None:
            return self._db_file.with_name('topics')
        if self._extra_dirs:
            return Path(self._extra_dirs[0])
        return self.repo_root / 'topics'

    def _load_custom_rows(self):
        self._custom_domain_rows = [dict(row) for row in self.db.execute(
            'SELECT * FROM topic_custom_domains ORDER BY created_at ASC, id ASC')]
        self._custom_card_rows = {row['id']: dict(row) for row in self.db.execute(
            'SELECT * FROM topic_custom_cards')}

    def _apply_domains(self):
        domains = OrderedDict()
        for did, domain in self._core_builtin_domains.items():
            source_domain = self._file_overlays.get(did) or domain
            clone = copy.deepcopy(source_domain)
            clone.pop('_module_map', None)
            clone['isCustom'] = False
            clone['source'] = 'builtin'
            for card in clone['cards']:
                card['isCustom'] = False
            domains[did] = clone
        for did, domain in self._file_domains.items():
            clone = copy.deepcopy(domain)
            clone.pop('_module_map', None)
            clone['isCustom'] = False
            clone['source'] = 'file'
            for card in clone['cards']:
                card['isCustom'] = False
            domains[did] = clone
        for row in self._custom_domain_rows:
            did = row['id']
            try:
                modules = json.loads(row.get('modules_json') or '[]')
            except (TypeError, ValueError):
                modules = []
            if not isinstance(modules, list):
                modules = []
            clean_modules = []
            for idx, module in enumerate(modules):
                if not isinstance(module, dict):
                    continue
                mid = str(module.get('id') or f'm{idx + 1}').strip()
                name = str(module.get('name') or '').strip()
                if not mid or not name:
                    continue
                order = module.get('order', idx + 1)
                if type(order) is not int:
                    order = idx + 1
                clean_modules.append(dict(
                    module, id=mid, name=name, order=order,
                    short_name=module.get('short_name') or module.get('shortName') or name,
                    summary=module.get('summary') or ''))
            clean_modules.sort(key=lambda m: (m['order'], m['id']))
            domains[did] = dict(
                id=did, name=row['name'], tagline=row.get('tagline') or '',
                modules=clean_modules, cards=[], sources=[], isCustom=True,
                source='custom')
        for cid, row in self._custom_card_rows.items():
            if int(row.get('deleted') or 0):
                continue
            try:
                card = json.loads(row.get('card_json') or '{}')
            except (TypeError, ValueError):
                continue
            if not isinstance(card, dict):
                continue
            did = row.get('domain') or card.get('domain')
            domain = domains.get(did)
            if domain is None:
                continue
            card = copy.deepcopy(card)
            card['id'] = str(card.get('id') or cid)
            card['domain'] = did
            module_ids = {m['id'] for m in domain['modules']}
            if card.get('module_id') not in module_ids:
                if not domain['modules']:
                    continue
                card['module_id'] = domain['modules'][0]['id']
            if type(card.get('order')) is not int:
                max_order = max(
                    (c.get('order') for c in domain['cards'] if type(c.get('order')) is int),
                    default=0)
                card['order'] = max_order + 1
            card['isCustom'] = True
            replaced = False
            for idx, existing in enumerate(domain['cards']):
                if existing['id'] == card['id']:
                    domain['cards'][idx] = card
                    replaced = True
                    break
            if not replaced:
                domain['cards'].append(card)
            domain['cards'].sort(key=lambda c: (c.get('order', 0), c['id']))
        self.domains = domains
        self._rebuild_index()

    def _rebuild_index(self):
        self._cards = {}
        for did, domain in self.domains.items():
            domain['_module_map'] = OrderedDict(
                (m['id'], m) for m in domain['modules'])
            for card in domain['cards']:
                self._cards[card['id']] = (did, card)

    def _require_domain(self, domain_id):
        if not isinstance(domain_id, str) or domain_id not in self.domains:
            raise ValueError('未知学习方向：' + str(domain_id))
        return self.domains[domain_id]

    def _require_module(self, domain, module_id, allow_all=False):
        if module_id is None:
            return None
        if not isinstance(module_id, str):
            raise ValueError('无效模块筛选')
        if allow_all and module_id in ('', 'all'):
            return 'all'
        if module_id not in domain['_module_map']:
            raise ValueError('未知模块：' + module_id)
        return module_id

    # -------------------------------------------------------------------- prefs
    def get_prefs(self):
        with self.lock:
            row = self.db.execute('SELECT domain,module_filter,daily_goal FROM topic_prefs WHERE id=1').fetchone()
            return dict(domain=row['domain'], moduleFilter=row['module_filter'],
                        dailyGoal=int(row['daily_goal']))

    def update_prefs(self, domain: str | None = None, module_filter: str | None = None,
                     daily_goal: int | None = None):
        with self.lock:
            current = self.get_prefs()
            new_domain = current['domain'] if domain is None else domain
            target = self._require_domain(new_domain)
            if module_filter is not None:
                new_module = self._require_module(target, module_filter, allow_all=True)
            else:
                new_module = current['moduleFilter']
                if new_module != 'all' and new_module not in target['_module_map']:
                    new_module = 'all'
            if daily_goal is not None:
                if type(daily_goal) is not int or not MIN_DAILY_GOAL <= daily_goal <= MAX_DAILY_GOAL:
                    raise ValueError('每日目标需为 1–50 的整数')
                new_goal = daily_goal
            else:
                new_goal = current['dailyGoal']
            with self.db:
                self.db.execute('UPDATE topic_prefs SET domain=?,module_filter=?,daily_goal=? WHERE id=1',
                                (new_domain, new_module, new_goal))
            return self.get_prefs()

    def _reconcile_prefs(self):
        with self.lock:
            prefs = self.get_prefs()
            domain = self.domains.get(prefs['domain'])
            if domain is None:
                fallback = next(iter(self.domains))
                self.update_prefs(domain=fallback, module_filter='all')
                return
            if prefs['moduleFilter'] != 'all' and prefs['moduleFilter'] not in domain['_module_map']:
                self.update_prefs(module_filter='all')

    # ---------------------------------------------------------------- progress
    def _progress_rows(self):
        return {row['card_id']: dict(row) for row in self.db.execute('SELECT * FROM topic_progress')}

    def _progress_for(self, card_id, progress=None):
        if progress is not None:
            return progress.get(card_id)
        row = self.db.execute('SELECT * FROM topic_progress WHERE card_id=?', (card_id,)).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _memory_from_row(row):
        if not row or row.get('state') is None or not row.get('reviews'):
            return None
        return Memory(int(row['state']), row['step'], float(row['stability']),
                      float(row['difficulty']), int(row['last_review']), int(row['reviews']))

    @staticmethod
    def _progress_status(row, now):
        if row and row.get('mastered'):
            return 'mastered'
        reviews = int(row['reviews']) if row else 0
        if reviews == 0:
            return 'unseen'
        if int(row['due']) <= now:
            return 'due'
        return 'learning'

    def _quiz_for(self, raw_card, row):
        reviews = int(row['reviews']) if row else 0
        cursor = int(row['quiz_cursor']) if row else 0
        if reviews == 0:
            return 'A', copy.deepcopy(raw_card['quiz_a'])
        if cursor % 2 == 1:
            return 'B', copy.deepcopy(raw_card['quiz_b'])
        return 'A', copy.deepcopy(raw_card['quiz_a'])

    def _card_dict(self, domain, raw_card, now, progress=None, stage_mode=None, ahead=False):
        row = self._progress_for(raw_card['id'], progress)
        memory = self._memory_from_row(row)
        reviews = int(row['reviews']) if row else 0
        cursor = int(row['quiz_cursor']) if row else 0
        lapses = int(row['lapses']) if row else 0
        due = int(row['due']) if row else 0
        mastered = bool(row['mastered']) if row else False
        starred = bool(row['starred']) if row else False
        variant, active_quiz = self._quiz_for(raw_card, row)
        if stage_mode is None:
            stage_mode = 'guide' if reviews == 0 else 'review'
        module = domain['_module_map'][raw_card['module_id']]
        intervals = list(preview(memory, int(now)))
        cards = domain['cards']
        idx = next((i for i, item in enumerate(cards) if item['id'] == raw_card['id']), -1)
        prev_card = cards[idx - 1] if idx > 0 else None
        next_card = cards[idx + 1] if 0 <= idx < len(cards) - 1 else None
        prev_id = prev_card['id'] if prev_card else ''
        next_id = next_card['id'] if next_card else ''
        prev_title = raw_card.get('prev_title') or (prev_card['title'] if prev_card else '')
        next_title = raw_card.get('next_title') or (next_card['title'] if next_card else '')
        note_row = self.db.execute(
            'SELECT note FROM topic_notes WHERE card_id=?', (raw_card['id'],)).fetchone()
        note = note_row['note'] if note_row else ''
        wrong_count = int(self.db.execute(
            'SELECT COUNT(*) FROM topic_attempts WHERE card_id=? AND correct=0',
            (raw_card['id'],)).fetchone()[0])
        is_weak = (not mastered) and (wrong_count > 0 or lapses > 0)
        if mastered:
            stage_label = '已掌握'
        elif reviews == 0:
            stage_label = '首次学习'
        elif ahead:
            stage_label = '提前巩固'
        else:
            stage_label = '变式复习'
        example_raw = raw_card.get('example')
        if isinstance(example_raw, dict):
            example = {
                'bad': str(example_raw.get('bad') or ''),
                'good': str(example_raw.get('good') or ''),
            }
        else:
            example = {'bad': '', 'good': ''}
        related_cards = []
        for rid in raw_card.get('related_ids') or []:
            entry = self._cards.get(rid)
            if entry and entry[0] == domain['id']:
                other = entry[1]
                related_cards.append({
                    'id': other['id'],
                    'code': other.get('code', ''),
                    'title': other.get('title', ''),
                })
        return dict(
            id=raw_card['id'],
            domain=domain['id'],
            domainName=domain['name'],
            moduleId=raw_card['module_id'],
            moduleName=module['name'],
            moduleShort=module.get('short_name') or module['name'],
            order=raw_card['order'],
            code=raw_card['code'],
            title=raw_card['title'],
            summary=raw_card['summary'],
            gotcha=raw_card['gotcha'],
            example=example,
            relatedCards=related_cards,
            prevId=prev_id,
            nextId=next_id,
            prevTitle=prev_title,
            nextTitle=next_title,
            refLabel='',
            refUrl='',
            keywords=copy.deepcopy(raw_card.get('keywords') or []),
            stageMode=stage_mode,
            stageLabel=stage_label,
            ahead=bool(ahead),
            variant=variant,
            activeQuiz=active_quiz,
            quizA=copy.deepcopy(raw_card['quiz_a']),
            quizB=copy.deepcopy(raw_card['quiz_b']),
            starred=starred,
            mastered=mastered,
            note=note,
            wrongCount=wrong_count,
            isWeak=is_weak,
            isCustom=bool(raw_card.get('isCustom')),
            reviews=reviews,
            lapses=lapses,
            quizCursor=cursor,
            due=due,
            lastReview=int(row['last_review']) if row else 0,
            intervals=intervals,
            intervalLabels=[format_interval(sec) for sec in intervals],
        )

    # ----------------------------------------------------------------- summary
    def _today_bounds(self, now):
        dt = datetime.fromtimestamp(now)
        start = datetime(dt.year, dt.month, dt.day).timestamp()
        return int(start), int(start + 86400)

    def _summary(self, domain, module_id, now, progress=None, prefs=None):
        if progress is None:
            progress = self._progress_rows()
        if prefs is None:
            prefs = self.get_prefs()
        cards = domain['cards'] if module_id in (None, 'all') else [
            c for c in domain['cards'] if c['module_id'] == module_id]
        counts = dict(total=len(cards), unseen=0, learning=0, due=0, mastered=0, starred=0)
        for raw_card in cards:
            row = progress.get(raw_card['id'])
            status = self._progress_status(row, now)
            if status == 'mastered':
                counts['mastered'] += 1
            elif status == 'unseen':
                counts['unseen'] += 1
            elif status == 'due':
                counts['due'] += 1
                counts['learning'] += 1
            else:
                counts['learning'] += 1
            if row and row.get('starred'):
                counts['starred'] += 1
        start, end = self._today_bounds(now)
        scope_ids = {c['id'] for c in cards}
        rows = self.db.execute(
            'SELECT card_id, is_new FROM topic_attempts WHERE at>=? AND at<?',
            (start, end)).fetchall()
        total_cards = set()
        new_cards = set()
        reviewed = 0
        for attempt in rows:
            cid = attempt['card_id']
            if cid not in scope_ids:
                continue
            total_cards.add(cid)
            if int(attempt['is_new']):
                new_cards.add(cid)
            else:
                reviewed += 1
        learned = len(new_cards)
        today_total = len(total_cards)
        return dict(
            domain=domain['id'],
            moduleFilter=module_id if module_id not in (None, 'all') else 'all',
            dailyGoal=int(prefs['dailyGoal']),
            todayLearned=learned,
            todayReviews=reviewed,
            todayTotal=today_total,
            **counts,
        )

    # ------------------------------------------------------------- card search
    def _scope_cards(self, domain, module_id):
        if module_id in (None, 'all'):
            return list(domain['cards'])
        return [c for c in domain['cards'] if c['module_id'] == module_id]

    def _resolve_scope(self, domain_id, module_id):
        prefs = self.get_prefs()
        domain = self._require_domain(prefs['domain'] if domain_id is None else domain_id)
        if module_id is None:
            module = prefs['moduleFilter']
            if module != 'all' and module not in domain['_module_map']:
                module = 'all'
        else:
            module = self._require_module(domain, module_id, allow_all=True)
        return domain, module, prefs

    @staticmethod
    def _reserved_set(reserved):
        result = set()
        for item in reserved or ():
            if not isinstance(item, str):
                continue
            result.add(item[6:] if item.startswith('topic:') else item)
        return result

    def has_available(self, domain: str | None = None, reserved: set[str] | None = None,
                      exclude_id: str | None = None, exclude_ids=None,
                      now: int | None = None) -> bool:
        with self.lock:
            result = self.get_next_card(domain=domain, exclude_id=exclude_id,
                                        exclude_ids=exclude_ids, reserved=reserved,
                                        auto_only=True, now=now)
            return result['card'] is not None

    def get_next_card(self, domain: str | None = None, module_id: str | None = None,
                      card_id: str | None = None, exclude_id: str | None = None,
                      exclude_ids=None, reserved: set[str] | None = None,
                      auto_only: bool = False, now: int | None = None,
                      after_order: int | None = None):
        with self.lock:
            now = int(time.time()) if now is None else int(now)
            after = None
            if isinstance(after_order, int) and not isinstance(after_order, bool):
                after = after_order
            elif isinstance(after_order, str):
                raw_after = after_order.strip()
                if raw_after:
                    try:
                        after = int(raw_after)
                    except ValueError:
                        after = None
            domain_rec, module, prefs = self._resolve_scope(domain, module_id)
            progress = self._progress_rows()
            reserved_ids = self._reserved_set(reserved)
            if exclude_ids is not None and isinstance(exclude_ids, str):
                exclude_ids = [exclude_ids]
            excluded = set()
            if exclude_id:
                excluded.add(exclude_id[6:] if exclude_id.startswith('topic:') else exclude_id)
            for item in exclude_ids or ():
                if not isinstance(item, str) or not item:
                    continue
                excluded.add(item[6:] if item.startswith('topic:') else item)

            if card_id is not None:
                if not isinstance(card_id, str):
                    raise ValueError('无效卡片')
                lookup = card_id[6:] if card_id.startswith('topic:') else card_id
                entry = self._cards.get(lookup)
                card = None
                if entry and entry[0] == domain_rec['id']:
                    raw_card = entry[1]
                    row = progress.get(lookup)
                    if lookup not in excluded and lookup not in reserved_ids:
                        reviews = int(row['reviews']) if row else 0
                        due = int(row['due']) if row else 0
                        mastered = bool(row and row.get('mastered'))
                        ahead = bool(reviews > 0 and not mastered and due > now)
                        card = self._card_dict(domain_rec, raw_card, now, progress,
                                               stage_mode='guide' if reviews == 0 else 'review',
                                               ahead=ahead)
                return dict(card=card, summary=self._summary(domain_rec, module, now, progress, prefs))

            candidates = []
            for raw_card in self._scope_cards(domain_rec, module):
                cid = raw_card['id']
                row = progress.get(cid)
                if row and row.get('mastered'):
                    continue
                if cid in excluded or cid in reserved_ids:
                    continue
                candidates.append((raw_card, row))

            due_reviews = []
            new_cards = []
            ahead_cards = []
            for raw_card, row in candidates:
                reviews = int(row['reviews']) if row else 0
                if reviews == 0:
                    new_cards.append(raw_card)
                else:
                    due = int(row['due'])
                    if due <= now:
                        due_reviews.append((due, raw_card['order'], raw_card))
                    else:
                        ahead_cards.append((due, raw_card['order'], raw_card))

            card = None
            if due_reviews:
                due_reviews.sort(key=lambda item: (item[0], item[1]))
                card = self._card_dict(domain_rec, due_reviews[0][2], now, progress,
                                       stage_mode='review')
            elif new_cards:
                new_cards.sort(key=lambda c: (c['order'], c['id']))
                chosen = new_cards[0]
                if after is not None:
                    later = [c for c in new_cards if int(c['order']) > after]
                    chosen = min(later or new_cards, key=lambda c: (c['order'], c['id']))
                card = self._card_dict(domain_rec, chosen, now, progress,
                                       stage_mode='guide')
            elif not auto_only and ahead_cards:
                ahead_cards.sort(key=lambda item: (item[0], item[1]))
                chosen = ahead_cards[0][2]
                if after is not None:
                    later = [item for item in ahead_cards if int(item[1]) > after]
                    chosen = min(later or ahead_cards, key=lambda item: (item[1], item[0]))[2]
                card = self._card_dict(domain_rec, chosen, now, progress,
                                       stage_mode='review', ahead=True)
            return dict(card=card, summary=self._summary(domain_rec, module, now, progress, prefs))

    # ------------------------------------------------------------------- review
    def review_card(self, card_id: str, grade: str, chosen: str = '',
                    variant: str = 'A', elapsed_ms: int = 0, now: int | None = None):
        with self.lock:
            if isinstance(grade, str) and grade == 'good':
                grade = 'known'
            if not isinstance(grade, str) or grade not in GRADES:
                raise ValueError('无效评分')
            if card_id and card_id.startswith('topic:'):
                card_id = card_id[6:]
            entry = self._cards.get(card_id)
            if not entry:
                raise ValueError('未找到卡片')
            domain_rec, raw_card = self.domains[entry[0]], entry[1]
            now = int(time.time()) if now is None else int(now)
            row = self._progress_for(card_id)
            memory = self._memory_from_row(row)
            old_reviews = int(row['reviews']) if row else 0
            old_cursor = int(row['quiz_cursor']) if row else 0
            old_lapses = int(row['lapses']) if row else 0
            old_due = int(row['due']) if row else 0
            mastered = int(row['mastered']) if row else 0
            starred = int(row['starred']) if row else 0

            active_variant = 'A' if old_reviews == 0 else ('B' if old_cursor % 2 == 1 else 'A')
            quiz = raw_card['quiz_b'] if active_variant == 'B' else raw_card['quiz_a']
            cleaned = str(chosen).strip() if chosen is not None else ''
            is_correct = bool(cleaned) and cleaned.upper() == str(quiz['answer']).strip().upper()

            updated, delay = review(memory, grade, now, due=old_due)
            new_reviews = max(old_reviews + 1, int(updated.reviews))
            new_due = now + int(delay)
            new_cursor = old_cursor + 1
            new_lapses = old_lapses + (1 if grade == 'again' else 0)
            try:
                elapsed = max(0, int(elapsed_ms or 0))
            except (TypeError, ValueError):
                elapsed = 0

            with self.db:
                self.db.execute(
                    """INSERT INTO topic_progress
                       (card_id,state,step,stability,difficulty,last_review,reviews,lapses,due,
                        quiz_cursor,mastered,starred)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(card_id) DO UPDATE SET
                         state=excluded.state, step=excluded.step,
                         stability=excluded.stability, difficulty=excluded.difficulty,
                         last_review=excluded.last_review, reviews=excluded.reviews,
                         lapses=excluded.lapses, due=excluded.due,
                         quiz_cursor=excluded.quiz_cursor, mastered=excluded.mastered,
                         starred=excluded.starred""",
                    (card_id, int(updated.state), updated.step, float(updated.stability),
                     float(updated.difficulty), int(updated.last_review), new_reviews,
                     new_lapses, new_due, new_cursor, mastered, starred))
                self.db.execute(
                    """INSERT INTO topic_attempts
                       (card_id,grade,chosen,variant,correct,elapsed_ms,is_new,at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (card_id, grade, cleaned, active_variant, int(is_correct),
                     elapsed, int(old_reviews == 0), now))

            progress = self._progress_rows()
            card = self._card_dict(domain_rec, raw_card, now, progress, stage_mode='review')
            prefs = self.get_prefs()
            summary = self._summary(domain_rec, prefs['moduleFilter'], now, progress, prefs)
            return dict(card=card, delaySeconds=int(delay), isCorrect=is_correct, summary=summary)

    def _ensure_progress(self, card_id, progress_row=None):
        if progress_row is None:
            with self.db:
                self.db.execute('INSERT OR IGNORE INTO topic_progress(card_id) VALUES (?)', (card_id,))
            return self._progress_for(card_id)
        return progress_row

    def set_mastered(self, card_id: str, mastered: bool = True):
        with self.lock:
            if card_id and card_id.startswith('topic:'):
                card_id = card_id[6:]
            entry = self._cards.get(card_id)
            if not entry:
                raise ValueError('未找到卡片')
            domain_rec, raw_card = self.domains[entry[0]], entry[1]
            self._ensure_progress(card_id)
            with self.db:
                self.db.execute('UPDATE topic_progress SET mastered=? WHERE card_id=?',
                                (1 if mastered else 0, card_id))
            now = int(time.time())
            progress = self._progress_rows()
            prefs = self.get_prefs()
            card = self._card_dict(domain_rec, raw_card, now, progress)
            return dict(card=card, summary=self._summary(domain_rec, prefs['moduleFilter'], now, progress, prefs))

    def toggle_star(self, card_id: str):
        with self.lock:
            if card_id and card_id.startswith('topic:'):
                card_id = card_id[6:]
            entry = self._cards.get(card_id)
            if not entry:
                raise ValueError('未找到卡片')
            domain_rec, raw_card = self.domains[entry[0]], entry[1]
            self._ensure_progress(card_id)
            with self.db:
                self.db.execute('UPDATE topic_progress SET starred=1-starred WHERE card_id=?', (card_id,))
            now = int(time.time())
            progress = self._progress_rows()
            prefs = self.get_prefs()
            row = progress.get(card_id)
            starred = bool(row and row.get('starred'))
            card = self._card_dict(domain_rec, raw_card, now, progress)
            return dict(card=card, starred=starred,
                        summary=self._summary(domain_rec, prefs['moduleFilter'], now, progress, prefs))

    def reset_card(self, card_id: str):
        with self.lock:
            if card_id and card_id.startswith('topic:'):
                card_id = card_id[6:]
            entry = self._cards.get(card_id)
            if not entry:
                raise ValueError('未找到卡片')
            domain_rec, raw_card = self.domains[entry[0]], entry[1]
            with self.db:
                row = self._progress_for(card_id)
                starred = int(row['starred']) if row else 0
                self.db.execute('''
                    INSERT INTO topic_progress
                      (card_id,state,step,stability,difficulty,last_review,reviews,lapses,due,
                       quiz_cursor,mastered,starred)
                    VALUES (?,NULL,NULL,0,0,0,0,0,0,0,0,?)
                    ON CONFLICT(card_id) DO UPDATE SET
                      state=NULL, step=NULL, stability=0, difficulty=0, last_review=0,
                      reviews=0, lapses=0, due=0, quiz_cursor=0, mastered=0, starred=excluded.starred
                ''', (card_id, starred))
                self.db.execute('DELETE FROM topic_attempts WHERE card_id=?', (card_id,))
            now = int(time.time())
            progress = self._progress_rows()
            prefs = self.get_prefs()
            card = self._card_dict(domain_rec, raw_card, now, progress)
            return dict(card=card, summary=self._summary(domain_rec, prefs['moduleFilter'], now, progress, prefs))

    # ----------------------------------------------------------------- listing
    def list_cards(self, domain: str | None = None, module_id: str = 'all',
                   status_filter: str = 'all', search: str = '', now: int | None = None):
        with self.lock:
            now = int(time.time()) if now is None else int(now)
            if not isinstance(status_filter, str) or status_filter not in STATUS_FILTERS:
                raise ValueError('无效筛选')
            if not isinstance(search, str):
                raise ValueError('无效搜索词')
            domain_rec, module, prefs = self._resolve_scope(domain, module_id if module_id != 'all' else 'all')
            progress = self._progress_rows()
            query = search.strip().casefold()
            items = []
            for raw_card in self._scope_cards(domain_rec, module):
                row = progress.get(raw_card['id'])
                status = self._progress_status(row, now)
                starred = bool(row and row.get('starred'))
                if status_filter == 'starred' and not starred:
                    continue
                if status_filter in ('unseen', 'learning', 'due', 'mastered') and status != status_filter:
                    continue
                if query:
                    haystack = ' '.join([
                        raw_card['id'], raw_card['code'], raw_card['title'], raw_card['summary'],
                        raw_card['gotcha'], domain_rec['_module_map'][raw_card['module_id']]['name'],
                        *[f"{kw.get('term', '')} {kw.get('def', '')}"
                          for kw in raw_card.get('keywords', [])],
                    ]).casefold()
                    if query not in haystack:
                        continue
                card = self._card_dict(domain_rec, raw_card, now, progress)
                if status_filter == 'weak' and not card['isWeak']:
                    continue
                if status_filter == 'noted' and not (card.get('note') or '').strip():
                    continue
                card['status'] = status
                card['nextDue'] = card['due'] if card['reviews'] > 0 and not card['mastered'] else None
                items.append(card)
            return dict(domain=domain_rec['id'], moduleFilter=module,
                        statusFilter=status_filter, total=len(items), items=items)

    def get_state(self, now: int | None = None):
        with self.lock:
            now = int(time.time()) if now is None else int(now)
            prefs = self.get_prefs()
            progress = self._progress_rows()
            domain_rec = self.domains[prefs['domain']]
            domain_summaries = []
            for did, domain in self.domains.items():
                domain_summaries.append(dict(
                    id=did, name=domain['name'], tagline=domain.get('tagline', ''),
                    moduleCount=len(domain['modules']), cardCount=len(domain['cards']),
                    isCustom=bool(domain.get('isCustom')),
                    source=domain.get('source') or (
                        'custom' if domain.get('isCustom') else 'builtin'),
                ))
            modules = []
            for module in domain_rec['modules']:
                scoped = self._summary(domain_rec, module['id'], now, progress, prefs)
                total = scoped['total']
                learned = scoped['learning'] + scoped['mastered']
                modules.append(dict(
                    id=module['id'], order=module['order'], name=module['name'],
                    shortName=module.get('short_name') or module['name'],
                    summary=module.get('summary', ''),
                    total=total, unseen=scoped['unseen'], learning=scoped['learning'],
                    due=scoped['due'], mastered=scoped['mastered'], learned=learned,
                    completion=round(learned * 100 / total) if total else 0,
                ))
            active_domain = next(d for d in domain_summaries if d['id'] == domain_rec['id'])
            active_domain = dict(active_domain, sources=[],
                                 modules=copy.deepcopy(modules))
            return dict(
                prefs=prefs,
                domains=domain_summaries,
                activeDomain=active_domain,
                modules=modules,
                topicsDir=str(self.primary_topics_dir()),
                summary=self._summary(domain_rec, prefs['moduleFilter'], now, progress, prefs),
            )

    # ------------------------------------------------------------- quick loop
    def quick_summary(self, reserved=None, now=None):
        with self.lock:
            now = int(time.time()) if now is None else int(now)
            prefs = self.get_prefs()
            domain_rec = self._require_domain(prefs['domain'])
            module = prefs['moduleFilter']
            if module != 'all' and module not in domain_rec['_module_map']:
                module = 'all'
            summary = self._summary(domain_rec, module, now, None, prefs)
            today_total = int(summary['todayTotal'])
            goal = int(summary['dailyGoal'])
            return dict(
                todayTotal=today_total,
                dailyGoal=goal,
                goalMet=today_total >= goal,
                due=int(summary['due']),
                hasAvailable=bool(self.has_available(reserved=reserved, now=now)),
            )

    def save_note(self, card_id, note):
        with self.lock:
            if not isinstance(card_id, str) or not card_id.strip():
                raise ValueError('无效卡片编号')
            cid = card_id.strip()
            if cid.startswith('topic:'):
                cid = cid[6:]
            if cid not in self._cards:
                raise ValueError('未找到卡片')
            if note is None:
                note = ''
            if not isinstance(note, str):
                raise ValueError('笔记格式不正确')
            now = int(time.time())
            with self.db:
                self.db.execute(
                    """INSERT INTO topic_notes(card_id,note,updated_at) VALUES(?,?,?)
                       ON CONFLICT(card_id) DO UPDATE SET
                         note=excluded.note, updated_at=excluded.updated_at""",
                    (cid, note, now))
            return dict(cardId=cid, note=note, updatedAt=now)

    # ------------------------------------------------------------- analytics
    def get_analytics(self, domain=None, now=None):
        with self.lock:
            now = int(time.time()) if now is None else int(now)
            if domain is None:
                active_domain = self.get_prefs()['domain']
                records = [self._require_domain(active_domain)]
            elif isinstance(domain, str) and domain in ('all', ''):
                active_domain = 'all'
                records = list(self.domains.values())
            else:
                active_domain = domain
                records = [self._require_domain(domain)]
            scoped_ids = set()
            scoped_cards = []
            for dom in records:
                for raw_card in dom['cards']:
                    scoped_ids.add(raw_card['id'])
                    scoped_cards.append((dom, raw_card))
            progress = self._progress_rows()
            attempt_rows = self.db.execute(
                'SELECT card_id, correct, elapsed_ms, at FROM topic_attempts').fetchall()
            attempts = [row for row in attempt_rows if row['card_id'] in scoped_ids]
            total_attempts = len(attempts)
            correct_total = sum(1 for row in attempts if int(row['correct'] or 0))
            accuracy = (round(correct_total * 100 / total_attempts, 1)
                        if total_attempts else 0.0)
            buckets = [0, 0, 0, 0]
            for cid in scoped_ids:
                row = progress.get(cid)
                if not row or not row.get('reviews') or row.get('mastered'):
                    continue
                stability = float(row.get('stability') or 0)
                if stability < 1:
                    idx = 0
                elif stability < 3:
                    idx = 1
                elif stability < 7:
                    idx = 2
                else:
                    idx = 3
                buckets[idx] += 1
            today = datetime.fromtimestamp(now).date()
            forecast_counts = [0] * FORECAST_DAYS
            for cid in scoped_ids:
                row = progress.get(cid)
                if not row or not row.get('reviews') or row.get('mastered'):
                    continue
                due = int(row.get('due') or 0)
                if due <= 0:
                    continue
                offset = (datetime.fromtimestamp(due).date() - today).days
                bucket = 0 if offset <= 0 else offset
                if 0 <= bucket < FORECAST_DAYS:
                    forecast_counts[bucket] += 1
            weekday_names = '一二三四五六日'
            forecast7d = []
            for i in range(FORECAST_DAYS):
                day_obj = today + timedelta(days=i)
                day_text = day_obj.isoformat()
                label = ('今天' if i == 0 else '明天' if i == 1
                         else '周' + weekday_names[day_obj.weekday()])
                forecast7d.append(dict(
                    day=day_text, date=day_text, label=label, count=forecast_counts[i]))
            start_date = today - timedelta(days=HEATMAP_DAYS - 1)
            start_ts = int(datetime(start_date.year, start_date.month,
                                    start_date.day).timestamp())
            day_end = int(datetime(today.year, today.month, today.day).timestamp()) + 86400
            by_day = {}
            for row in attempts:
                at = int(row['at'] or 0)
                if at < start_ts or at >= day_end:
                    continue
                key = datetime.fromtimestamp(at).date().isoformat()
                slot = by_day.setdefault(key, [0, 0])
                slot[0] += 1
                slot[1] += int(row['correct'] or 0)
            heatmap = []
            for i in range(HEATMAP_DAYS):
                day_text = (start_date + timedelta(days=i)).isoformat()
                count, correct = by_day.get(day_text, (0, 0))
                heatmap.append(dict(
                    day=day_text, date=day_text, count=count, correct=correct))
            weak_cards = []
            for dom, raw_card in scoped_cards:
                card = self._card_dict(dom, raw_card, now, progress)
                if card['isWeak']:
                    weak_cards.append(card)
            weak_cards.sort(key=lambda card: (
                -int(card.get('wrongCount') or 0),
                -int(card.get('lapses') or 0),
                int(card.get('order') or 0),
                card.get('id', '')))
            return dict(
                domain=active_domain,
                stabilityBuckets=buckets,
                stabilityLabels=['不足 1 天', '1 至不足 3 天', '3 至不足 7 天', '7 天及以上'],
                forecast7d=forecast7d,
                heatmap=heatmap,
                weakCards=weak_cards,
                totalAttempts=total_attempts,
                accuracy=accuracy,
            )

    def get_glossary(self, domain='all', search=''):
        with self.lock:
            if domain is None or domain == '' or domain == 'all':
                records = list(self.domains.values())
            else:
                records = [self._require_domain(domain)]
            if not isinstance(search, str):
                raise ValueError('无效搜索词')
            query = search.strip().casefold()
            items = []
            for dom in records:
                module_map = dom['_module_map']
                for card in dom['cards']:
                    module = module_map.get(card['module_id'])
                    module_name = module['name'] if module else ''
                    for kw in card.get('keywords') or []:
                        if not isinstance(kw, dict):
                            continue
                        term = str(kw.get('term') or '')
                        definition = str(kw.get('def') or '')
                        if query:
                            haystack = ' '.join([
                                term, definition, card.get('title', ''),
                                card.get('code', ''), dom.get('name', ''),
                            ]).casefold()
                            if query not in haystack:
                                continue
                        items.append({
                            'term': term, 'def': definition,
                            'cardId': card['id'], 'cardCode': card.get('code', ''),
                            'cardTitle': card.get('title', ''),
                            'domainId': dom['id'], 'domainName': dom.get('name', ''),
                            'moduleName': module_name,
                        })
            return items

    # ----------------------------------------------------------- module quiz
    def _module_cards(self, domain, module_id):
        if domain is None:
            domain = self.get_prefs()['domain']
        dom = self._require_domain(domain)
        if not isinstance(module_id, str) or not module_id.strip():
            raise ValueError('无效模块')
        mid = module_id.strip()
        if mid not in dom['_module_map']:
            raise ValueError('未知模块：' + mid)
        cards = [card for card in dom['cards'] if card['module_id'] == mid]
        cards.sort(key=lambda card: (card.get('order', 0), card['id']))
        return dom, dom['_module_map'][mid], cards

    def get_module_quiz(self, domain, module_id):
        with self.lock:
            dom, module, cards = self._module_cards(domain, module_id)
            if not cards:
                raise ValueError('该模块暂无卡片')
            items = []
            for idx, card in enumerate(cards, 1):
                quiz = card.get('quiz_a') or card.get('quiz_b') or {}
                items.append(dict(
                    id=card['id'],
                    cardId=card['id'],
                    cardCode=card.get('code', ''),
                    cardTitle=card.get('title', ''),
                    moduleId=card['module_id'],
                    moduleName=module['name'],
                    index=idx,
                    variant='A',
                    stem=quiz.get('stem', ''),
                    options=[dict(key=opt.get('key', ''), text=opt.get('text', ''))
                             for opt in (quiz.get('options') or [])],
                ))
            return dict(
                domain=dom['id'], domainName=dom['name'],
                moduleId=module['id'], moduleName=module['name'],
                total=len(items), items=items, passLine=PASS_LINE,
            )

    def submit_module_quiz(self, domain, module_id, answers, elapsed_ms=0):
        with self.lock:
            dom, module, cards = self._module_cards(domain, module_id)
            if not cards:
                raise ValueError('该模块暂无卡片')
            if answers is None:
                answers = {}
            if not isinstance(answers, dict):
                raise ValueError('答案格式不正确')
            try:
                elapsed = max(0, int(elapsed_ms or 0))
            except (TypeError, ValueError):
                elapsed = 0
            now = int(time.time())
            progress = self._progress_rows()
            normalized = {}
            for key, value in answers.items():
                if not isinstance(key, str) or not key.strip():
                    continue
                lookup = key.strip()
                if lookup.startswith('topic:'):
                    lookup = lookup[6:]
                if lookup not in self._cards and ':' in lookup:
                    base, _, suffix = lookup.rpartition(':')
                    if suffix.upper() in ('A', 'B') and base in self._cards:
                        lookup = base
                chosen = value
                if isinstance(value, dict):
                    chosen = value.get('chosen', value.get('answer', value.get('value', '')))
                normalized[lookup] = '' if chosen is None else str(chosen).strip().upper()
            per_elapsed = int(round(elapsed / len(cards))) if elapsed else 0
            total = len(cards)
            correct_count = 0
            details = []
            missed = []
            with self.db:
                for card in cards:
                    cid = card['id']
                    quiz = card.get('quiz_a') or card.get('quiz_b') or {}
                    answer = str(quiz.get('answer', '')).strip().upper()
                    chosen = normalized.get(cid, '')
                    is_correct = bool(chosen) and chosen == answer
                    if is_correct:
                        correct_count += 1
                    else:
                        missed.append(dict(
                            cardId=cid, cardCode=card.get('code', ''),
                            cardTitle=card.get('title', ''),
                            chosen=chosen, answer=answer,
                            explain=quiz.get('explain', ''),
                            stem=quiz.get('stem', ''),
                            summary=card.get('summary', ''),
                            gotcha=card.get('gotcha', ''),
                        ))
                    details.append(dict(
                        cardId=cid, cardCode=card.get('code', ''),
                        cardTitle=card.get('title', ''),
                        chosen=chosen, answer=answer,
                        correct=is_correct, explain=quiz.get('explain', ''),
                    ))
                    row = progress.get(cid)
                    old_reviews = int(row['reviews']) if row else 0
                    self.db.execute(
                        """INSERT INTO topic_attempts
                           (card_id,grade,chosen,variant,correct,elapsed_ms,is_new,at)
                           VALUES (?,?,?,?,?,?,?,?)""",
                        (cid, 'known' if is_correct else 'again', chosen, 'A',
                         int(is_correct), per_elapsed, int(old_reviews == 0), now))
            accuracy = round(correct_count * 100 / total, 1) if total else 0.0
            passed = total > 0 and correct_count * 100 >= total * PASS_LINE
            return dict(
                domain=dom['id'], domainName=dom['name'],
                moduleId=module['id'], moduleName=module['name'],
                total=total, correct=correct_count, score=correct_count,
                accuracy=accuracy, passed=passed, isPassed=passed, passLine=PASS_LINE,
                elapsedMs=elapsed, missed=missed, details=details,
            )

    # ------------------------------------------------------ custom workshop
    def _normalize_modules(self, modules):
        if modules is None:
            modules = []
        if not isinstance(modules, list):
            raise ValueError('模块列表格式不正确')
        clean = []
        seen = set()
        for idx, module in enumerate(modules):
            if not isinstance(module, dict):
                raise ValueError('模块格式不正确')
            name = module.get('name')
            if not isinstance(name, str) or not name.strip():
                raise ValueError('模块名称不能为空')
            mid = module.get('id')
            if not isinstance(mid, str) or not mid.strip():
                mid = f'm{idx + 1}'
            mid = mid.strip()
            if mid in seen:
                raise ValueError('模块编号重复：' + mid)
            seen.add(mid)
            order = module.get('order', idx + 1)
            if type(order) is not int:
                raise ValueError('模块顺序不正确：' + mid)
            short_name = module.get('short_name') or module.get('shortName') or name.strip()
            summary = module.get('summary') or ''
            if not isinstance(short_name, str) or not isinstance(summary, str):
                raise ValueError('模块说明格式不正确：' + mid)
            clean.append(dict(
                id=mid, name=name.strip(), order=order,
                short_name=short_name, summary=summary))
        if not clean:
            clean = [dict(id='m1', name='基础模块', order=1, short_name='基础', summary='')]
        clean.sort(key=lambda m: (m['order'], m['id']))
        return clean

    def save_custom_domain(self, name, domain_id=None, tagline='', modules=None):
        with self.lock:
            if not isinstance(name, str) or not name.strip():
                raise ValueError('方向名称不能为空')
            name = name.strip()
            if tagline is None:
                tagline = ''
            if not isinstance(tagline, str):
                raise ValueError('方向简介格式不正确')
            tagline = tagline.strip()
            if domain_id is not None:
                if not isinstance(domain_id, str) or not domain_id.strip():
                    raise ValueError('无效方向编号')
                did = domain_id.strip()
                existing = self.domains.get(did)
                if existing is not None and not existing.get('isCustom'):
                    raise ValueError('内置学习方向不可修改：' + did)
            else:
                did = 'custom-' + uuid.uuid4().hex[:8]
                while did in self.domains:
                    did = 'custom-' + uuid.uuid4().hex[:8]
            clean_modules = self._normalize_modules(modules)
            now = int(time.time())
            existing_row = self.db.execute(
                'SELECT created_at FROM topic_custom_domains WHERE id=?', (did,)).fetchone()
            created_at = int(existing_row['created_at']) if existing_row else now
            with self.db:
                self.db.execute(
                    """INSERT INTO topic_custom_domains
                       (id,name,tagline,modules_json,created_at,updated_at)
                       VALUES (?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET
                         name=excluded.name, tagline=excluded.tagline,
                         modules_json=excluded.modules_json, updated_at=excluded.updated_at""",
                    (did, name, tagline,
                     json.dumps(clean_modules, ensure_ascii=False), created_at, now))
            self._load_custom_rows()
            self._apply_domains()
            self._reconcile_prefs()
            domain_rec = self.domains[did]
            summary = dict(
                id=did, domainId=did, name=name, tagline=tagline,
                modules=copy.deepcopy(clean_modules), isCustom=True,
                cardCount=len(domain_rec['cards']))
            return dict(
                domain=dict(summary), id=did, domainId=did, name=name,
                tagline=tagline, modules=copy.deepcopy(clean_modules), isCustom=True)

    def delete_custom_domain(self, domain_id):
        with self.lock:
            if not isinstance(domain_id, str) or not domain_id.strip():
                raise ValueError('无效方向编号')
            did = domain_id.strip()
            domain_rec = self.domains.get(did)
            if domain_rec is None:
                raise ValueError('未知学习方向：' + did)
            if not domain_rec.get('isCustom'):
                raise ValueError('仅可删除自定义学习方向')
            with self.db:
                self.db.execute('DELETE FROM topic_custom_cards WHERE domain=?', (did,))
                self.db.execute('DELETE FROM topic_custom_domains WHERE id=?', (did,))
            self._load_custom_rows()
            self._apply_domains()
            self._reconcile_prefs()
            return dict(deleted=did, id=did, domainId=did)

    def save_custom_card(self, data):
        with self.lock:
            if not isinstance(data, dict):
                raise ValueError('卡片数据格式不正确')
            did_raw = data.get('domain', data.get('domainId'))
            if did_raw is None or did_raw == '':
                did_raw = self.get_prefs()['domain']
            if not isinstance(did_raw, str) or did_raw.strip() not in self.domains:
                raise ValueError('未知学习方向：' + str(did_raw))
            did = did_raw.strip()
            domain_rec = self.domains[did]
            cid = data.get('id', data.get('cardId'))
            if cid is None or (isinstance(cid, str) and not cid.strip()):
                cid = 'custom-' + uuid.uuid4().hex[:8]
            if not isinstance(cid, str):
                raise ValueError('无效卡片编号')
            cid = cid.strip()
            if cid.startswith('topic:'):
                cid = cid[6:]
            previous = self._cards.get(cid)
            if previous and previous[0] != did:
                raise ValueError('卡片编号冲突：' + cid)
            existing_card = previous[1] if previous else None
            module_id = data.get('module_id', data.get('moduleId'))
            if module_id is None or (isinstance(module_id, str) and not module_id.strip()):
                if domain_rec['modules']:
                    module_id = domain_rec['modules'][0]['id']
            if not isinstance(module_id, str) or module_id.strip() not in domain_rec['_module_map']:
                raise ValueError('未知模块：' + str(module_id))
            module_id = module_id.strip()
            order_val = data.get('order')
            if type(order_val) is int:
                order = order_val
            elif (isinstance(order_val, str) and order_val.strip().lstrip('-').isdigit()):
                order = int(order_val.strip())
            elif existing_card is not None and type(existing_card.get('order')) is int:
                order = existing_card['order']
            else:
                order = max(
                    (card.get('order') for card in domain_rec['cards']
                     if type(card.get('order')) is int), default=0) + 1
            example = data.get('example')
            if not isinstance(example, dict) and ('bad' in data or 'good' in data):
                example = {'bad': data.get('bad', ''), 'good': data.get('good', '')}
            quiz_a_val = data.get('quiz_a', data.get('quizA'))
            quiz_b_val = data.get('quiz_b', data.get('quizB'))
            if quiz_a_val is None and quiz_b_val is not None:
                quiz_a_val = copy.deepcopy(quiz_b_val)
            if quiz_b_val is None and quiz_a_val is not None:
                quiz_b_val = copy.deepcopy(quiz_a_val)
            raw_card = {
                'id': cid,
                'domain': did,
                'module_id': module_id,
                'order': order,
                'code': str(data.get('code') or (existing_card or {}).get('code') or cid),
                'title': data.get('title'),
                'summary': data.get('summary', data.get('principle')),
                'gotcha': data.get('gotcha', data.get('pitfall')),
                'keywords': data.get('keywords') if data.get('keywords') is not None else [],
                'quiz_a': quiz_a_val,
                'quiz_b': quiz_b_val,
                'example': example if example is not None else {'bad': '', 'good': ''},
                'related_ids': data.get('related_ids', data.get('relatedIds')) or [],
            }
            validated = _validate_domain({
                'id': did, 'name': domain_rec['name'],
                'tagline': domain_rec.get('tagline', ''),
                'modules': copy.deepcopy(domain_rec['modules']),
                'cards': [raw_card],
            })
            clean_card = validated['cards'][0]
            now = int(time.time())
            with self.db:
                self.db.execute(
                    """INSERT INTO topic_custom_cards(id,domain,card_json,deleted,updated_at)
                       VALUES (?,?,?,0,?)
                       ON CONFLICT(id) DO UPDATE SET
                         domain=excluded.domain, card_json=excluded.card_json,
                         deleted=0, updated_at=excluded.updated_at""",
                    (cid, did, json.dumps(clean_card, ensure_ascii=False), now))
            self._load_custom_rows()
            self._apply_domains()
            updated_domain = self.domains[did]
            entry = self._cards.get(cid)
            if entry is None:
                raise ValueError('卡片保存失败')
            card_dict = self._card_dict(updated_domain, entry[1], now)
            prefs = self.get_prefs()
            module = prefs['moduleFilter']
            if prefs['domain'] != did or module not in updated_domain['_module_map']:
                module = 'all'
            response = dict(card_dict)
            response.update(
                card=card_dict,
                saved=True,
                summary=self._summary(updated_domain, module, now, None, prefs),
            )
            return response

    def delete_custom_card(self, card_id):
        with self.lock:
            if not isinstance(card_id, str) or not card_id.strip():
                raise ValueError('无效卡片编号')
            cid = card_id.strip()
            if cid.startswith('topic:'):
                cid = cid[6:]
            row = self._custom_card_rows.get(cid)
            if row is None or int(row.get('deleted') or 0):
                if cid not in self._cards:
                    raise ValueError('未找到卡片')
                raise ValueError('仅可删除自定义卡片')
            with self.db:
                self.db.execute(
                    'UPDATE topic_custom_cards SET deleted=1, updated_at=? WHERE id=?',
                    (int(time.time()), cid))
            self._load_custom_rows()
            self._apply_domains()
            reset = cid in self._cards
            return dict(deleted=cid, id=cid, reset=bool(reset))

    # -------------------------------------------------------- lint / import
    def _existing_card_ids_by_domain(self):
        return {
            did: {card['id'] for card in domain.get('cards', [])}
            for did, domain in self.domains.items()
        }

    def _lint_input(self, raw_input, fmt='auto', strict=False, sync_mode='replace'):
        return lint_topic_pack(
            raw_input, fmt=fmt, strict=bool(strict),
            builtin_ids=self.builtin_domain_ids(),
            existing_card_ids_by_domain=self._existing_card_ids_by_domain(),
            parse_markdown_fn=_parse_markdown_pack,
            sync_mode=sync_mode,
        )

    def validate_pack_input(self, raw_input, fmt='auto', strict=False,
                            sync_mode='replace') -> dict:
        with self.lock:
            report = self._lint_input(raw_input, fmt=fmt, strict=strict,
                                      sync_mode=sync_mode)
            return public_report(report)

    def reload_packs(self) -> dict:
        with self.lock:
            file_domains, overlays, skipped = self._scan_file_packs()
            self._file_domains = file_domains
            self._file_overlays = overlays
            self._load_custom_rows()
            self._apply_domains()
            self._reconcile_prefs()
            custom_ids = {row['id'] for row in self._custom_domain_rows}
            shadowed = [did for did in self._file_domains if did in custom_ids]
            return {
                'ok': True,
                'reloaded': True,
                'topicsDir': str(self.primary_topics_dir()),
                'fileDomains': [
                    {'id': domain['id'], 'name': domain['name'],
                     'cardCount': len(domain['cards'])}
                    for domain in self._file_domains.values()
                ],
                'skippedFiles': skipped,
                'shadowedDomains': shadowed,
                'totalDomains': len(self.domains),
            }

    def import_pack(self, raw_text, fmt='auto', strict=False, mode='replace'):
        with self.lock:
            if not isinstance(raw_text, (str, dict, list)):
                raise ValueError('导入内容需为 JSON 对象、JSON 字符串或 Markdown 文本')
            if isinstance(raw_text, str) and not raw_text.strip():
                raise ValueError('导入内容不能为空')
            if not isinstance(mode, str) or mode not in ('replace', 'merge'):
                raise ValueError('不支持的知识包同步模式：' + str(mode))
            report = self._lint_input(raw_text, fmt=fmt, strict=strict,
                                      sync_mode=mode)
            public = public_report(report)
            if not report['ok']:
                raise PackValidationError(
                    f"知识包校验未通过：{len(public['errors'])} 个错误，{len(public['warnings'])} 个告警",
                    report=public)
            domains = report.get('normalizedDomains') or []
            if not domains:
                raise PackValidationError('知识包未产生可入库的学习方向', report=public)
            import_owners = {}
            for domain in domains:
                did = domain['id']
                for card in domain['cards']:
                    cid = card['id']
                    owner = self._cards.get(cid)
                    if owner and owner[0] != did:
                        raise PackValidationError(
                            f'卡片编号已归属其他方向：{cid}（{owner[0]}）',
                            report=public)
                    prev = import_owners.get(cid)
                    if prev is not None and prev != did:
                        raise PackValidationError(
                            f'卡片编号在同一知识包内跨方向冲突：{cid}（{prev} / {did}）',
                            report=public)
                    import_owners[cid] = did
            now = int(time.time())
            saved = []
            total_cards = 0
            with self.db:
                for domain in domains:
                    did = domain['id']
                    if did in self._core_builtin_domains:
                        raise PackValidationError(
                            f'内置学习方向受只读保护，不能通过外部知识包覆盖：{did}',
                            report=public)
                    existing_row = self.db.execute(
                        'SELECT created_at FROM topic_custom_domains WHERE id=?',
                        (did,)).fetchone()
                    created_at = int(existing_row['created_at']) if existing_row else now
                    modules = domain['modules']
                    self.db.execute(
                        """INSERT INTO topic_custom_domains
                           (id,name,tagline,modules_json,created_at,updated_at)
                           VALUES (?,?,?,?,?,?)
                           ON CONFLICT(id) DO UPDATE SET
                             name=excluded.name, tagline=excluded.tagline,
                             modules_json=excluded.modules_json,
                             updated_at=excluded.updated_at""",
                        (did, domain['name'], domain.get('tagline', ''),
                         json.dumps(modules, ensure_ascii=False), created_at, now))
                    card_ids = [card['id'] for card in domain['cards']]
                    if mode == 'replace':
                        if card_ids:
                            placeholders = ','.join('?' for _ in card_ids)
                            self.db.execute(
                                'DELETE FROM topic_custom_cards WHERE domain=? '
                                f'AND id NOT IN ({placeholders})',
                                (did, *card_ids))
                        else:
                            self.db.execute(
                                'DELETE FROM topic_custom_cards WHERE domain=?', (did,))
                    for card in domain['cards']:
                        self.db.execute(
                            """INSERT INTO topic_custom_cards(id,domain,card_json,deleted,updated_at)
                               VALUES (?,?,?,0,?)
                               ON CONFLICT(id) DO UPDATE SET
                                 domain=excluded.domain, card_json=excluded.card_json,
                                 deleted=0, updated_at=excluded.updated_at""",
                            (card['id'], did,
                             json.dumps(card, ensure_ascii=False), now))
                        note_text = card.get('note')
                        if isinstance(note_text, str) and note_text.strip():
                            self.db.execute(
                                """INSERT INTO topic_notes(card_id,note,updated_at)
                                   VALUES (?,?,?)
                                   ON CONFLICT(card_id) DO UPDATE SET
                                     note=excluded.note, updated_at=excluded.updated_at
                                   WHERE TRIM(COALESCE(topic_notes.note, '')) = ''""",
                                (card['id'], note_text.strip(), now))
                        total_cards += 1
                    saved.append(dict(
                        id=did, name=domain['name'], cardCount=len(domain['cards'])))
            self._load_custom_rows()
            self._apply_domains()
            self._reconcile_prefs()
            fmt_out = 'json' if report.get('format') == 'json' else 'markdown'
            return dict(
                format=fmt_out,
                domains=saved,
                domainIds=[item['id'] for item in saved],
                count=total_cards,
                cards=total_cards,
                mode=mode,
                strict=bool(strict),
                warnings=public['warnings'],
                report=public,
            )

    def export_pack(self, domain=None, scope='all', fmt='md'):
        with self.lock:
            if not isinstance(scope, str) or scope.strip() not in (
                    'all', 'weak', 'starred', 'noted'):
                raise ValueError('不支持的导出范围：' + str(scope))
            scope = scope.strip()
            fmt_norm = (fmt or 'md').strip().lower() if isinstance(fmt, str) else 'md'
            if fmt_norm not in ('md', 'anki', 'json'):
                raise ValueError('不支持的导出格式：' + str(fmt))
            if domain is None:
                domain_ids = [self.get_prefs()['domain']]
            elif isinstance(domain, str) and domain in ('all', ''):
                domain_ids = list(self.domains)
            else:
                self._require_domain(domain)
                domain_ids = [domain]
            now = int(time.time())
            progress = self._progress_rows()
            exported = []
            for did in domain_ids:
                dom = self.domains[did]
                selected = []
                for raw_card in dom['cards']:
                    card = self._card_dict(dom, raw_card, now, progress)
                    if scope == 'weak' and not card['isWeak']:
                        continue
                    if scope == 'starred' and not card['starred']:
                        continue
                    if scope == 'noted' and not (card.get('note') or '').strip():
                        continue
                    selected.append((raw_card, card))
                exported.append((dom, selected))
            if fmt_norm == 'json':
                payload = {
                    'version': 1, 'scope': scope, 'format': 'json',
                    'exportedAt': now, 'domains': [],
                }
                for dom, selected in exported:
                    cards_out = []
                    for raw_card, card in selected:
                        cards_out.append({
                            'id': raw_card['id'],
                            'domain': dom['id'],
                            'module_id': raw_card['module_id'],
                            'order': raw_card.get('order', 0),
                            'code': raw_card.get('code', ''),
                            'title': raw_card.get('title', ''),
                            'summary': raw_card.get('summary', ''),
                            'gotcha': raw_card.get('gotcha', ''),
                            'example': copy.deepcopy(
                                raw_card.get('example') or {'bad': '', 'good': ''}),
                            'related_ids': list(raw_card.get('related_ids') or []),
                            'keywords': copy.deepcopy(raw_card.get('keywords') or []),
                            'quiz_a': copy.deepcopy(raw_card.get('quiz_a')),
                            'quiz_b': copy.deepcopy(raw_card.get('quiz_b')),
                            'note': card.get('note', ''),
                            'stageLabel': card.get('stageLabel', ''),
                            'mastered': bool(card.get('mastered')),
                            'starred': bool(card.get('starred')),
                            'isWeak': bool(card.get('isWeak')),
                            'wrongCount': int(card.get('wrongCount') or 0),
                        })
                    payload['domains'].append({
                        'id': dom['id'], 'name': dom.get('name', ''),
                        'tagline': dom.get('tagline', ''),
                        'isCustom': bool(dom.get('isCustom')),
                        'modules': copy.deepcopy(dom['modules']),
                        'cards': cards_out,
                    })
                body = json.dumps(payload, ensure_ascii=False, indent=2).encode('utf-8')
                return body, 'application/json', 'json'
            if fmt_norm == 'anki':
                lines = ['#separator:tab', '#html:false', '#columns:Front\tBack']

                def clean_cell(value):
                    return re.sub(r'[\t\r\n]+', ' ', str(value or '')).strip()

                for dom, selected in exported:
                    for raw_card, card in selected:
                        back_parts = [
                            card.get('summary', ''),
                            '避坑：' + card.get('gotcha', ''),
                        ]
                        example = card.get('example') or {}
                        if example.get('bad'):
                            back_parts.append('反例：' + str(example['bad']))
                        if example.get('good'):
                            back_parts.append('正解：' + str(example['good']))
                        keywords = card.get('keywords') or []
                        if keywords:
                            back_parts.append('关键词：' + '；'.join(
                                f"{kw.get('term', '')}：{kw.get('def', '')}"
                                for kw in keywords))
                        if (card.get('note') or '').strip():
                            back_parts.append('笔记：' + card['note'])
                        active = card.get('activeQuiz') or {}
                        if active:
                            options_text = ' '.join(
                                f"{opt.get('key', '')}. {opt.get('text', '')}"
                                for opt in (active.get('options') or []))
                            back_parts.append(
                                '自测：' + str(active.get('stem', '')) + ' ' +
                                options_text + ' 答案：' + str(active.get('answer', '')))
                        front = card.get('title', '')
                        lines.append(clean_cell(front) + '\t' + clean_cell('<br>'.join(back_parts)))
                body = ('\n'.join(lines) + '\n').encode('utf-8')
                return body, 'text/tab-separated-values; charset=utf-8', 'txt'
            lines = []
            for dom, selected in exported:
                lines.append(f"# 方向：{dom.get('name', '')}")
                if dom.get('tagline'):
                    lines.append('')
                    lines.append(f"> {_inline_text(dom['tagline'])}")
                lines.append('')
                by_module = {}
                for raw_card, card in selected:
                    by_module.setdefault(raw_card['module_id'], []).append((raw_card, card))
                for module in dom['modules']:
                    module_cards = by_module.get(module['id']) or []
                    if not module_cards:
                        continue
                    lines.append(f"## 模块：{module['name']}")
                    lines.append('')
                    for raw_card, card in module_cards:
                        lines.append(f"### {raw_card['title']}")
                        lines.append('')
                        lines.append(f"- 编号：{raw_card.get('code', '')}")
                        lines.append(f"- 原理：{_inline_text(raw_card.get('summary', ''))}")
                        lines.append(f"- 避坑：{_inline_text(raw_card.get('gotcha', ''))}")
                        example = raw_card.get('example') or {}
                        if example.get('bad'):
                            lines.append(f"- 反例：{_inline_text(example['bad'])}")
                        if example.get('good'):
                            lines.append(f"- 正解：{_inline_text(example['good'])}")
                        keywords = raw_card.get('keywords') or []
                        if keywords:
                            keyword_text = '；'.join(
                                f"{kw.get('term', '')}：{kw.get('def', '')}"
                                for kw in keywords)
                            lines.append(f"- 关键词：{_inline_text(keyword_text)}")
                        if (card.get('note') or '').strip():
                            lines.append(f"- 笔记：{_inline_text(card['note'])}")
                        for quiz_key, label in (('quiz_a', 'A'), ('quiz_b', 'B')):
                            quiz = raw_card.get(quiz_key)
                            if not isinstance(quiz, dict):
                                continue
                            lines.append(
                                f"- 提问{label}：{_inline_text(quiz.get('stem', ''))}")
                            for opt in quiz.get('options') or []:
                                lines.append(
                                    f"  - {opt.get('key', '')}. {_inline_text(opt.get('text', ''))}")
                            lines.append(f"  - 答案：{quiz.get('answer', '')}")
                            lines.append(
                                f"  - 解析：{_inline_text(quiz.get('explain', ''))}")
                        lines.append('')
            body = ('\n'.join(lines).rstrip() + '\n').encode('utf-8')
            return body, 'text/markdown', 'md'
