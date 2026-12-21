#!/usr/bin/env python3
"""主观记忆记录（records.json）与客观世界事实（world_facts.json）管理模块。

实现任务书 M1–M4 的核心存储、校验、说谎建模、一致性裁决、source_refs 回滚、
三车道 RRF 召回打分及注入解释追踪。
"""
from __future__ import annotations

import contextlib
import contextvars
import copy
import functools
import hashlib
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

try:
    from .atomic_io import atomic_write_json
    from .fact_retrieval import _norm as _fr_norm, _tokens as _fr_tokens, retrieve as _fr_retrieve
    from .model_config import load_runtime_config
    from .name_sanitizer import protagonist_names
    from .paths import character_source_root, resolve_session_dir
except ImportError:
    from atomic_io import atomic_write_json
    from fact_retrieval import _norm as _fr_norm, _tokens as _fr_tokens, retrieve as _fr_retrieve
    from model_config import load_runtime_config
    from name_sanitizer import protagonist_names
    from paths import character_source_root, resolve_session_dir

logger = logging.getLogger(__name__)

_RECORDS_LOCK = threading.RLock()

KNOWLEDGE_SOURCES: tuple[str, ...] = (
    'witnessed',
    'told',
    'read',
    'inferred',
    'rumor',
    'false_belief',
)

DEFAULT_CERTAINTY: dict[str, float] = {
    'witnessed': 0.95,
    'read': 0.80,
    'told': 0.70,
    'inferred': 0.45,
    'rumor': 0.30,
    'false_belief': 0.70,
}

AUTHORITY_RANK: dict[str, int] = {
    'card': 4,
    'lorebook': 3,
    'player_correction': 2,
    'inferred': 1,
}

_PROTAGONIST_ALIASES = {'主角', '你', '玩家', 'protagonist'}

# facts 里「某人说的话」的兼职识别：说话者标记 + 常见说动词。
_SPEECH_FALLBACK_RE = re.compile(
    r'^([^，。：:]{1,12}?)(?:压低声音|低声|小声|悄声)?'
    # G2：排除规则只针对「说」（说服/说明/说笑/说情/说话/说道理/说道谢）
    # 与「表示」（表示出）；「说道」作为整体动词不受影响，其他动词后接「道」照常命中。
    r'(告知|声称|说道(?!理|谢)|称|自称|自述|说(?![服明笑情话理道])|否认|叮嘱|透露|表示(?!出)|坦言)'
)

# F2：兜底命中时剥掉的动作词尾巴（老掌柜摇头否认 → 老掌柜）
_SPEECH_ACTION_SUFFIXES: tuple[str, ...] = ('摇头', '点头', '冷笑', '低头')

# H3：兜底正则把「陆小环对老掌柜」整段当说话者，需在第一个介词处切开
_SPEECH_RECIPIENT_MARKS: tuple[str, ...] = ('对', '向', '朝', '跟', '冲')


def _speech_speaker_prefix(raw_name: str) -> str:
    """取第一个「对/向/朝/跟/冲」之前的部分作说话者（不再往后包含听者）。"""
    text = str(raw_name or '').strip()
    if not text:
        return ''
    cut = len(text)
    for mark in _SPEECH_RECIPIENT_MARKS:
        pos = text.find(mark)
        if pos != -1 and pos < cut:
            cut = pos
    return text[:cut].strip()


_NON_NEGATION_WORDS: tuple[str, ...] = (
    '非常', '无非', '除非', '莫非', '是非', '出没', '埋没',
    '没想到', '没过多久', '没多久', '不由得', '不禁', '不得不',
)

# H5-1：只用于 retracted 极性判定的额外剔词（“天没亮”“没了”“没影”里的单字“没”不是否定）。
_RETRACTED_NON_NEGATION_PHRASES: tuple[str, ...] = ('天没亮', '没了', '没影')

_NEGATION_TOKENS: tuple[str, ...] = (
    '不需要', '不用', '不必', '无需', '并不', '不知道', '不认识', '不在',
    '不是', '并非', '没有', '没', '从未', '不可能', '不会', '不能',
    '假的', '伪造', '不存在', '无毒', '未死', '无关', '非',
)

_NUM_EXCLUDE_PREFIXES: tuple[str, ...] = (
    '一时', '一直', '一样', '一下', '一起', '万一', '十分',
)

_RANK_MARKERS: tuple[str, ...] = (
    '由高到低', '由低到高', '等级', '品阶', '排序', '排名',
)

_ANTONYM_PAIRS: tuple[tuple[str, str], ...] = (
    ('已死', '活着'),
    ('死了', '活着'),
    ('身亡', '活着'),
    ('有毒', '无毒'),
    ('有毒', '没有毒'),
    ('真的', '假的'),
    ('真', '假'),
    ('是', '不是'),
    ('有', '没有'),
    ('在', '不在'),
    ('能', '不能'),
    ('会', '不会'),
    ('认识', '不认识'),
    ('知情', '不知情'),
)


def is_records_enabled() -> bool:
    """读取 config 中的 memory.records_enabled 开关，默认 False。"""
    try:
        cfg = load_runtime_config() or {}
        mem = cfg.get('memory', {}) or {}
        return bool(mem.get('records_enabled', False))
    except Exception:
        return False


def is_conflict_downgrade_enabled() -> bool:
    """读取 config 中的 memory.conflict_downgrade 开关，默认 False（只标记不降级）。"""
    try:
        cfg = load_runtime_config() or {}
        mem = cfg.get('memory', {}) or {}
        return bool(mem.get('conflict_downgrade', False))
    except Exception:
        return False


def is_supersede_enabled() -> bool:
    """读取 config 中的 memory.supersede_enabled 开关，默认 False（retracted 只解析不生效）。"""
    try:
        cfg = load_runtime_config() or {}
        mem = cfg.get('memory', {}) or {}
        return bool(mem.get('supersede_enabled', False))
    except Exception:
        return False


def get_extract_limits() -> tuple[int, int]:
    """读取每轮抽取上限 (extract_max_facts, extract_max_told)，默认 (6, 4)。"""
    try:
        cfg = load_runtime_config() or {}
        mem = cfg.get('memory', {}) or {}
        raw_facts = mem.get('extract_max_facts', 6)
        raw_told = mem.get('extract_max_told', 4)
        max_facts = max(0, int(6 if raw_facts is None else raw_facts))
        max_told = max(0, int(4 if raw_told is None else raw_told))
        return max_facts, max_told
    except Exception:
        return 6, 4


def _memory_dir(session_id: str) -> Path:
    d = resolve_session_dir(session_id, create=True) / 'memory'
    d.mkdir(parents=True, exist_ok=True)
    return d


def records_path(session_id: str) -> Path:
    return _memory_dir(session_id) / 'records.json'


def world_facts_path(session_id: str) -> Path:
    return _memory_dir(session_id) / 'world_facts.json'


def _short_hash(seed: str) -> str:
    return hashlib.sha1(seed.encode('utf-8')).hexdigest()[:10]


def make_record_id(owner: str, content: str, source: str, turn: int, salt: str = '') -> str:
    return 'rec_' + _short_hash(f'{owner}|{source}|{turn}|{content}|{salt}')


def make_fact_id(authority: str, content: str, salt: str = '') -> str:
    return 'fact_' + _short_hash(f'{authority}|{content}|{salt}')


# 一次入口调用（recall / ingest / load / save）内解析一次主角别名。
# 用 ContextVar 承载「本次调用」的快照：不跨调用常驻，嵌套调用复用外层快照，
# 每次入口都重新读取当前角色，因此切换角色后下一次调用立即生效。
_PROTAGONIST_SCOPE: contextvars.ContextVar[Optional[frozenset[str]]] = contextvars.ContextVar(
    'memory_records_protagonist_scope', default=None,
)


@contextlib.contextmanager
def _protagonist_scope():
    if _PROTAGONIST_SCOPE.get() is not None:
        yield  # 嵌套调用：复用外层快照，不重复读盘
        return
    try:
        names = frozenset(protagonist_names())
    except Exception:
        names = frozenset()
    token = _PROTAGONIST_SCOPE.set(names)
    try:
        yield
    finally:
        _PROTAGONIST_SCOPE.reset(token)


def _scoped_protagonists(fn):
    """入口装饰器：整次调用共用一个主角别名快照。"""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _protagonist_scope():
            return fn(*args, **kwargs)
    return wrapper


def is_protagonist_alias(name: str) -> bool:
    clean = str(name or '').strip()
    if not clean:
        return False
    if clean in _PROTAGONIST_ALIASES or clean.lower() == 'protagonist':
        return True
    scoped = _PROTAGONIST_SCOPE.get()
    if scoped is not None:
        return clean in scoped
    try:
        return clean in protagonist_names()
    except Exception:
        return False


def canonical_owner(name: str) -> str:
    clean = str(name or '').strip()
    if not clean:
        return ''
    if is_protagonist_alias(clean):
        return '主角'
    return clean


def _normalize_about(about: Any) -> list[str]:
    if not isinstance(about, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in about:
        s = str(item or '').strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _normalize_truth(val: Any) -> bool | str:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low == 'true':
            return True
        if low == 'false':
            return False
    return 'unknown'


def _normalize_certainty(val: Any, source: str) -> float:
    if val is None:
        return DEFAULT_CERTAINTY.get(source, 0.5)
    try:
        num = float(val)
        return max(0.0, min(1.0, round(num, 4)))
    except (TypeError, ValueError):
        return DEFAULT_CERTAINTY.get(source, 0.5)


def _normalize_record(raw: dict) -> dict:
    source = str(raw.get('knowledge_source', 'inferred') or 'inferred').strip()
    if source not in KNOWLEDGE_SOURCES:
        source = 'inferred'
    return {
        'id': str(raw.get('id', '') or ''),
        'owner': canonical_owner(str(raw.get('owner', '') or '')),
        'about': _normalize_about(raw.get('about', [])),
        'content': str(raw.get('content', '') or '').strip(),
        'knowledge_source': source,
        'certainty': _normalize_certainty(raw.get('certainty'), source),
        'truth': _normalize_truth(raw.get('truth', 'unknown')),
        'told_by': str(raw.get('told_by', '') or '').strip(),
        'lie_ref': str(raw.get('lie_ref', '') or '').strip(),
        'source_refs': list(raw.get('source_refs', []) or []),
        'created_turn': int(raw.get('created_turn', 0) or 0),
        'last_hit_turn': int(raw.get('last_hit_turn', 0) or 0),
        'importance': _normalize_certainty(raw.get('importance', 0.5), 'inferred') if raw.get('importance') is not None else 0.5,
        'pinned': bool(raw.get('pinned', False)),
        'pin_when_present': bool(raw.get('pin_when_present', False)),
        'flagged_wrong': bool(raw.get('flagged_wrong', False)),
        'conflict_with': str(raw.get('conflict_with', '') or '').strip(),
        'conflict_reason': str(raw.get('conflict_reason', '') or '').strip(),
        'lie_reason': str(raw.get('lie_reason', '') or '').strip(),
        'origin': str(raw.get('origin', '') or '').strip(),
        'secret_group_id': str(raw.get('secret_group_id', '') or '').strip(),
        'secret_role': str(raw.get('secret_role', '') or '').strip(),
        'superseded_turn': int(raw.get('superseded_turn', 0) or 0),
        'superseded_ref': str(raw.get('superseded_ref', '') or '').strip(),
        'superseded_reason': str(raw.get('superseded_reason', '') or '').strip(),
        'flagged_wrong': bool(raw.get('flagged_wrong', False)),
        'active': bool(raw.get('active', True)),
    }


def _normalize_world_fact(raw: dict) -> dict:
    auth = str(raw.get('authority', 'inferred') or 'inferred').strip()
    if auth not in AUTHORITY_RANK:
        auth = 'inferred'
    return {
        'id': str(raw.get('id', '') or ''),
        'content': str(raw.get('content', '') or '').strip(),
        'about': _normalize_about(raw.get('about', [])),
        'authority': auth,
        'said_by': canonical_owner(str(raw.get('said_by', '') or '').strip()),
        'source_refs': list(raw.get('source_refs', []) or []),
        'conflict_with': str(raw.get('conflict_with', '') or '').strip(),
        'conflict_reason': str(raw.get('conflict_reason', '') or '').strip(),
        'origin': str(raw.get('origin', '') or '').strip(),
        'secret_group_id': str(raw.get('secret_group_id', '') or '').strip(),
        'superseded_turn': int(raw.get('superseded_turn', 0) or 0),
        'superseded_ref': str(raw.get('superseded_ref', '') or '').strip(),
        'superseded_reason': str(raw.get('superseded_reason', '') or '').strip(),
        'flagged_wrong': bool(raw.get('flagged_wrong', False)),
        'active': bool(raw.get('active', True)),
    }


# ---------------------------------------------------------------------------
# 存储读写 (atomic_io)
# ---------------------------------------------------------------------------

@_scoped_protagonists
def load_records_store(session_id: str) -> dict:
    path = records_path(session_id)
    default = {'version': 1, 'items': [], 'migrated_secrets': False, 'notices': []}
    if not path.exists():
        return default
    with _RECORDS_LOCK:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                items = [_normalize_record(it) for it in (data.get('items') or []) if isinstance(it, dict) and it.get('content')]
                notices = [n for n in (data.get('notices') or []) if isinstance(n, dict)]
                return {
                    'version': int(data.get('version', 1) or 1),
                    'items': items,
                    'migrated_secrets': bool(data.get('migrated_secrets', False)),
                    'notices': notices,
                }
        except Exception:
            logger.warning('Failed to load records.json from %s', path)
    return default


@_scoped_protagonists
def save_records_store(session_id: str, store: dict) -> None:
    path = records_path(session_id)
    payload = {
        'version': int(store.get('version', 1) or 1),
        'items': [_normalize_record(it) for it in (store.get('items') or []) if isinstance(it, dict) and it.get('content')],
        'migrated_secrets': bool(store.get('migrated_secrets', False)),
        'notices': list(store.get('notices') or []),
    }
    with _RECORDS_LOCK:
        atomic_write_json(path, payload)


def load_records(session_id: str) -> list[dict]:
    return load_records_store(session_id)['items']


def load_world_facts_store(session_id: str) -> dict:
    path = world_facts_path(session_id)
    default = {'version': 1, 'items': []}
    if not path.exists():
        return default
    with _RECORDS_LOCK:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                items = [_normalize_world_fact(it) for it in (data.get('items') or []) if isinstance(it, dict) and it.get('content')]
                return {'version': int(data.get('version', 1) or 1), 'items': items}
        except Exception:
            logger.warning('Failed to load world_facts.json from %s', path)
    return default


def save_world_facts_store(session_id: str, store: dict) -> None:
    path = world_facts_path(session_id)
    payload = {
        'version': int(store.get('version', 1) or 1),
        'items': [_normalize_world_fact(it) for it in (store.get('items') or []) if isinstance(it, dict) and it.get('content')],
    }
    with _RECORDS_LOCK:
        atomic_write_json(path, payload)


def load_world_facts(session_id: str) -> list[dict]:
    return load_world_facts_store(session_id)['items']


def append_notice(session_id: str, notice: dict) -> None:
    with _RECORDS_LOCK:
        store = load_records_store(session_id)
        notices = list(store.get('notices', []))
        notices.append({**notice, 'timestamp': int(time.time() * 1000)})
        store['notices'] = notices[-50:]
        save_records_store(session_id, store)


# ---------------------------------------------------------------------------
# 一致性裁决与冲突检测（纯规则，不额外调用模型）
# ---------------------------------------------------------------------------

def _mask_non_negations(text: str) -> str:
    cleaned = str(text or '')
    for w in _NON_NEGATION_WORDS:
        cleaned = cleaned.replace(w, '')
    return cleaned


def _strip_negations(text: str) -> str:
    cleaned = _mask_non_negations(text)
    for tok in _NEGATION_TOKENS:
        cleaned = cleaned.replace(tok, '')
    return re.sub(r'[\s，。！？、；：“”"\'（）()]+', '', cleaned)


def _extract_cjk_bigrams(text: str) -> set[str]:
    clean = re.sub(r'[\s，。！？、；：“”"\'（）()]+', '', text)
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def _bigram_overlap(text_a: str, text_b: str) -> float:
    """按较短一方的二字组集合计算重叠比例（0.0–1.0）。"""
    a = _extract_cjk_bigrams(_fr_norm(str(text_a or '')))
    b = _extract_cjk_bigrams(_fr_norm(str(text_b or '')))
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _has_negation_marker(text: str) -> bool:
    return any(tok in text for tok in _NEGATION_TOKENS)


def _split_sentences(text: str) -> list[str]:
    """将长条目切分为独立句子，避免长段落内无关否定词造成误判。"""
    try:
        try:
            from world_builder import _split_lore_blocks
        except ImportError:
            from .world_builder import _split_lore_blocks
        blocks = [blk_text for _, blk_text in _split_lore_blocks(text)]
    except Exception:
        blocks = [str(text or '')]

    sentences: list[str] = []
    for blk in blocks:
        for part in re.split(r'(?<=[。！？!?；;\n])|(?<=\.)\s*', str(blk or '')):
            s = part.strip()
            if len(s) >= 4:
                sentences.append(s)
    return sentences


def _negated_targets(text: str) -> list[tuple[str, str]]:
    """提取否定词及其后紧邻的被否定片段（先剔除非否定用法，最多 10 字）。"""
    masked = _mask_non_negations(text)
    out: list[tuple[str, str]] = []
    for tok in _NEGATION_TOKENS:
        start = 0
        while True:
            idx = masked.find(tok, start)
            if idx < 0:
                break
            tail = re.split(r'[，。！？、；：“”"\'（）()\s]', masked[idx + len(tok):], maxsplit=1)[0][:10]
            if tail:
                out.append((tok, tail))
            start = idx + len(tok)
    return out


_CN_NUM_MAP: dict[str, int] = {
    '零': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
    '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10,
}

_NUM_NOUN_RE = re.compile(
    r'([0-9]+|[零一二两三四五六七八九十]+)\s*([个名位种大条层座家次重颗把件页股道])?\s*([\u4e00-\u9fff]{2,5})'
)
_ARROW_SEQ_RE = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]+(?:\s*(?:→|->)\s*[\u4e00-\u9fffA-Za-z0-9]+)+')


def _parse_num_token(tok: str) -> int | None:
    s = str(tok or '').strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s in _CN_NUM_MAP:
        return _CN_NUM_MAP[s]
    if s.startswith('十') and len(s) == 2 and s[1] in _CN_NUM_MAP:
        return 10 + _CN_NUM_MAP[s[1]]
    if len(s) == 2 and s[1] == '十' and s[0] in _CN_NUM_MAP:
        return _CN_NUM_MAP[s[0]] * 10
    if len(s) == 3 and s[1] == '十' and s[0] in _CN_NUM_MAP and s[2] in _CN_NUM_MAP:
        return _CN_NUM_MAP[s[0]] * 10 + _CN_NUM_MAP[s[2]]
    return None


def _extract_num_nouns(text: str) -> dict[str, int]:
    """提取文本中的「数量词 + 名词」映射，排除序数（第N）与固定副词搭配。"""
    s = str(text or '')
    out: dict[str, int] = {}
    for m in _NUM_NOUN_RE.finditer(s):
        if m.start() > 0 and s[m.start() - 1] == '第':
            continue
        matched_span = m.group(0)
        if any(matched_span.startswith(p) for p in _NUM_EXCLUDE_PREFIXES):
            continue
        num = _parse_num_token(m.group(1))
        if num is None:
            continue
        noun = m.group(3)
        if noun:
            out[noun] = num
    return out


def _extract_arrow_sequences(text: str) -> list[list[str]]:
    """仅当文本含排序/等级标记时，提取「A→B→C」序列并按方向归一化。"""
    s = str(text or '')
    if not any(m in s for m in _RANK_MARKERS):
        return []
    seqs: list[list[str]] = []
    reverse_dir = ('由低到高' in s) and ('由高到低' not in s)
    for m in _ARROW_SEQ_RE.finditer(s):
        parts = [p.strip() for p in re.split(r'\s*(?:→|->)\s*', m.group(0)) if p.strip()]
        if len(parts) >= 2:
            if reverse_dir:
                parts = list(reversed(parts))
            seqs.append(parts)
    return seqs


def _detect_clause_conflict(a: str, b: str) -> str:
    """在单分句级别检测反义词对或单边否定冲突。"""
    stem_a = _extract_cjk_bigrams(_strip_negations(a))
    stem_b = _extract_cjk_bigrams(_strip_negations(b))
    if not stem_a or not stem_b:
        return ''
    inter = stem_a & stem_b
    min_len = min(len(stem_a), len(stem_b))
    overlap_ratio = len(inter) / min_len if min_len else 0.0
    if len(inter) < 2 or overlap_ratio < 0.45:
        return ''

    # 1. 反义词对检测
    for pos, neg in _ANTONYM_PAIRS:
        if (pos in a and neg in b and pos not in b) or (pos in b and neg in a and pos not in a):
            core_a = _extract_cjk_bigrams(_strip_negations(a.replace(pos, '').replace(neg, '')))
            core_b = _extract_cjk_bigrams(_strip_negations(b.replace(pos, '').replace(neg, '')))
            if len(core_a & core_b) >= 2:
                return f'反义词对({pos}/{neg})'

    # 2. 否定词仅出现在一方，且否定词后的目标片段与另一方重叠
    neg_a = _negated_targets(a)
    neg_b = _negated_targets(b)
    if bool(neg_a) != bool(neg_b):
        neg_list = neg_a if neg_a else neg_b
        other_text = b if neg_a else a
        other_bigrams = _extract_cjk_bigrams(other_text)
        for tok, target in neg_list:
            t_bigrams = _extract_cjk_bigrams(target)
            if (t_bigrams and (t_bigrams & other_bigrams)) or (len(target) == 1 and target in other_text):
                return f'否定词({tok})作用于重叠片段({target})'

    return ''


def detect_conflict_detail(text_a: str, text_b: str, about_a: list[str] | None = None, about_b: list[str] | None = None) -> str:
    """精确冲突判定：支持分句重叠、数量词冲突与序列排序冲突。

    返回命中的理由字符串；无冲突返回空字符串。
    """
    a = str(text_a or '').strip()
    b = str(text_b or '').strip()
    if not a or not b or a == b:
        return ''

    set_a = {x.strip() for x in (about_a or []) if str(x or '').strip()}
    set_b = {x.strip() for x in (about_b or []) if str(x or '').strip()}
    if set_a and set_b and not (set_a & set_b):
        return ''

    # 1. 序列排序冲突（A→B→C）
    seqs_a = _extract_arrow_sequences(a)
    seqs_b = _extract_arrow_sequences(b)
    if seqs_a and seqs_b:
        for sa in seqs_a:
            for sb in seqs_b:
                common = [x for x in sa if x in sb]
                if len(common) >= 2:
                    pos_b = [sb.index(x) for x in common]
                    if pos_b != sorted(pos_b):
                        return f'序列顺序冲突({"→".join(common)} vs {"→".join(sb)})'

    # 2. 数量词冲突（同名词前数量词不同，需两句有基础上下文重叠）
    nums_a = _extract_num_nouns(a)
    nums_b = _extract_num_nouns(b)
    if nums_a and nums_b:
        full_stem_a = _extract_cjk_bigrams(_strip_negations(a))
        full_stem_b = _extract_cjk_bigrams(_strip_negations(b))
        if len(full_stem_a & full_stem_b) >= 2:
            for noun_a, val_a in nums_a.items():
                val_b = nums_b.get(noun_a)
                if val_b is not None and val_a != val_b:
                    return f'数量词冲突({noun_a}: {val_a} vs {val_b})'

    # 3. 逗号分句级否定/反义冲突
    clauses_a = [c.strip() for c in re.split(r'[，,；;]+', a) if len(c.strip()) >= 3] or [a]
    clauses_b = [c.strip() for c in re.split(r'[，,；;]+', b) if len(c.strip()) >= 3] or [b]
    for ca in clauses_a:
        for cb in clauses_b:
            reason = _detect_clause_conflict(ca, cb)
            if reason:
                return reason

    return ''


def is_conflicting_content(text_a: str, text_b: str, about_a: list[str] | None = None, about_b: list[str] | None = None) -> bool:
    return bool(detect_conflict_detail(text_a, text_b, about_a, about_b))


def load_baseline_authority_facts(source_root: Path | None = None) -> list[dict]:
    """只读读取角色卡、世界书与已锁定 world-bible 中的高权威事实（card / lorebook）。"""
    root = source_root or character_source_root()
    out: list[dict] = []

    # 1. 已锁定或含 card 来源的 world-bible.json
    wb_path = root / 'world-bible.json'
    if wb_path.exists():
        try:
            wb = json.loads(wb_path.read_text(encoding='utf-8'))
            if isinstance(wb, dict):
                locked = bool(wb.get('locked', False))
                sections = wb.get('sections', {}) or {}
                for sec_name, entries in sections.items():
                    if not isinstance(entries, list):
                        continue
                    for entry in entries:
                        if not isinstance(entry, dict):
                            continue
                        text = str(entry.get('text', '') or '').strip()
                        if not text:
                            continue
                        src = str(entry.get('source', '') or '').strip()
                        if src in {'card', 'user'}:
                            auth = 'card'
                        elif locked or src == 'lorebook':
                            auth = 'lorebook'
                        else:
                            continue
                        about_wb = [str(entry.get('title', '') or '').strip()] if entry.get('title') else []
                        for s_idx, sent in enumerate(_split_sentences(text)):
                            out.append({
                                'id': f'fact_wb_{_short_hash(sec_name + ":" + str(s_idx) + ":" + sent)}',
                                'content': sent,
                                'about': about_wb,
                                'authority': auth,
                                'source_refs': [],
                            })
        except Exception:
            logger.debug('Failed to read world-bible.json for authority baseline', exc_info=True)

    # 2. lorebook.json 中 enabled 条目（按句切分）
    lb_path = root / 'lorebook.json'
    if lb_path.exists():
        try:
            lb = json.loads(lb_path.read_text(encoding='utf-8'))
            entries = lb.get('entries', []) if isinstance(lb, dict) else (lb if isinstance(lb, list) else [])
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                if entry.get('enabled', True) is False:
                    continue
                content = str(entry.get('content', '') or '').strip()
                if not content:
                    continue
                keys = [str(k).strip() for k in (entry.get('keys') or []) if str(k).strip()]
                for s_idx, sent in enumerate(_split_sentences(content)):
                    out.append({
                        'id': f'fact_lb_{_short_hash(str(s_idx) + ":" + sent)}',
                        'content': sent,
                        'about': keys[:6],
                        'authority': 'lorebook',
                        'source_refs': [],
                    })
        except Exception:
            logger.debug('Failed to read lorebook.json for authority baseline', exc_info=True)

    # 3. character-data.json（角色卡文本，按句切分）
    cd_path = root / 'character-data.json'
    if cd_path.exists():
        try:
            cd = json.loads(cd_path.read_text(encoding='utf-8'))
            if isinstance(cd, dict):
                card_name = str(cd.get('name', '') or '').strip()
                card_about = [card_name] if card_name else []
                for field in ('description', 'personality', 'scenario', 'world_rules'):
                    val = cd.get(field)
                    raw_text = '\n'.join(str(x) for x in val) if isinstance(val, list) else str(val or '')
                    for s_idx, sent in enumerate(_split_sentences(raw_text)):
                        out.append({
                            'id': f'fact_cd_{_short_hash(field + ":" + str(s_idx) + ":" + sent)}',
                            'content': sent,
                            'about': card_about,
                            'authority': 'card',
                            'source_refs': [],
                        })
        except Exception:
            logger.debug('Failed to read character-data.json for authority baseline', exc_info=True)

    return out


def find_higher_authority_conflict(
    content: str,
    about: list[str],
    candidate_authority: str,
    session_facts: list[dict],
    baseline_facts: list[dict] | None = None,
) -> dict | None:
    """检查候选事实是否与更高权威的既有事实冲突，返回含 reason 的冲突事实或 None。"""
    cand_rank = AUTHORITY_RANK.get(candidate_authority, 1)
    all_facts = list(baseline_facts if baseline_facts is not None else load_baseline_authority_facts()) + list(session_facts or [])
    for fact in all_facts:
        fact_rank = AUTHORITY_RANK.get(str(fact.get('authority', 'inferred')), 1)
        if fact_rank > cand_rank:
            reason = detect_conflict_detail(content, fact.get('content', ''), about, fact.get('about', []))
            if reason:
                return {**fact, 'reason': reason}
    return None


# ---------------------------------------------------------------------------
# state.secrets 一次性迁移 & 只读视图渲染
# ---------------------------------------------------------------------------

# S1：secret 组号延续阈值（只在 deactivate_missing=True 的同步里用）
_SECRET_GROUP_CONTINUITY_MIN = 0.5
_SECRET_GROUP_LOG_CHARS = 30

# S2：secret 记录跨措辞版本继承的字段（last_hit_turn / source_refs 不继承）
_SECRET_CARRY_FIELDS: tuple[str, ...] = ('pinned', 'pin_when_present', 'flagged_wrong')


def _secret_rec_same_slot(
    items: list[dict],
    *,
    group_id: str,
    role: str,
    owner: str,
    exclude_id: str = '',
) -> list[dict]:
    """同 origin=secret、同组、同角色、同 canonical owner 的已有记录（保持 items 顺序）。"""
    if not group_id or not role or not owner:
        return []
    out: list[dict] = []
    for it in items:
        if exclude_id and str(it.get('id', '') or '') == exclude_id:
            continue
        if it.get('origin') != 'secret':
            continue
        if str(it.get('secret_group_id', '') or '') != group_id:
            continue
        if str(it.get('secret_role', '') or '') != role:
            continue
        if canonical_owner(it.get('owner', '') or '') != owner:
            continue
        out.append(it)
    return out


def _secret_rec_earliest_turn(same_slot: list[dict]) -> int:
    """S2-fix：created_turn 仍取同槽全部已有记录中最早的轮次。"""
    turns = [int(it.get('created_turn', 0) or 0) for it in same_slot]
    turns = [t for t in turns if t]
    return min(turns) if turns else 0


def _secret_rec_attribute_source(same_slot: list[dict]) -> dict | None:
    """S2-fix：pinned / flagged_wrong 从「被替换的那一版」继承。

    优先取本次同步开始前 active 的那条的记录；有多条时取 items 位置最靠后的；
    没有 active 记录时退回同槽 items 位置最靠后的一条。
    """
    if not same_slot:
        return None
    active = [it for it in same_slot if it.get('active', True)]
    pool = active or same_slot
    return pool[-1] if pool else None


def _secret_group_active_candidates(records: list[dict]) -> dict[str, str]:
    """本次同步前 active 的 secret owner/knower 组：group_id -> content。"""
    out: dict[str, str] = {}
    for r in records:
        if r.get('origin') != 'secret':
            continue
        if r.get('secret_role') not in {'owner', 'knower'}:
            continue
        gid = str(r.get('secret_group_id', '') or '')
        content = str(r.get('content', '') or '')
        if not gid or not content:
            continue
        if not r.get('active', True):
            continue
        out.setdefault(gid, content)
    return out


def _secret_group_owner(records: list[dict], group_id: str) -> str:
    for r in records:
        if r.get('origin') == 'secret' and r.get('secret_group_id') == group_id \
                and r.get('secret_role') == 'owner':
            return canonical_owner(r.get('owner', '') or '')
    for r in records:
        if r.get('origin') == 'secret' and r.get('secret_group_id') == group_id \
                and r.get('secret_role') == 'knower':
            return canonical_owner(r.get('owner', '') or '')
    return ''


def _match_secret_group_continuity(
    records: list[dict],
    pending: list[dict],
    *,
    already_used: set[str],
    stats: dict | None = None,
) -> dict[int, str]:
    """S1：为新 content 贪心配对可延续的旧组（一对一，按 overlap 降序）。

    pending: [{'owner', 'content', 'exact'}]；返回 {pending 下标: group_id}。
    """
    old_groups = _secret_group_active_candidates(records)
    # 本轮被精确命中的组不参与延续
    hit_groups = {
        str(p.get('exact') or '') for p in pending if p.get('exact')
    }
    free = [g for g in old_groups if g not in hit_groups and g not in already_used]
    pairs: list[tuple[float, int, str]] = []
    for idx, item in enumerate(pending):
        if item.get('exact'):
            continue
        new_owner = canonical_owner(str(item.get('owner', '') or ''))
        new_content = str(item.get('content', '') or '')
        for gid in free:
            if canonical_owner(_secret_group_owner(records, gid)) != new_owner:
                continue
            ov = _bigram_overlap(old_groups[gid], new_content)
            if ov >= _SECRET_GROUP_CONTINUITY_MIN:
                pairs.append((ov, idx, gid))
    pairs.sort(key=lambda x: (-x[0], x[1], x[2]))
    out: dict[int, str] = {}
    taken_groups: set[str] = set()
    for ov, idx, gid in pairs:
        if idx in out or gid in taken_groups:
            continue
        out[idx] = gid
        taken_groups.add(gid)
        logger.info(
            'Secret group continued group=%s overlap=%.2f old=%s new=%s',
            gid, ov, old_groups[gid][:_SECRET_GROUP_LOG_CHARS],
            str(pending[idx].get('content', ''))[:_SECRET_GROUP_LOG_CHARS],
        )
        if stats is not None:
            stats['secret_group_continued'] = stats.get('secret_group_continued', 0) + 1
    return out


def make_secret_record_id(owner: str, content: str, group_id: str, role: str) -> str:
    return 'rec_' + _short_hash(f'{owner}|{content}|{group_id}|{role}')


def _append_source_refs_by_turn(target: dict, new_refs: list[dict]) -> bool:
    """按 turn_id 去重追加 source_refs，返回是否有新增。"""
    if not new_refs:
        return False
    existing_turns = {str(r.get('turn_id', '') or '') for r in (target.get('source_refs') or [])}
    added = False
    for ref in new_refs:
        tid = str(ref.get('turn_id', '') or '')
        if tid and tid not in existing_turns:
            target.setdefault('source_refs', []).append(copy.deepcopy(ref))
            existing_turns.add(tid)
            added = True
    return added


def _sync_secrets_items(
    session_id: str,
    secrets: list[dict],
    *,
    turn: int = 0,
    reply_hash: str = '',
    mark_migrated: bool = False,
    deactivate_missing: bool = False,
    stats: dict | None = None,
) -> bool:
    """内部辅助：将 secrets 列表拆分/增量同步到 records + world_facts（按 turn_id 追加引用，不新建）。"""
    valid_secrets = [s for s in (secrets or []) if isinstance(s, dict) and str(s.get('content', '') or '').strip()]
    if not valid_secrets and not deactivate_missing:
        return False

    source_refs = (
        [{'turn_id': f'turn-{int(turn):04d}', 'role': 'analysis', 'hash': reply_hash or ''}]
        if int(turn or 0) > 0
        else []
    )

    with _RECORDS_LOCK:
        r_store = load_records_store(session_id)
        f_store = load_world_facts_store(session_id)
        rec_by_id = {r['id']: r for r in r_store['items']}
        fact_by_id = {f['id']: f for f in f_store['items']}
        existing_secret_contents = {
            r['content']: r['secret_group_id']
            for r in r_store['items']
            if r.get('origin') == 'secret' and r.get('secret_role') in {'owner', 'knower'} and r.get('secret_group_id')
        }
        changed = False
        active_rec_ids: set[str] = set()
        active_fact_ids: set[str] = set()

        # S1：先为每个 content 定 group_id（精确命中沿用；未命中再尝试延续旧组）
        group_by_index: dict[int, str] = {}
        if deactivate_missing:
            pending: list[dict] = []
            pending_idx: list[int] = []
            seen_contents: set[str] = set()
            for i, sec in enumerate(valid_secrets):
                content = str(sec.get('content', '') or '').strip()
                owner = canonical_owner(str(sec.get('owner', '') or '').strip())
                exact = existing_secret_contents.get(content) or ''
                group_by_index[i] = exact or f'sec_{_short_hash(content + "|" + owner)}'
                if content in seen_contents:
                    continue
                seen_contents.add(content)
                pending.append({'owner': owner, 'content': content, 'exact': exact})
                pending_idx.append(i)
            inherited = _match_secret_group_continuity(
                r_store['items'], pending, already_used=set(), stats=stats,
            )
            for local_idx, gid in inherited.items():
                group_by_index[pending_idx[local_idx]] = gid

        def _upsert_secret_rec(rec_payload: dict) -> None:
            nonlocal changed
            rid = rec_payload['id']
            active_rec_ids.add(rid)
            existing = rec_by_id.get(rid)
            if existing is not None:
                if not existing.get('active', True):
                    existing['active'] = True
                    changed = True
                if _append_source_refs_by_turn(existing, source_refs):
                    changed = True
                return
            norm = _normalize_record(rec_payload)
            # S2：created_turn 取同槽最早；属性从「被替换的那一版」继承（S2-fix）
            same_slot = _secret_rec_same_slot(
                r_store['items'],
                group_id=str(rec_payload.get('secret_group_id', '') or ''),
                role=str(rec_payload.get('secret_role', '') or ''),
                owner=norm.get('owner', ''),
                exclude_id=rid,
            )
            earliest = _secret_rec_earliest_turn(same_slot)
            if earliest:
                cur_created = int(norm.get('created_turn', 0) or 0)
                if not cur_created or earliest < cur_created:
                    norm['created_turn'] = earliest
            attr_source = _secret_rec_attribute_source(same_slot)
            if attr_source is not None:
                for key in _SECRET_CARRY_FIELDS:
                    norm[key] = copy.deepcopy(bool(attr_source.get(key)))
            r_store['items'].append(norm)
            rec_by_id[rid] = norm
            changed = True

        for sec_idx, sec in enumerate(valid_secrets):
            content = str(sec.get('content', '') or '').strip()
            owner = canonical_owner(str(sec.get('owner', '') or '').strip())
            about = [owner] if owner else []
            group_id = group_by_index.get(sec_idx) or (
                existing_secret_contents.get(content) or f'sec_{_short_hash(content + "|" + owner)}'
            )

            # 真相本身 -> world_facts（已存在则恢复 active 并按 turn_id 追加 ref）
            fid = make_fact_id('inferred', content, salt=group_id)
            active_fact_ids.add(fid)
            existing_fact = fact_by_id.get(fid)
            if existing_fact is not None:
                if not existing_fact.get('active', True):
                    existing_fact['active'] = True
                    changed = True
                if not existing_fact.get('origin'):
                    existing_fact['origin'] = 'secret'
                    existing_fact['secret_group_id'] = group_id
                    changed = True
                if _append_source_refs_by_turn(existing_fact, source_refs):
                    changed = True
            else:
                norm_fact = _normalize_world_fact({
                    'id': fid,
                    'content': content,
                    'about': about,
                    'authority': 'inferred',
                    'source_refs': copy.deepcopy(source_refs),
                    'origin': 'secret',
                    'secret_group_id': group_id,
                    'active': True,
                })
                f_store['items'].append(norm_fact)
                fact_by_id[fid] = norm_fact
                changed = True

            # owner -> secret_role='owner'
            if owner:
                rid = make_secret_record_id(owner, content, group_id, 'owner')
                _upsert_secret_rec({
                    'id': rid,
                    'owner': owner,
                    'about': about,
                    'content': content,
                    'knowledge_source': 'witnessed',
                    'certainty': 0.95,
                    'truth': True,
                    'told_by': '',
                    'lie_ref': '',
                    'source_refs': copy.deepcopy(source_refs),
                    'created_turn': int(turn or 0),
                    'last_hit_turn': int(turn or 0),
                    'importance': 0.7,
                    'origin': 'secret',
                    'secret_group_id': group_id,
                    'secret_role': 'owner',
                })

            # knowers（不含 owner）-> secret_role='knower'
            for k in (sec.get('knowers') or []):
                ck = canonical_owner(str(k or '').strip())
                if not ck or ck == owner:
                    continue
                rid = make_secret_record_id(ck, content, group_id, 'knower')
                _upsert_secret_rec({
                    'id': rid,
                    'owner': ck,
                    'about': about,
                    'content': content,
                    'knowledge_source': 'told',
                    'certainty': 0.80,
                    'truth': True,
                    'told_by': owner,
                    'lie_ref': '',
                    'source_refs': copy.deepcopy(source_refs),
                    'created_turn': int(turn or 0),
                    'last_hit_turn': int(turn or 0),
                    'importance': 0.7,
                    'origin': 'secret',
                    'secret_group_id': group_id,
                    'secret_role': 'knower',
                })

            # misbelief -> secret_role='misbelief'
            misbelief = sec.get('misbelief') if isinstance(sec.get('misbelief'), dict) else {}
            for person_raw, mis_content in misbelief.items():
                person = canonical_owner(str(person_raw or '').strip())
                mc = str(mis_content or '').strip()
                if not person or not mc:
                    continue
                rid = make_secret_record_id(person, mc, group_id, 'misbelief')
                _upsert_secret_rec({
                    'id': rid,
                    'owner': person,
                    'about': about,
                    'content': mc,
                    'knowledge_source': 'false_belief',
                    'certainty': 0.70,
                    'truth': False,
                    'source_refs': copy.deepcopy(source_refs),
                    'created_turn': int(turn or 0),
                    'last_hit_turn': int(turn or 0),
                    'importance': 0.6,
                    'origin': 'secret',
                    'secret_group_id': group_id,
                    'secret_role': 'misbelief',
                })

            # suspects -> secret_role='suspect'
            suspects = sec.get('suspects') if isinstance(sec.get('suspects'), dict) else {}
            for person_raw, sus_content in suspects.items():
                person = canonical_owner(str(person_raw or '').strip())
                sc = str(sus_content or '').strip()
                if not person or not sc:
                    continue
                rid = make_secret_record_id(person, sc, group_id, 'suspect')
                _upsert_secret_rec({
                    'id': rid,
                    'owner': person,
                    'about': about,
                    'content': sc,
                    'knowledge_source': 'inferred',
                    'certainty': 0.40,
                    'truth': 'unknown',
                    'source_refs': copy.deepcopy(source_refs),
                    'created_turn': int(turn or 0),
                    'last_hit_turn': int(turn or 0),
                    'importance': 0.5,
                    'origin': 'secret',
                    'secret_group_id': group_id,
                    'secret_role': 'suspect',
                })

        if deactivate_missing:
            known_secret_fact_to_group = {
                make_fact_id('inferred', r['content'], salt=r['secret_group_id']): r['secret_group_id']
                for r in r_store['items']
                if r.get('origin') == 'secret' and r.get('secret_role') in {'owner', 'knower'} and r.get('secret_group_id')
            }
            for r in r_store['items']:
                if r.get('origin') == 'secret' and r['id'] not in active_rec_ids:
                    if r.get('active', True):
                        r['active'] = False
                        changed = True
            for f in f_store['items']:
                if not f.get('origin') and f['id'] in known_secret_fact_to_group:
                    f['origin'] = 'secret'
                    f['secret_group_id'] = known_secret_fact_to_group[f['id']]
                    changed = True
                if f.get('origin') == 'secret' and f['id'] not in active_fact_ids:
                    if f.get('active', True):
                        f['active'] = False
                        changed = True

        if mark_migrated and not r_store.get('migrated_secrets'):
            r_store['migrated_secrets'] = True
            changed = True

        if changed:
            save_world_facts_store(session_id, f_store)
            save_records_store(session_id, r_store)
        return changed


def migrate_secrets_if_needed(
    session_id: str,
    secrets: list[dict] | None = None,
    *,
    turn: int = 0,
    reply_hash: str = '',
) -> bool:
    """将 V3 state.secrets 一次性拆成 records + world_facts。

    secrets 为空时不置 migrated_secrets=True。唯一真源为 records.json。
    """
    with _RECORDS_LOCK:
        r_store = load_records_store(session_id)
        if r_store.get('migrated_secrets'):
            return False
        if secrets is None:
            from simple_memory import load_simple_state
            secrets = load_simple_state(session_id).get('secrets', []) or []
        valid_secrets = [s for s in (secrets or []) if isinstance(s, dict) and str(s.get('content', '') or '').strip()]
        if not valid_secrets:
            return False
        return _sync_secrets_items(session_id, valid_secrets, turn=turn, reply_hash=reply_hash, mark_migrated=True)


def sync_state_secrets_to_records(
    session_id: str,
    secrets: list[dict],
    *,
    turn: int = 0,
    reply_hash: str = '',
) -> bool:
    """每轮从 state_after.secrets 做增量同步（按 turn_id 追加引用，已被 summarizer 删掉的标为 inactive）。"""
    return _sync_secrets_items(
        session_id,
        secrets,
        turn=turn,
        reply_hash=reply_hash,
        mark_migrated=True,
        deactivate_missing=True,
    )


def render_secrets_view(session_id: str) -> list[dict]:
    """从 records.json 中 origin='secret' 的记录渲染只读 state.secrets 视图。

    按 secret_group_id 分组（不用 about 匹配），knowers 不含 owner，不截断为 8 条。
    """
    records = [
        r for r in load_records(session_id)
        if not r.get('flagged_wrong') and r.get('origin') == 'secret' and r.get('secret_group_id')
    ]
    if not records:
        return []

    grouped: dict[str, dict] = {}
    for r in records:
        gid = r['secret_group_id']
        entry = grouped.setdefault(gid, {
            'content': '',
            'owner': '',
            'knowers': [],
            'misbelief': {},
            'suspects': {},
        })
        role = r.get('secret_role', '')
        if role == 'owner':
            entry['content'] = entry['content'] or r['content']
            entry['owner'] = r['owner']
        elif role == 'knower':
            entry['content'] = entry['content'] or r['content']
            if r['owner'] and r['owner'] not in entry['knowers']:
                entry['knowers'].append(r['owner'])
        elif role == 'misbelief':
            entry['misbelief'][r['owner']] = r['content']
        elif role == 'suspect':
            entry['suspects'][r['owner']] = r['content']

    out: list[dict] = []
    for entry in grouped.values():
        if not entry['content']:
            continue
        owner = entry['owner']
        knowers = [k for k in entry['knowers'] if k != owner]
        out.append({
            'content': entry['content'],
            'owner': owner,
            'knowers': knowers,
            'misbelief': entry['misbelief'],
            'suspects': entry['suspects'],
        })
    return out


# ---------------------------------------------------------------------------
# 本轮抽取落地（facts / told / corrections）
# ---------------------------------------------------------------------------

def _present_actors_from_state(state: dict) -> list[str]:
    raw = state.get('onstage')
    if raw is None:
        raw = state.get('onstage_npcs', [])
    actors = ['主角']
    seen = {'主角'}
    for item in (raw or []):
        name = canonical_owner(str(item or '').strip())
        if name and name not in seen and not is_protagonist_alias(name):
            seen.add(name)
            actors.append(name)
    return actors


def _is_actor_present(name: str, present_actors: list[str]) -> bool:
    cn = canonical_owner(name)
    if not cn:
        return False
    if is_protagonist_alias(cn):
        return True
    return cn in set(present_actors)


# H1：在场判定的窄版实体名归一，只用于 told 的 speaker/listener 与 facts 的 said_by。
_ACTOR_DECOR_RE = re.compile(r'[（(][^）)]*[）)]')


def _strip_actor_decor(name: str) -> str:
    """去掉全角/半角括号及其内容、首尾空白。"""
    return _ACTOR_DECOR_RE.sub('', str(name or '')).strip()


def _present_actor_candidates(name: str, present_actors: list[str]) -> list[str]:
    """去括号后相等、或一方是另一方的后缀/子串的在场名。

    H3：待查名比在场名长时，只认待查名以在场名开头（老掌柜摇头 → 老掌柜）；
    在场名比待查名长时，保持子串匹配（短的一方 ≥2 字）。
    """
    query = _strip_actor_decor(name)
    if not query:
        return []
    out: list[str] = []
    for actor in present_actors:
        present = _strip_actor_decor(actor)
        if not present:
            continue
        if query == present:
            if actor not in out:
                out.append(actor)
            continue
        if len(query) > len(present):
            if len(present) >= 2 and query.startswith(present):
                if actor not in out:
                    out.append(actor)
            continue
        if len(query) >= 2 and query in present:
            if actor not in out:
                out.append(actor)
    return out


def _resolve_present_actor(
    name: str,
    present_actors: list[str],
    *,
    turn: int = 0,
    stats: dict | None = None,
    role: str = '',
) -> tuple[str, str]:
    """把名字解析成在场名。返回 (resolved, status)，status 为 exact/fuzzy/ambiguous/absent。"""
    cn = canonical_owner(name)
    if cn and is_protagonist_alias(cn):
        return cn, 'exact'
    if cn and cn in set(present_actors):
        return cn, 'exact'
    if not cn:
        return '', 'absent'
    candidates = _present_actor_candidates(name, present_actors)
    if len(candidates) == 1:
        if stats is not None:
            stats['actor_name_fuzzy_matched'] = stats.get('actor_name_fuzzy_matched', 0) + 1
        logger.info(
            'Actor name fuzzy matched turn=%d role=%s raw=%s -> present=%s',
            turn, role, name, candidates[0],
        )
        return canonical_owner(candidates[0]), 'fuzzy'
    if len(candidates) >= 2:
        if stats is not None:
            stats['actor_name_ambiguous'] = stats.get('actor_name_ambiguous', 0) + 1
        logger.warning(
            'Ambiguous actor name turn=%d role=%s raw=%s candidates=%s',
            turn, role, name, candidates,
        )
        return '', 'ambiguous'
    return '', 'absent'


def _upsert_world_fact(items: list[dict], new_fact: dict) -> dict:
    for it in items:
        if it['content'] == new_fact['content'] and it['authority'] == new_fact['authority']:
            existing_refs = {(r.get('turn_id'), r.get('role'), r.get('hash')) for r in it.get('source_refs', [])}
            for ref in new_fact.get('source_refs', []):
                key = (ref.get('turn_id'), ref.get('role'), ref.get('hash'))
                if key not in existing_refs:
                    it['source_refs'].append(ref)
                    existing_refs.add(key)
            for ab in new_fact.get('about', []):
                if ab not in it['about']:
                    it['about'].append(ab)
            if new_fact.get('said_by') and not it.get('said_by'):
                it['said_by'] = new_fact['said_by']
            return it
    items.append(new_fact)
    return new_fact


def _upsert_record(items: list[dict], new_rec: dict) -> dict:
    for it in items:
        if (
            it['owner'] == new_rec['owner']
            and it['content'] == new_rec['content']
            and it['knowledge_source'] == new_rec['knowledge_source']
        ):
            existing_refs = {(r.get('turn_id'), r.get('role'), r.get('hash')) for r in it.get('source_refs', [])}
            for ref in new_rec.get('source_refs', []):
                key = (ref.get('turn_id'), ref.get('role'), ref.get('hash'))
                if key not in existing_refs:
                    it['source_refs'].append(ref)
                    existing_refs.add(key)
            return it
    items.append(new_rec)
    return new_rec


_RETRACTED_MAX_ITEMS = 2
_RETRACTED_RECORD_MAX_CLOSE = 3
_RETRACTED_FACT_MAX_CLOSE = 2
_RETRACTED_MATCH_THRESHOLD = 0.5
# H2：trace 里的 retracted 原文与候选上限/截断长度
_RETRACTED_TRACE_CHARS = 80
_RETRACTED_CANDIDATE_MAX = 20
_RETRACTED_CANDIDATE_GROUP_MAX = 5
_RETRACTED_CANDIDATE_CHARS = 60


def _build_retracted_trace_items(raw_items: list) -> list[dict]:
    """H2：把 summarizer 声明的 retracted 原文整理成可进 trace 的列表（最多 2 条）。"""
    out: list[dict] = []
    for raw in (raw_items or [])[:_RETRACTED_MAX_ITEMS]:
        if isinstance(raw, str):
            content = raw.strip()
            about: list[str] = []
            owner = ''
            evidence = ''
        elif isinstance(raw, dict):
            owner = str(raw.get('owner', '') or '').strip()
            content = str(raw.get('content', '') or '').strip()
            about = _normalize_about(raw.get('about', []))
            evidence = str(raw.get('evidence', '') or '').strip()
        else:
            continue
        if not content and not evidence:
            continue
        out.append({
            'owner': owner,
            'content': content[:_RETRACTED_TRACE_CHARS],
            'about': about,
            'evidence': evidence[:_RETRACTED_TRACE_CHARS],
        })
    return out


def _push_supersede_candidate(stats: dict, entry: dict) -> None:
    """H2/H5-2：逐条候选进 trace，全局最多 20 条，content/evidence 各截 60 字。"""
    bucket = stats.setdefault('supersede_candidates', [])
    if len(bucket) >= _RETRACTED_CANDIDATE_MAX:
        return
    cleaned = dict(entry)
    for key in ('content', 'retracted_content', 'evidence'):
        value = cleaned.get(key)
        if isinstance(value, str) and value:
            cleaned[key] = value[:_RETRACTED_CANDIDATE_CHARS]
    bucket.append(cleaned)


def _rank_supersede_candidates(cands: list[dict]) -> list[dict]:
    """H5-2：组内排序后截断——closed 优先，其次非 about 被拒的按重叠降序，最后 about 被拒的。"""
    def _key(c: dict) -> tuple[int, float]:
        drop = str(c.get('drop', '') or '')
        if c.get('closed'):
            tier = 0
        elif drop == 'about':
            tier = 2
        else:
            tier = 1
        return (tier, -float(c.get('overlap_content', 0.0) or 0.0))

    return sorted(cands, key=_key)[:_RETRACTED_CANDIDATE_GROUP_MAX]
_REASON_REF_RE = re.compile(r'^turn-(\d+)$')

# F1：retracted 匹配的否定/否认标记（只用于此处，不改 _NEGATION_TOKENS）。
# 候选与 retracted 的「是否含否定」必须一致，否则视为「证据」而不是「旧说法」。
_RETRACTED_POLARITY_MARKERS: tuple[str, ...] = (
    '否认', '并未', '未曾', '从未', '不曾', '没有', '没', '未',
    '不是', '并非', '不', '实际', '其实', '辟谣', '假的', '谣传', '误传',
)


def _retracted_has_polarity(text: str) -> bool:
    """是否含否定/否认标记；先剔除非否定词（不禁、不由得…）与“天没亮/没了/没影”避免误判。"""
    plain = str(text or '')
    for w in _NON_NEGATION_WORDS:
        plain = plain.replace(w, '')
    for w in _RETRACTED_NON_NEGATION_PHRASES:
        plain = plain.replace(w, '')
    return any(m in plain for m in _RETRACTED_POLARITY_MARKERS)


def _retracted_collect(
    items: list[dict],
    *,
    owner: str,
    content: str,
    about: list[str],
    evidence: str,
    ref_turn: int,
    fact_mode: bool = False,
    trace: list[dict] | None = None,
    told_by: str | None = None,
) -> list[tuple[float, int, dict]]:
    """收集所有过关候选，按重叠度降序（同分按 created_turn 升序）返回。

    H6-1：told_by 不为 None 时额外要求 knowledge_source=='told' 且 told_by 能匹配该名字。
    """
    retracted_polar = _retracted_has_polarity(content)
    passed: list[tuple[float, int, dict]] = []
    for it in items:
        tid = str(it.get('id', '') or '')
        if fact_mode:
            if str(it.get('authority', 'inferred')) != 'inferred':
                continue
            if not it.get('active', True):
                continue
            if str(it.get('origin', '') or '') == 'secret':
                continue
            ref_turns = [_ref_turn_number(r) or 0 for r in (it.get('source_refs') or [])]
            if ref_turns and max(ref_turns) >= ref_turn:
                continue
            it_about = list(it.get('about') or [])
            created = max(ref_turns) if ref_turns else 0
        else:
            if not it.get('active', True):
                continue
            if it.get('pinned') or it.get('flagged_wrong'):
                continue
            if str(it.get('origin', '') or '') == 'secret':
                continue
            created = int(it.get('created_turn', 0) or 0)
            if created >= ref_turn:
                continue
            if canonical_owner(it.get('owner', '')) != owner:
                continue
            if told_by is not None:
                # H6-1：只认 told 记录，且 told_by 与散布者名字对得上（方向同 H3）
                if str(it.get('knowledge_source', '') or '') != 'told':
                    continue
                if not _present_actor_candidates(told_by, [str(it.get('told_by', '') or '')]):
                    continue
            it_about = list(it.get('about') or [])
        prev_superseded = int(it.get('superseded_turn', 0) or 0)
        if prev_superseded and prev_superseded != ref_turn:
            # H6-2：已被推翻过的条目不再被后续轮重写（同轮重跑仍保留幂等）。
            if trace is not None:
                _content_text = str(it.get('content', '') or '')
                trace.append({
                    'id': tid,
                    'content': _content_text[:60],
                    'overlap_content': round(_bigram_overlap(_content_text, content), 3),
                    'overlap_evidence': (
                        round(_bigram_overlap(_content_text, evidence), 3) if evidence else None
                    ),
                    'about_gate': 'ok',
                    'drop': 'already_superseded',
                })
            continue
        if about and it_about and not (set(about) & set(it_about)):
            # G1：about 无交集时，若候选 content 里出现 retracted.about 的任一实体也算通过
            content_text = str(it.get('content', '') or '')
            hit = False
            for e in about:
                e_raw = str(e or '').strip()
                e_canon = canonical_owner(e_raw)
                if (e_raw and e_raw in content_text) or (e_canon and e_canon in content_text):
                    hit = True
                    break
            if not hit:
                if trace is not None:
                    trace.append({
                        'id': tid,
                        'content': content_text[:60],
                        'overlap_content': round(_bigram_overlap(content_text, content), 3),
                        'overlap_evidence': (
                            round(_bigram_overlap(content_text, evidence), 3) if evidence else None
                        ),
                        'about_gate': 'rejected',
                        'drop': 'about',
                    })
                continue
        content_text = str(it.get('content', '') or '')
        ov = _bigram_overlap(content_text, content)
        drop = ''
        if ov < _RETRACTED_MATCH_THRESHOLD:
            drop = 'low_overlap'
        elif _retracted_has_polarity(content_text) != retracted_polar:
            drop = 'polarity'
        elif evidence:
            ev_ov = _bigram_overlap(content_text, evidence)
            if ev_ov >= ov:
                drop = 'evidence'
        if trace is not None:
            trace.append({
                'id': tid,
                'content': content_text[:60],
                'overlap_content': round(ov, 3),
                'overlap_evidence': round(_bigram_overlap(content_text, evidence), 3) if evidence else None,
                'about_gate': 'entity_in_content' if (about and it_about and not (set(about) & set(it_about))) else 'ok',
                'drop': drop,
            })
        if drop:
            continue
        passed.append((ov, created, it))
    passed.sort(key=lambda x: (-x[0], x[1]))
    return passed


def _ref_turn_from_turn_id(turn_id: str) -> int:
    m = _REASON_REF_RE.match(str(turn_id or '').strip())
    return int(m.group(1)) if m else 0


def _close_retracted_candidates(
    records: list[dict],
    *,
    passed: list[tuple[float, int, dict]],
    ref_turn: int,
    cur_ref: str,
    evidence: str,
    stats: dict,
    owner_label: str,
) -> tuple[int, set[str]]:
    """按现有写法关闭候选，返回 (closed 条数, closed ids)。"""
    closed = 0
    closed_ids: set[str] = set()
    for ov, _created, rec in passed:
        if closed >= _RETRACTED_RECORD_MAX_CLOSE:
            break
        if int(rec.get('superseded_turn', 0) or 0) == ref_turn:
            closed += 1
            closed_ids.add(str(rec.get('id', '')))
            continue
        rec['superseded_turn'] = ref_turn
        rec['superseded_ref'] = cur_ref
        rec['superseded_reason'] = evidence
        stats['records_superseded'] = stats.get('records_superseded', 0) + 1
        closed += 1
        closed_ids.add(str(rec.get('id', '')))
        logger.info(
            'Supersede record turn=%d id=%s owner=%s overlap=%.2f content=%s evidence=%s',
            ref_turn, rec.get('id', ''), owner_label, ov, rec.get('content', ''), evidence,
        )
    return closed, closed_ids


def _speaker_fallback_listeners(
    records: list[dict],
    *,
    owner: str,
    present_actors: list[str],
) -> list[str]:
    """H6-1：retracted owner 是散布者时，找出在场听者（这些听者名下有匹配 told_by 的 told 记录）。"""
    present = ['主角'] + [a for a in (present_actors or []) if a != '主角']
    listeners: list[str] = []
    for rec in records:
        if str(rec.get('knowledge_source', '') or '') != 'told':
            continue
        told_by = str(rec.get('told_by', '') or '').strip()
        if not told_by:
            continue
        if not _present_actor_candidates(owner, [told_by]):
            continue
        rec_owner = canonical_owner(rec.get('owner', '') or '')
        if not rec_owner or rec_owner == owner:
            continue
        if not _present_actor_candidates(rec_owner, present):
            continue
        if rec_owner not in listeners:
            listeners.append(rec_owner)
    return listeners


def _apply_retracted_supersede(
    records: list[dict],
    facts: list[dict],
    retracted_items: list,
    turn: int,
    turn_id: str,
    stats: dict,
    *,
    present_actors: list[str] | None = None,
) -> None:
    """D2：按小结声明的 retracted 关闭旧值（只写 superseded_* 三字段，不删、不改 active）。"""
    cur_turn = int(turn or 0)
    cur_ref = str(turn_id or (f'turn-{cur_turn:04d}' if cur_turn else '')).strip()
    ref_turn = _ref_turn_from_turn_id(cur_ref) or cur_turn
    # 每条 retracted 的实算结果，便于试用时抽查（不进持久化）
    stats.setdefault('supersede_candidates', [])

    for raw in (retracted_items or [])[:_RETRACTED_MAX_ITEMS]:
        if isinstance(raw, str):
            owner_raw = ''
            content = raw.strip()
            about: list[str] = []
            evidence = ''
        elif isinstance(raw, dict):
            owner_raw = str(raw.get('owner', '') or '').strip()
            content = str(raw.get('content', '') or '').strip()
            about = _normalize_about(raw.get('about', []))
            evidence = str(raw.get('evidence', '') or '').strip()
        else:
            continue
        if not content:
            continue

        owner = canonical_owner(owner_raw)
        if owner and is_protagonist_alias(owner):
            owners = ['主角']
        elif not owner:
            # 未给 owner：保守地只尝试主角
            owners = ['主角']
        else:
            owners = [owner]

        matched_here = 0
        group_closed = 0
        for ow in owners:
            trace: list[dict] = []
            passed = _retracted_collect(
                records, owner=ow, content=content, about=about, evidence=evidence,
                ref_turn=ref_turn, fact_mode=False, trace=trace,
            )
            closed, closed_ids = _close_retracted_candidates(
                records, passed=passed, ref_turn=ref_turn, cur_ref=cur_ref,
                evidence=evidence, stats=stats, owner_label=ow,
            )
            group_closed += closed
            for cand in _rank_supersede_candidates([{
                'kind': 'record', 'owner': ow, 'retracted_content': content, 'evidence': evidence,
                'closed': str(c.get('id', '')) in closed_ids, **c,
            } for c in trace]):
                _push_supersede_candidate(stats, cand)
            if closed:
                matched_here += 1

        # H6-1：owner 是散布者（名下没有这条消息）时，转查在场听者的 told 记录
        if (
            owner
            and not is_protagonist_alias(owner)
            and group_closed == 0
            and present_actors is not None
        ):
            fallback_closed = 0
            for listener in _speaker_fallback_listeners(
                records, owner=owner, present_actors=present_actors,
            ):
                trace = []
                passed = _retracted_collect(
                    records, owner=listener, content=content, about=about, evidence=evidence,
                    ref_turn=ref_turn, fact_mode=False, trace=trace, told_by=owner,
                )
                closed, closed_ids = _close_retracted_candidates(
                    records, passed=passed, ref_turn=ref_turn, cur_ref=cur_ref,
                    evidence=evidence, stats=stats, owner_label=listener,
                )
                fallback_closed += closed
                if closed:
                    logger.info(
                        'Supersede speaker fallback turn=%d retracted_owner=%s listened_by=%s closed=%d',
                        ref_turn, owner, listener, closed,
                    )
                for cand in _rank_supersede_candidates([{
                    'kind': 'record', 'owner': listener, 'via': 'speaker_fallback',
                    'retracted_content': content, 'evidence': evidence,
                    'closed': str(c.get('id', '')) in closed_ids, **c,
                } for c in trace]):
                    _push_supersede_candidate(stats, cand)
            if fallback_closed:
                stats['retracted_speaker_fallback'] = (
                    stats.get('retracted_speaker_fallback', 0) + fallback_closed
                )
                matched_here += 1

        if matched_here:
            stats['retracted_matched'] = stats.get('retracted_matched', 0) + matched_here
        else:
            stats['retracted_unmatched'] = stats.get('retracted_unmatched', 0) + 1

        # world_facts：只动 inferred，card/lorebook/player_correction 一律不动
        ftrace: list[dict] = []
        fpassed = _retracted_collect(
            facts, owner='', content=content, about=about, evidence=evidence,
            ref_turn=ref_turn, fact_mode=True, trace=ftrace,
        )
        closed_f = 0
        closed_fids: set[str] = set()
        for ov, _created, fact in fpassed:
            if closed_f >= _RETRACTED_FACT_MAX_CLOSE:
                break
            if int(fact.get('superseded_turn', 0) or 0) == ref_turn:
                closed_f += 1
                closed_fids.add(str(fact.get('id', '')))
                continue
            fact['superseded_turn'] = ref_turn
            fact['superseded_ref'] = cur_ref
            fact['superseded_reason'] = evidence
            stats['facts_superseded'] = stats.get('facts_superseded', 0) + 1
            closed_f += 1
            closed_fids.add(str(fact.get('id', '')))
            logger.info(
                'Supersede world_fact turn=%d id=%s overlap=%.2f content=%s evidence=%s',
                ref_turn, fact.get('id', ''), ov, fact.get('content', ''), evidence,
            )
        for cand in _rank_supersede_candidates([{
            'kind': 'world_fact', 'retracted_content': content, 'evidence': evidence,
            'closed': str(c.get('id', '')) in closed_fids, **c,
        } for c in ftrace]):
            _push_supersede_candidate(stats, cand)


@_scoped_protagonists
def ingest_turn_extraction(
    session_id: str,
    turn: int,
    *,
    state: dict,
    parsed: dict,
    reply_hash: str,
    baseline_facts: list[dict] | None = None,
    narrator_reply: str = '',
) -> dict:
    """将 generate_turn_summary 解析出的 facts / told / corrections 经代码校验后落盘。

    任意新增字段缺失或格式异常只跳过对应条目，不影响主流程。
    """
    turn_id = f'turn-{int(turn):04d}'
    source_refs = [{'turn_id': turn_id, 'role': 'analysis', 'hash': reply_hash or ''}]
    present_actors = _present_actors_from_state(state or {})

    raw_facts_all = parsed.get('facts') if isinstance(parsed, dict) else None
    raw_told_all = parsed.get('told') if isinstance(parsed, dict) else None
    stats = {
        'raw_facts_count': len(raw_facts_all) if isinstance(raw_facts_all, list) else 0,
        'raw_told_count': len(raw_told_all) if isinstance(raw_told_all, list) else 0,
        'facts_written': 0,
        'facts_rejected_conflict': 0,
        'told_written': 0,
        'told_rejected_offstage': 0,
        'lies_modeled': 0,
        'corrections_written': 0,
        'corrections_blocked_card': 0,
        'facts_truncated_by_limit': 0,
        'told_truncated_by_limit': 0,
        'facts_as_speech': 0,
        'facts_as_speech_fallback': 0,
        'retracted_raw_count': 0,
        'retracted_truncated_by_limit': 0,
        'retracted_matched': 0,
        'retracted_unmatched': 0,
        'records_superseded': 0,
        'facts_superseded': 0,
        'supersede_candidates': [],
        'retracted_items': [],
        'actor_name_fuzzy_matched': 0,
        'actor_name_ambiguous': 0,
        'actor_name_text_matched': 0,
        'records_written': 0,
    }
    # H1：同一轮内同名只解析一次，避免同一名字在 told 预扫描与落地阶段重复计数
    actor_cache: dict[str, tuple[str, str]] = {}

    def resolve_actor(raw: str, role: str) -> tuple[str, str]:
        key = str(raw or '').strip()
        if key in actor_cache:
            return actor_cache[key]
        result = _resolve_present_actor(key, present_actors, turn=turn, stats=stats, role=role)
        # T1：轮末 onstage 快照只代表轮末状态；'absent' 时用本轮正文兜底
        if result[1] == 'absent':
            name = _strip_actor_decor(raw)
            cn = canonical_owner(name)
            if (
                narrator_reply
                and cn
                and len(name) >= 2
                and name in narrator_reply
            ):
                stats['actor_name_text_matched'] += 1
                logger.info(
                    'Actor resolved by narrator text turn=%d role=%s raw=%s',
                    turn, role, name,
                )
                result = (cn, 'text')
        actor_cache[key] = result
        return result

    with _RECORDS_LOCK:
        r_store = load_records_store(session_id)
        f_store = load_world_facts_store(session_id)
        records = r_store['items']
        records_count_before = len(records)
        facts = f_store['items']
        b_facts = baseline_facts if baseline_facts is not None else load_baseline_authority_facts()
        downgrade_enabled = is_conflict_downgrade_enabled()

        # 1. corrections[] -> world_facts (authority=player_correction)
        raw_corrections = parsed.get('corrections') if isinstance(parsed, dict) else None
        if isinstance(raw_corrections, list):
            for idx, item in enumerate(raw_corrections):
                if isinstance(item, str):
                    content = item.strip()
                    about: list[str] = []
                elif isinstance(item, dict):
                    content = str(item.get('content', '') or '').strip()
                    about = _normalize_about(item.get('about', []))
                else:
                    continue
                if not content:
                    continue
                conflict = find_higher_authority_conflict(
                    content, about, 'player_correction', facts, baseline_facts=b_facts,
                )
                c_with = conflict.get('content', '') if conflict else ''
                c_reason = conflict.get('reason', '') if conflict else ''
                if conflict and conflict.get('authority') == 'card':
                    logger.warning(
                        'Player correction conflicts with card fact (turn=%d, reason=%s): %s vs %s',
                        turn, c_reason, content, c_with,
                    )
                    r_store['notices'].append({
                        'type': 'correction_card_conflict',
                        'turn': turn,
                        'turn_id': turn_id,
                        'content': content,
                        'conflict_with': c_with,
                        'conflict_reason': c_reason,
                        'message': (
                            f'玩家纠正“{content}”与角色卡设定“{c_with}”冲突（{c_reason}），'
                            + ('未自动写入。' if downgrade_enabled else '已标记冲突并写入。')
                        ),
                    })
                    if downgrade_enabled:
                        stats['corrections_blocked_card'] += 1
                        continue

                fid = make_fact_id('player_correction', content, salt=f'{turn}_{idx}')
                _upsert_world_fact(facts, _normalize_world_fact({
                    'id': fid,
                    'content': content,
                    'about': about,
                    'authority': 'player_correction',
                    'source_refs': copy.deepcopy(source_refs),
                    'conflict_with': c_with,
                    'conflict_reason': c_reason,
                }))
                stats['corrections_written'] += 1

        max_facts, max_told = get_extract_limits()

        # D1：retracted 只解析与计数（本阶段不改任何记录）；最多 2 条
        raw_retracted_all = parsed.get('retracted') if isinstance(parsed, dict) else None
        if isinstance(raw_retracted_all, list):
            stats['retracted_raw_count'] = len(raw_retracted_all)
            if len(raw_retracted_all) > 2:
                stats['retracted_truncated_by_limit'] = len(raw_retracted_all) - 2
        raw_retracted = raw_retracted_all if isinstance(raw_retracted_all, list) else []
        # H2：retracted 原文进 trace（开关是否打开都记），最多 2 条
        stats['retracted_items'] = _build_retracted_trace_items(raw_retracted)

        # 2. 预先收集本轮 told[] 中判定为 speaker_believes=false 的谎言及其 listener
        raw_told = parsed.get('told') if isinstance(parsed, dict) else None
        if isinstance(raw_told, list) and len(raw_told) > max_told:
            stats['told_truncated_by_limit'] = len(raw_told) - max_told
            lie_indices = [
                i for i, item in enumerate(raw_told)
                if isinstance(item, dict) and _normalize_truth(item.get('speaker_believes', 'unknown')) is False
            ]
            other_indices = [
                i for i, item in enumerate(raw_told)
                if not (isinstance(item, dict) and _normalize_truth(item.get('speaker_believes', 'unknown')) is False)
            ]
            chosen = sorted((lie_indices + other_indices)[:max_told])
            raw_told = [raw_told[i] for i in chosen]
        same_turn_lie_items: list[tuple[str, list[str], str]] = []
        if isinstance(raw_told, list):
            for item in raw_told:
                if not isinstance(item, dict):
                    continue
                sp_raw = str(item.get('speaker', '') or '').strip()
                li_raw = str(item.get('listener', '') or '').strip()
                t_content = str(item.get('content', '') or '').strip()
                t_about = _normalize_about(item.get('about', []))
                if not sp_raw or not li_raw or not t_content:
                    continue
                sp_name, _sp_st = resolve_actor(sp_raw, 'speaker')
                li_name, _li_st = resolve_actor(li_raw, 'listener')
                if not sp_name or not li_name:
                    continue
                sp_bel = _normalize_truth(item.get('speaker_believes', 'unknown'))
                if sp_bel is False:
                    same_turn_lie_items.append((t_content, t_about, li_name))

        # 3. facts[] -> world_facts (authority=inferred) + 在场者每人一条 witnessed
        raw_facts = parsed.get('facts') if isinstance(parsed, dict) else None
        if isinstance(raw_facts, list) and len(raw_facts) > max_facts:
            stats['facts_truncated_by_limit'] = len(raw_facts) - max_facts
            raw_facts = raw_facts[:max_facts]
        if isinstance(raw_facts, list):
            # 同轮 told[] 已成对的 speaker→listener，用于避免 facts 转述重复写一条
            told_pairs: list[tuple[str, str, str]] = []
            if isinstance(raw_told, list):
                for item in raw_told:
                    if not isinstance(item, dict):
                        continue
                    t_c = str(item.get('content', '') or '').strip()
                    t_sp, _ = resolve_actor(str(item.get('speaker', '') or '').strip(), 'speaker')
                    t_li, _ = resolve_actor(str(item.get('listener', '') or '').strip(), 'listener')
                    if t_sp and t_li and t_c:
                        told_pairs.append((t_sp, t_li, t_c))

            for idx, item in enumerate(raw_facts):
                if isinstance(item, str):
                    content = item.strip()
                    about = []
                    said_by_raw = ''
                elif isinstance(item, dict):
                    content = str(item.get('content', '') or '').strip()
                    about = _normalize_about(item.get('about', []))
                    said_by_raw = str(item.get('said_by', '') or '').strip()
                else:
                    continue
                if not content:
                    continue

                # 跳过与本轮谎言完全相同的 fact；与本轮谎言冲突的 fact（往往是真相）写 world_fact，但不给该谎言的 listener 发 witnessed
                skip_identical_lie = False
                lie_excluded_listeners: set[str] = set()
                for lie_c, lie_ab, lie_listener in same_turn_lie_items:
                    if _fr_norm(content) == _fr_norm(lie_c):
                        logger.info('Skipped fact identical to same-turn lie (turn=%d): %s', turn, content)
                        skip_identical_lie = True
                        break
                    if detect_conflict_detail(content, lie_c, about, lie_ab):
                        lie_excluded_listeners.add(lie_listener)
                if skip_identical_lie:
                    continue

                # 判断这条 fact 是否其实是「某人说的话」：显式 said_by 优先，否则用兜底正则
                said_by = ''
                said_by_fallback = False
                if said_by_raw:
                    cand_speaker, _said_st = resolve_actor(said_by_raw, 'said_by')
                    if cand_speaker:
                        said_by = cand_speaker
                    else:
                        logger.info(
                            'Ignoring said_by=%s (not onstage, turn=%d): %s', said_by_raw, turn, content,
                        )
                else:
                    m_speech = _SPEECH_FALLBACK_RE.match(content)
                    if m_speech:
                        raw_name = _speech_speaker_prefix(m_speech.group(1))
                        stripped = raw_name
                        for suf in _SPEECH_ACTION_SUFFIXES:
                            if stripped.endswith(suf) and len(stripped) > len(suf):
                                stripped = stripped[:-len(suf)]
                                break
                        cand_speaker, _said_st = resolve_actor(raw_name, 'said_by') if raw_name else ('', 'absent')
                        if not cand_speaker and stripped and stripped != raw_name:
                            # 剥掉「摇头/点头/冷笑/低头」等动作词尾巴再试一次
                            cand_speaker, _said_st = resolve_actor(stripped, 'said_by')
                        if cand_speaker:
                            said_by = cand_speaker
                            said_by_fallback = True
                            logger.info(
                                'Speech fallback matched turn=%d speaker=%s verb=%s content=%s',
                                turn, cand_speaker, m_speech.group(2), content[:40],
                            )

                conflict = find_higher_authority_conflict(
                    content, about, 'inferred', facts, baseline_facts=b_facts,
                )
                c_with = conflict.get('content', '') if conflict else ''
                c_reason = conflict.get('reason', '') if conflict else ''
                if conflict:
                    logger.warning(
                        'Inferred fact conflicts with higher-authority fact (turn=%d, downgrade=%s, reason=%s): %s vs %s',
                        turn, downgrade_enabled, c_reason, content, c_with,
                    )
                    r_store['notices'].append({
                        'type': 'conflict_warning',
                        'turn': turn,
                        'turn_id': turn_id,
                        'content': content,
                        'conflict_with': c_with,
                        'conflict_reason': c_reason,
                        'message': f'事实“{content}”与高权威设定“{c_with}”存在冲突（{c_reason}）。',
                    })
                    if downgrade_enabled:
                        stats['facts_rejected_conflict'] += 1
                        continue

                fid = make_fact_id('inferred', content, salt=f'{turn}_{idx}')
                _upsert_world_fact(facts, _normalize_world_fact({
                    'id': fid,
                    'content': content,
                    'about': about,
                    'authority': 'inferred',
                    'said_by': said_by,
                    'source_refs': copy.deepcopy(source_refs),
                    'conflict_with': c_with,
                    'conflict_reason': c_reason,
                }))
                stats['facts_written'] += 1

                if said_by:
                    # 某人说的话：只给听者写 told（说话者本人不写），不写 witnessed
                    stats['facts_as_speech'] += 1
                    if said_by_fallback:
                        stats['facts_as_speech_fallback'] += 1
                    for actor in present_actors:
                        if actor == said_by or actor in lie_excluded_listeners:
                            continue
                        if any(
                            sp == said_by and li == actor and _bigram_overlap(content, tc) >= 0.6
                            for sp, li, tc in told_pairs
                        ):
                            continue
                        rid = make_record_id(actor, content, 'told', turn, salt=f'speech_{idx}')
                        _upsert_record(records, _normalize_record({
                            'id': rid,
                            'owner': actor,
                            'about': about,
                            'content': content,
                            'knowledge_source': 'told',
                            'certainty': DEFAULT_CERTAINTY['told'],
                            'truth': 'unknown',
                            'told_by': said_by,
                            'lie_ref': '',
                            'source_refs': copy.deepcopy(source_refs),
                            'created_turn': turn,
                            'last_hit_turn': turn,
                            'importance': 0.65,
                            'conflict_with': c_with,
                            'conflict_reason': c_reason,
                        }))
                    continue

                # 只给本轮在场者写入 witnessed（排除被该句谎言蒙蔽的 listener）；不在场者绝不写 witnessed；不在场者绝不写 witnessed
                for actor in present_actors:
                    if actor in lie_excluded_listeners:
                        continue
                    rid = make_record_id(actor, content, 'witnessed', turn, salt=f'{idx}')
                    _upsert_record(records, _normalize_record({
                        'id': rid,
                        'owner': actor,
                        'about': about,
                        'content': content,
                        'knowledge_source': 'witnessed',
                        'certainty': DEFAULT_CERTAINTY['witnessed'],
                        'truth': True,
                        'told_by': '',
                        'lie_ref': '',
                        'source_refs': copy.deepcopy(source_refs),
                        'created_turn': turn,
                        'last_hit_turn': turn,
                        'importance': 0.65,
                        'conflict_with': c_with,
                        'conflict_reason': c_reason,
                    }))

        # 3. told[] -> 校验 speaker & listener 都在场，处理说谎与权威冲突降级
        if isinstance(raw_told, list):
            for idx, item in enumerate(raw_told):
                if not isinstance(item, dict):
                    continue
                speaker_raw = str(item.get('speaker', '') or '').strip()
                listener_raw = str(item.get('listener', '') or '').strip()
                content = str(item.get('content', '') or '').strip()
                about = _normalize_about(item.get('about', []))
                if not speaker_raw or not listener_raw or not content:
                    continue

                speaker, speaker_st = resolve_actor(speaker_raw, 'speaker')
                listener, listener_st = resolve_actor(listener_raw, 'listener')
                if not speaker or not listener:
                    logger.warning(
                        'Rejected told record because speaker or listener is not onstage (turn=%d): '
                        'speaker=%s(%s) listener=%s(%s) present=%s',
                        turn, speaker_raw, speaker_st, listener_raw, listener_st, present_actors,
                    )
                    stats['told_rejected_offstage'] += 1
                    continue
                speaker_believes = _normalize_truth(item.get('speaker_believes', 'unknown'))

                # 先检查是否与更高权威世界事实冲突；标记为冲突的事实不得触发说谎建模
                conflict = find_higher_authority_conflict(
                    content, about, 'inferred', facts, baseline_facts=b_facts,
                )
                c_with = conflict.get('content', '') if conflict else ''
                c_reason = conflict.get('reason', '') if conflict else ''

                # 检查说话者名下是否已有与之相反的 truth=True 记录（about 交集非空 + 显式否定或反义词对）
                opposite_reason = ''
                if not conflict and about:
                    about_set = set(about)
                    clauses_new = [c.strip() for c in re.split(r'[，,；;]+', content) if len(c.strip()) >= 3] or [content]
                    for r in records:
                        if r['owner'] != speaker or r['truth'] is not True or r.get('flagged_wrong') or r.get('conflict_with'):
                            continue
                        if not (about_set & set(r.get('about', []))):
                            continue
                        clauses_old = [c.strip() for c in re.split(r'[，,；;]+', r['content']) if len(c.strip()) >= 3] or [r['content']]
                        for ca in clauses_new:
                            for cb in clauses_old:
                                reason = _detect_clause_conflict(ca, cb)
                                if reason:
                                    opposite_reason = f'与己知事实({r["id"]})相反: {reason}'
                                    break
                            if opposite_reason:
                                break
                        if opposite_reason:
                            break

                is_lie = (speaker_believes is False) or (not conflict and bool(opposite_reason))
                if is_lie:
                    if conflict:
                        logger.warning(
                            'Explicit lie also conflicts with higher-authority fact (turn=%d, reason=%s): %s vs %s',
                            turn, c_reason, content, c_with,
                        )
                        r_store['notices'].append({
                            'type': 'conflict_warning',
                            'turn': turn,
                            'turn_id': turn_id,
                            'content': content,
                            'conflict_with': c_with,
                            'conflict_reason': c_reason,
                            'message': f'转述“{content}”与高权威设定“{c_with}”存在冲突（{c_reason}）。',
                        })
                    lie_reason = opposite_reason or 'speaker_believes=false'
                    lie_content = f'我对{listener}说了假话：{content}'
                    lie_rid = make_record_id(speaker, lie_content, 'witnessed', turn, salt=f'lie_{idx}')
                    _upsert_record(records, _normalize_record({
                        'id': lie_rid,
                        'owner': speaker,
                        'about': list(dict.fromkeys(about + [listener])),
                        'content': lie_content,
                        'knowledge_source': 'witnessed',
                        'certainty': DEFAULT_CERTAINTY['witnessed'],
                        'truth': True,
                        'told_by': '',
                        'lie_ref': '',
                        'lie_reason': lie_reason,
                        'source_refs': copy.deepcopy(source_refs),
                        'created_turn': turn,
                        'last_hit_turn': turn,
                        'importance': 0.75,
                    }))
                    listener_rid = make_record_id(listener, content, 'told', turn, salt=f'told_{idx}')
                    _upsert_record(records, _normalize_record({
                        'id': listener_rid,
                        'owner': listener,
                        'about': about,
                        'content': content,
                        'knowledge_source': 'told',
                        'certainty': DEFAULT_CERTAINTY['told'],
                        'truth': False,
                        'told_by': speaker,
                        'lie_ref': lie_rid,
                        'lie_reason': lie_reason,
                        'conflict_with': c_with,
                        'conflict_reason': c_reason,
                        'source_refs': copy.deepcopy(source_refs),
                        'created_turn': turn,
                        'last_hit_turn': turn,
                        'importance': 0.65,
                    }))
                    stats['lies_modeled'] += 1
                    stats['told_written'] += 1
                    continue

                if conflict:
                    logger.warning(
                        'Told record conflicts with higher-authority fact (turn=%d, downgrade=%s, reason=%s): %s vs %s',
                        turn, downgrade_enabled, c_reason, content, c_with,
                    )
                    r_store['notices'].append({
                        'type': 'conflict_warning',
                        'turn': turn,
                        'turn_id': turn_id,
                        'content': content,
                        'conflict_with': c_with,
                        'conflict_reason': c_reason,
                        'message': f'转述“{content}”与高权威设定“{c_with}”存在冲突（{c_reason}）。',
                    })
                    if downgrade_enabled:
                        # 说话者误信，听者也得到 false_belief
                        sp_rid = make_record_id(speaker, content, 'false_belief', turn, salt=f'fb_sp_{idx}')
                        _upsert_record(records, _normalize_record({
                            'id': sp_rid,
                            'owner': speaker,
                            'about': about,
                            'content': content,
                            'knowledge_source': 'false_belief',
                            'certainty': 0.70,
                            'truth': False,
                            'told_by': '',
                            'lie_ref': '',
                            'source_refs': copy.deepcopy(source_refs),
                            'created_turn': turn,
                            'last_hit_turn': turn,
                            'importance': 0.60,
                            'conflict_with': c_with,
                            'conflict_reason': c_reason,
                        }))
                        li_rid = make_record_id(listener, content, 'false_belief', turn, salt=f'fb_li_{idx}')
                        _upsert_record(records, _normalize_record({
                            'id': li_rid,
                            'owner': listener,
                            'about': about,
                            'content': content,
                            'knowledge_source': 'false_belief',
                            'certainty': DEFAULT_CERTAINTY['told'],
                            'truth': False,
                            'told_by': speaker,
                            'lie_ref': '',
                            'source_refs': copy.deepcopy(source_refs),
                            'created_turn': turn,
                            'last_hit_turn': turn,
                            'importance': 0.60,
                            'conflict_with': c_with,
                            'conflict_reason': c_reason,
                        }))
                        stats['told_written'] += 1
                        continue

                # C2：truth 是世界真值。说话者自己相信不等于是真的，听者一律记 unknown；
                # 说谎路径（truth=False）与冲突降级路径（false_belief）不受影响。
                truth_val: bool | str = 'unknown'
                li_rid = make_record_id(listener, content, 'told', turn, salt=f'told_{idx}')
                _upsert_record(records, _normalize_record({
                    'id': li_rid,
                    'owner': listener,
                    'about': about,
                    'content': content,
                    'knowledge_source': 'told',
                    'certainty': DEFAULT_CERTAINTY['told'],
                    'truth': truth_val,
                    'told_by': speaker,
                    'lie_ref': '',
                    'source_refs': copy.deepcopy(source_refs),
                    'created_turn': turn,
                    'last_hit_turn': turn,
                    'importance': 0.65,
                    'conflict_with': c_with,
                    'conflict_reason': c_reason,
                }))
                stats['told_written'] += 1

        r_store['notices'] = r_store['notices'][-50:]
        stats['records_written'] = max(0, len(records) - records_count_before)

        # D2：按 retracted 关闭旧值（默认关）
        if is_supersede_enabled() and isinstance(raw_retracted_all, list) and isinstance(raw_retracted, list):
            _apply_retracted_supersede(
                records, facts, raw_retracted, turn, turn_id, stats,
                present_actors=present_actors,
            )

        save_world_facts_store(session_id, f_store)
        save_records_store(session_id, r_store)

    logger.info(
        'Memory extraction turn=%d raw_facts=%d raw_told=%d facts_truncated=%d told_truncated=%d '
        'rejected_conflict=%d rejected_offstage=%d corrections_blocked=%d records_written=%d lies=%d '
        'facts_as_speech=%d facts_as_speech_fallback=%d retracted_raw=%d retracted_truncated=%d '
        'retracted_matched=%d retracted_unmatched=%d records_superseded=%d facts_superseded=%d',
        turn,
        stats['raw_facts_count'],
        stats['raw_told_count'],
        stats['facts_truncated_by_limit'],
        stats['told_truncated_by_limit'],
        stats['facts_rejected_conflict'],
        stats['told_rejected_offstage'],
        stats['corrections_blocked_card'],
        stats['records_written'],
        stats['lies_modeled'],
        stats['facts_as_speech'],
        stats['facts_as_speech_fallback'],
        stats['retracted_raw_count'],
        stats['retracted_truncated_by_limit'],
        stats['retracted_matched'],
        stats['retracted_unmatched'],
        stats['records_superseded'],
        stats['facts_superseded'],
    )
    # 仅供调试/试用抽查，不落盘
    return stats


# ---------------------------------------------------------------------------
# M2: source_refs 回滚清理
# ---------------------------------------------------------------------------

def _ref_turn_number(ref: dict) -> int | None:
    if not isinstance(ref, dict):
        return None
    tid = str(ref.get('turn_id', '') or '').strip()
    m = re.match(r'^turn-(\d+)$', tid)
    if m:
        return int(m.group(1))
    if tid.isdigit():
        return int(tid)
    return None


def _cleanup_records_matching(session_id: str, target_turn: int, *, exact_only: bool = False) -> dict:
    """内部共享清理：exact_only=False 时清理 >= target_turn，True 时只清理 == target_turn。"""
    cutoff = int(target_turn or 0)
    if cutoff <= 0:
        return {
            'records_deleted': 0, 'records_detached': 0, 'facts_deleted': 0, 'facts_detached': 0,
            'notices_added': 0, 'records_supersede_restored': 0, 'facts_supersede_restored': 0,
        }

    r_path = records_path(session_id)
    f_path = world_facts_path(session_id)
    if not r_path.exists() and not f_path.exists():
        return {
            'records_deleted': 0, 'records_detached': 0, 'facts_deleted': 0, 'facts_detached': 0,
            'notices_added': 0, 'records_supersede_restored': 0, 'facts_supersede_restored': 0,
        }

    def _is_removed(ref: dict) -> bool:
        t = _ref_turn_number(ref) or 0
        return (t == cutoff) if exact_only else (t >= cutoff)

    summary = {
        'records_deleted': 0, 'records_detached': 0, 'facts_deleted': 0, 'facts_detached': 0,
        'notices_added': 0, 'records_supersede_restored': 0, 'facts_supersede_restored': 0,
    }

    with _RECORDS_LOCK:
        if r_path.exists():
            r_store = load_records_store(session_id)
            kept_records: list[dict] = []
            for rec in r_store['items']:
                # D2 回滚：superseded_turn 落在被清理范围内的恢复三字段
                sup_turn = int(rec.get('superseded_turn', 0) or 0)
                if sup_turn and _is_removed({'turn_id': f'turn-{sup_turn:04d}'}):
                    rec['superseded_turn'] = 0
                    rec['superseded_ref'] = ''
                    rec['superseded_reason'] = ''
                    summary['records_supersede_restored'] += 1
                refs = list(rec.get('source_refs') or [])
                if not refs:
                    kept_records.append(rec)
                    continue
                remaining = [r for r in refs if not _is_removed(r)]
                if len(remaining) == len(refs):
                    kept_records.append(rec)
                elif remaining:
                    rec['source_refs'] = remaining
                    kept_records.append(rec)
                    summary['records_detached'] += 1
                else:
                    summary['records_deleted'] += 1
                    if rec.get('pinned') or rec.get('flagged_wrong'):
                        tags = []
                        if rec.get('pinned'):
                            tags.append('置顶')
                        if rec.get('flagged_wrong'):
                            tags.append('标错')
                        tag_str = '/'.join(tags)
                        action_label = '重生成' if exact_only else '回滚/删除'
                        r_store['notices'].append({
                            'type': 'pinned_or_flagged_deleted',
                            'turn': cutoff,
                            'record_id': rec['id'],
                            'owner': rec['owner'],
                            'content': rec['content'],
                            'was_pinned': bool(rec.get('pinned')),
                            'was_flagged_wrong': bool(rec.get('flagged_wrong')),
                            'message': f"第 {cutoff} 轮{action_label}导致已{tag_str}的记忆被移除：{rec['content']}",
                            'timestamp': int(time.time() * 1000),
                        })
                        summary['notices_added'] += 1
            r_store['items'] = kept_records
            r_store['notices'] = r_store['notices'][-50:]
            save_records_store(session_id, r_store)

        if f_path.exists():
            f_store = load_world_facts_store(session_id)
            kept_facts: list[dict] = []
            for fact in f_store['items']:
                sup_turn = int(fact.get('superseded_turn', 0) or 0)
                if sup_turn and _is_removed({'turn_id': f'turn-{sup_turn:04d}'}):
                    fact['superseded_turn'] = 0
                    fact['superseded_ref'] = ''
                    fact['superseded_reason'] = ''
                    summary['facts_supersede_restored'] += 1
                refs = list(fact.get('source_refs') or [])
                if not refs:
                    kept_facts.append(fact)
                    continue
                remaining = [r for r in refs if not _is_removed(r)]
                if len(remaining) == len(refs):
                    kept_facts.append(fact)
                elif remaining:
                    fact['source_refs'] = remaining
                    kept_facts.append(fact)
                    summary['facts_detached'] += 1
                else:
                    summary['facts_deleted'] += 1
            f_store['items'] = kept_facts
            save_world_facts_store(session_id, f_store)

    return summary


def cleanup_records_from_turn(session_id: str, turn: int) -> dict:
    """回滚/删除 turn >= 指定轮次时，清理 records.json 与 world_facts.json。"""
    return _cleanup_records_matching(session_id, turn, exact_only=False)


def cleanup_records_for_turn(session_id: str, turn: int) -> dict:
    """单轮小结重新生成前，仅清理 source_refs 恰好指向 turn == 指定轮次的记录。"""
    return _cleanup_records_matching(session_id, turn, exact_only=True)


# ---------------------------------------------------------------------------
# M3: 候选池过滤、三车道 RRF 召回打分、去重与按人分组注入
# ---------------------------------------------------------------------------

def _format_source_tag(rec: dict) -> str:
    src = rec.get('knowledge_source', 'inferred')
    cert = float(rec.get('certainty', 0.5) or 0.5)
    told_by = str(rec.get('told_by', '') or '').strip()
    if src == 'witnessed':
        return '亲眼所见，确信' if cert >= 0.8 else '亲历所见'
    if src == 'read':
        return '亲眼读到，可信'
    if src == 'told':
        conf = '确信' if cert >= 0.8 else ('半信半疑' if cert >= 0.45 else '将信将疑')
        return f'听{told_by or "他人"}说，{conf}'
    if src == 'false_belief':
        if told_by:
            conf = '确信' if cert >= 0.8 else ('半信半疑' if cert >= 0.45 else '将信将疑')
            return f'听{told_by}说，{conf}'
        return '主观误认'
    if src == 'inferred':
        return '自行推断，存疑' if cert < 0.6 else '推断所得'
    if src == 'rumor':
        return '道听途说，存疑'
    return src


def _format_record_line(rec: dict) -> str:
    """格式化单条主观记录。注意：绝不向听者暴露 truth 字段。"""
    tag = _format_source_tag(rec)
    pin_mark = '[置顶] ' if rec.get('pinned') else ''
    conflict_mark = '（与设定冲突，存疑）' if rec.get('conflict_with') else ''
    return f"- {pin_mark}（{tag}）{rec['content']}{conflict_mark}"


def _format_fact_line(fact: dict) -> str:
    auth = fact.get('authority', 'inferred')
    auth_label = {
        'card': '角色卡设定',
        'lorebook': '世界书设定',
        'player_correction': '玩家纠正',
        'inferred': '已知事实',
    }.get(auth, '已知事实')
    conflict_mark = '（与设定冲突，存疑）' if fact.get('conflict_with') else ''
    return f"- （{auth_label}）{fact['content']}{conflict_mark}"


@_scoped_protagonists
def recall_memory_for_turn(
    session_id: str,
    *,
    query: str,
    state: dict,
    current_turn: int = 1,
    max_chars: int = 4000,
    baseline_facts: list[dict] | None = None,
    fixed_layer_text: str = '',
) -> dict:
    """对 records 与 world_facts 进行候选过滤、三车道 RRF + 结构打分、去重与配额截断。"""
    records = load_records(session_id)
    session_facts = load_world_facts(session_id)
    b_facts = baseline_facts if baseline_facts is not None else load_baseline_authority_facts()
    all_world_facts = list(session_facts) + list(b_facts)

    present_actors = _present_actors_from_state(state or {})
    present_set = set(present_actors)
    location = str((state or {}).get('location', '') or '').strip()
    if location in {'待确认', '未明'}:
        location = ''

    # 收集主角已知内容集合（用于判断 world_facts 主角是否已知，排除 inactive）
    pc_known_contents = {
        r['content'] for r in records
        if r.get('active', True) and not r.get('flagged_wrong') and is_protagonist_alias(r.get('owner', '')) and r.get('truth') is not False
        and not int(r.get('superseded_turn', 0) or 0)
    }

    trace_items: list[dict] = []
    candidates: list[dict] = []

    # 1. 过滤 records 候选池
    for rec in records:
        owner = canonical_owner(rec.get('owner', ''))
        if rec.get('active', True) and int(rec.get('superseded_turn', 0) or 0):
            trace_items.append({
                'id': rec['id'], 'kind': 'record', 'owner': owner, 'content': rec['content'],
                'about': rec.get('about', []), 'knowledge_source': rec.get('knowledge_source', ''),
                'certainty': rec.get('certainty', 0.5), 'block': '【召回记忆】',
                'score': 0.0, 'score_breakdown': {}, 'reasons': [],
                'pinned': bool(rec.get('pinned')), 'flagged_wrong': bool(rec.get('flagged_wrong')),
                'injected': False, 'drop_reason': 'superseded',
            })
            continue
        if not rec.get('active', True):
            trace_items.append({
                'id': rec['id'], 'kind': 'record', 'owner': owner, 'content': rec['content'],
                'about': rec.get('about', []), 'knowledge_source': rec.get('knowledge_source', ''),
                'certainty': rec.get('certainty', 0.5), 'block': '【召回记忆】',
                'score': 0.0, 'score_breakdown': {}, 'reasons': [],
                'pinned': bool(rec.get('pinned')), 'flagged_wrong': bool(rec.get('flagged_wrong')),
                'injected': False, 'drop_reason': 'inactive',
            })
            continue
        if rec.get('flagged_wrong'):
            trace_items.append({
                'id': rec['id'], 'kind': 'record', 'owner': owner, 'content': rec['content'],
                'about': rec.get('about', []), 'knowledge_source': rec.get('knowledge_source', ''),
                'certainty': rec.get('certainty', 0.5), 'block': '【召回记忆】',
                'score': 0.0, 'score_breakdown': {}, 'reasons': [],
                'pinned': bool(rec.get('pinned')), 'flagged_wrong': True,
                'injected': False, 'drop_reason': 'flagged_wrong',
            })
            continue
        if not _is_actor_present(owner, present_actors):
            trace_items.append({
                'id': rec['id'], 'kind': 'record', 'owner': owner, 'content': rec['content'],
                'about': rec.get('about', []), 'knowledge_source': rec.get('knowledge_source', ''),
                'certainty': rec.get('certainty', 0.5), 'block': '【召回记忆】',
                'score': 0.0, 'score_breakdown': {}, 'reasons': [],
                'pinned': bool(rec.get('pinned')), 'flagged_wrong': False,
                'injected': False, 'drop_reason': 'offstage',
            })
            continue
        candidates.append({'kind': 'record', 'item': rec, 'owner': owner})

    # 2. 过滤 world_facts 候选池（已在固定层的 card/lorebook 句子不进候选；not_known 只计数）
    not_known_count = 0
    fixed_norm = _fr_norm(fixed_layer_text) if fixed_layer_text else ''
    for fact in all_world_facts:
        if not fact.get('active', True):
            continue
        if int(fact.get('superseded_turn', 0) or 0):
            continue
        if fact.get('flagged_wrong'):
            trace_items.append({
                'id': fact.get('id', ''), 'kind': 'world_fact', 'owner': '客观世界事实',
                'content': fact['content'], 'about': fact.get('about', []),
                'knowledge_source': 'witnessed', 'certainty': fact.get('certainty', 0.9),
                'block': '【召回记忆】', 'score': 0.0, 'score_breakdown': {}, 'reasons': [],
                'pinned': False, 'flagged_wrong': True,
                'injected': False, 'drop_reason': 'flagged_wrong',
            })
            continue
        auth = fact.get('authority', 'inferred')
        if auth in {'card', 'lorebook'} and fixed_norm:
            fact_norm = _fr_norm(fact['content'])
            if fact_norm and fact_norm in fixed_norm:
                continue
        about_set = set(fact.get('about', []))
        is_pc_known = (auth == 'player_correction') or (fact['content'] in pc_known_contents)
        is_relevant_canon = (auth in {'card', 'lorebook'}) and (
            bool(about_set & present_set)
            or (location and location in about_set)
            or (location and location in fact['content'])
            or any(p != '主角' and p in fact['content'] for p in present_set)
        )
        if not (is_pc_known or is_relevant_canon):
            not_known_count += 1
            continue
        candidates.append({'kind': 'world_fact', 'item': fact, 'owner': '客观世界事实'})

    if not candidates:
        return {
            'recall_block': '',
            'injected_items': [],
            'injection_trace': trace_items,
            'skipped_counts': {'not_known': not_known_count},
            'char_count': 0,
        }

    # 3. 构造 fact_retrieval 输入以复用三车道 RRF
    synth_entities: dict[str, dict] = {}
    all_entity_names: set[str] = set(present_set)
    if location:
        all_entity_names.add(location)
    for c in candidates:
        for ab in (c['item'].get('about') or []):
            if ab:
                all_entity_names.add(ab)
    for name in sorted(all_entity_names):
        if name == '主角':
            continue
        synth_entities[name] = {'canonical': name, 'kind': 'npc', 'aliases': []}

    query_norm = _fr_norm(query)
    query_entities = {name for name in all_entity_names if _fr_norm(name) and _fr_norm(name) in query_norm}
    dictionary = sorted({_fr_norm(n) for n in all_entity_names if len(_fr_norm(n)) >= 2}, key=len, reverse=True)
    query_tokens = set(_fr_tokens(query, dictionary)) if query_norm else set()

    synth_facts: list[dict] = []
    for idx, c in enumerate(candidates):
        it = c['item']
        if c['kind'] == 'record':
            turn_num = int(it.get('created_turn', 0) or 0)
        else:
            ref_turns = [_ref_turn_number(r) or 0 for r in (it.get('source_refs') or [])]
            turn_num = max(ref_turns) if ref_turns else 0
        synth_facts.append({
            'id': idx,
            'turn': turn_num,
            'predicate': 'knows' if c['kind'] == 'record' else 'observation',
            'text': it['content'],
            'subject': c['owner'] if c['owner'] != '主角' else '',
            'entities': list(dict.fromkeys([c['owner']] + list(it.get('about') or []))),
        })

    rrf_hits = _fr_retrieve(
        synth_facts,
        synth_entities,
        query=query,
        recent_turns=3,
        limit=len(synth_facts),
        now_turn=max(1, int(current_turn or 1)),
    )
    rrf_by_idx = {h['fact_id']: h for h in rrf_hits}

    # 4. 计算综合得分与命中理由
    context_entity_set = set(present_set) | ({location} if location else set()) | query_entities
    scored_entries: list[dict] = []
    for idx, c in enumerate(candidates):
        it = c['item']
        is_rec = (c['kind'] == 'record')
        rrf_hit = rrf_by_idx.get(idx, {})
        rrf_score = float(rrf_hit.get('score', 0.0) or 0.0)
        lanes = rrf_hit.get('lanes', {}) or {}

        about_list = list(it.get('about') or [])
        about_hits = [ab for ab in about_list if ab in context_entity_set]
        about_bonus = 0.30 if about_hits else 0.0

        cert = float(it.get('certainty', 0.9 if not is_rec else 0.5) or 0.5)
        imp = float(it.get('importance', 0.7 if not is_rec else 0.5) or 0.5)
        cert_bonus = 0.15 * cert
        imp_bonus = 0.10 * imp
        is_low_rumor = is_rec and it.get('knowledge_source') == 'rumor' and cert < 0.4
        rumor_penalty = -0.20 if is_low_rumor else 0.0

        total_score = rrf_score + about_bonus + cert_bonus + imp_bonus + rumor_penalty

        reasons: list[str] = []
        if lanes:
            lane_str = ','.join(f'{k}#{v}' for k, v in lanes.items())
            reasons.append(f'车道:{lane_str}')
        if about_hits:
            reasons.append('实体:' + '、'.join(about_hits[:3]))
        if query_tokens:
            doc_toks = set(_fr_tokens(it['content'], dictionary))
            kw_hits = sorted(t for t in (query_tokens & doc_toks) if len(t) >= 2)[:3]
            if kw_hits:
                reasons.append('词:' + '、'.join(kw_hits))

        # 判断是否强制置顶
        pinned_active = False
        if is_rec and it.get('pinned'):
            if it.get('pin_when_present'):
                pinned_active = bool(about_hits) or (c['owner'] in present_set)
            else:
                pinned_active = True

        scored_entries.append({
            'id': it['id'],
            'kind': c['kind'],
            'owner': c['owner'],
            'item': it,
            'content': it['content'],
            'about': about_list,
            'knowledge_source': it.get('knowledge_source', it.get('authority', '')),
            'certainty': cert,
            'block': '【召回记忆】',
            'score': round(total_score, 4),
            'score_breakdown': {
                'rrf': round(rrf_score, 4),
                'about_bonus': round(about_bonus, 4),
                'certainty_bonus': round(cert_bonus, 4),
                'importance_bonus': round(imp_bonus, 4),
                'rumor_penalty': round(rumor_penalty, 4),
            },
            'reasons': reasons if reasons else (['置顶强制注入'] if pinned_active else ['基础候选']),
            'pinned': bool(is_rec and it.get('pinned')),
            'pinned_active': pinned_active,
            'flagged_wrong': False,
            'conflict_with': str(it.get('conflict_with', '') or ''),
            'conflict_reason': str(it.get('conflict_reason', '') or ''),
            'injected': False,
            'drop_reason': '',
        })

    # 5. 同文去重先于排序（优先级：主角记录 > NPC 记录 > 世界事实；同级按置顶与分数）
    def _dedup_priority(e: dict) -> tuple[int, int, float]:
        if e['kind'] == 'record':
            role_prio = 3 if is_protagonist_alias(e['owner']) else 2
        else:
            role_prio = 1
        return (1 if e['pinned_active'] else 0, role_prio, e['score'])

    scored_entries.sort(key=_dedup_priority, reverse=True)
    deduped_entries: list[dict] = []
    seen_texts: set[str] = set()
    for entry in scored_entries:
        norm_key = _fr_norm(entry['content'])
        if norm_key in seen_texts:
            entry['drop_reason'] = 'dedup'
            trace_items.append({k: v for k, v in entry.items() if k not in {'item', 'pinned_active'}})
            continue
        seen_texts.add(norm_key)
        deduped_entries.append(entry)

    # 6. pinned 优先（按分数降序），均计入配额；超限按分数丢弃并写 drop_reason
    pinned_list = [e for e in deduped_entries if e['pinned_active']]
    pinned_list.sort(key=lambda e: e['score'], reverse=True)
    normal_list = [e for e in deduped_entries if not e['pinned_active']]
    normal_list.sort(key=lambda e: e['score'], reverse=True)
    ordered = pinned_list + normal_list

    header_intro = '以下为各在场角色的主观记忆与已知事实，请严格按角色各自视角与可信度使用，不可把某人的误信、秘密或说谎真相泄露给不知情的听者。'
    used_chars = len(header_intro) + 2
    injected: list[dict] = []
    seen_groups: set[str] = set()

    for entry in ordered:
        line = _format_record_line(entry['item']) if entry['kind'] == 'record' else _format_fact_line(entry['item'])
        grp_overhead = (len(f"### {entry['owner']}\n") if entry['owner'] not in seen_groups else 0)
        line_cost = len(line) + 1 + grp_overhead
        if used_chars + line_cost <= max_chars:
            entry['injected'] = True
            entry['rendered_line'] = line
            used_chars += line_cost
            seen_groups.add(entry['owner'])
            injected.append(entry)
        else:
            entry['drop_reason'] = 'quota_pinned' if entry['pinned_active'] else 'quota'
        trace_items.append({k: v for k, v in entry.items() if k not in {'item', 'pinned_active'}})

    # 更新被命中的 records 的 last_hit_turn
    hit_rec_ids = {e['id'] for e in injected if e['kind'] == 'record'}
    if hit_rec_ids and current_turn > 0:
        with _RECORDS_LOCK:
            r_store = load_records_store(session_id)
            changed = False
            for r in r_store['items']:
                if r['id'] in hit_rec_ids and int(r.get('last_hit_turn', 0) or 0) < current_turn:
                    r['last_hit_turn'] = int(current_turn)
                    changed = True
            if changed:
                save_records_store(session_id, r_store)

    # 7. 按人分组渲染
    recall_entries = [
        {
            'id': e['id'],
            'owner': e['owner'],
            'line': e['rendered_line'],
            'score': e['score'],
            'pinned': e['pinned_active'],
        }
        for e in injected
    ]
    recall_block = render_recall_block(header_intro, recall_entries)
    return {
        'recall_block': recall_block,
        'recall_header': header_intro,
        'recall_entries': recall_entries,
        'injected_items': [{k: v for k, v in e.items() if k not in {'item', 'pinned_active', 'rendered_line'}} for e in injected],
        'injection_trace': trace_items,
        'skipped_counts': {'not_known': not_known_count},
        'char_count': len(recall_block),
    }


def render_recall_block(header_intro: str, entries: list[dict]) -> str:
    """将保留的召回条目按人分组渲染为【召回记忆】正文。"""
    if not entries:
        return ''
    groups: dict[str, list[str]] = {}
    for entry in entries:
        groups.setdefault(str(entry.get('owner', '') or '未知'), []).append(str(entry.get('line', '') or ''))
    lines = [header_intro] if header_intro else []
    for grp, grp_lines in groups.items():
        lines.append(f'### {grp}')
        lines.extend(grp_lines)
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# M4: 置顶 / 标错操作
# ---------------------------------------------------------------------------

def set_record_pin(
    session_id: str,
    record_id: str,
    *,
    pinned: bool = True,
    pin_when_present: bool = False,
) -> dict | None:
    """置顶或取消置顶一条主观记录，可选“仅相关人物在场时”。"""
    rid = str(record_id or '').strip()
    if not rid:
        return None
    with _RECORDS_LOCK:
        store = load_records_store(session_id)
        target = None
        for rec in store['items']:
            if rec['id'] == rid:
                rec['pinned'] = bool(pinned)
                rec['pin_when_present'] = bool(pin_when_present) if pinned else False
                target = copy.deepcopy(rec)
                break
        if target is not None:
            save_records_store(session_id, store)
        return target


def _ref_key_set(refs: list) -> frozenset:
    """source_refs 的 (turn_id, hash) 集合，用于判断是否为同源副本。"""
    keys = set()
    for ref in (refs or []):
        if isinstance(ref, dict):
            keys.add((str(ref.get('turn_id', '') or ''), str(ref.get('hash', '') or '')))
    return frozenset(keys)


def set_record_flag(
    session_id: str,
    record_id: str,
    *,
    flagged_wrong: bool = True,
    correction: str = '',
    baseline_facts: list[dict] | None = None,
) -> dict | None:
    """标错或撤销标错一条主观记录；若附更正文本且不与角色卡冲突，生成一条 player_correction 事实。"""
    rid = str(record_id or '').strip()
    if not rid:
        return None
    corr_text = str(correction or '').strip()
    with _RECORDS_LOCK:
        r_store = load_records_store(session_id)
        f_store: dict | None = None

        def _facts_store() -> dict:
            nonlocal f_store
            if f_store is None:
                f_store = load_world_facts_store(session_id)
            return f_store

        target = None
        for rec in r_store['items']:
            if rec['id'] == rid:
                rec['flagged_wrong'] = bool(flagged_wrong)
                target = copy.deepcopy(rec)
                break
        if target is None:
            return None

        # H4-1：同源同文副本（同 content + 同 source_refs）一并标错/撒错。
        # 只扩到 witnessed 记录与 world_fact，不扩到 told/false_belief/secret。
        affected_ids = [rid]
        target_refs = _ref_key_set(target.get('source_refs') or [])
        if target_refs:
            for rec in r_store['items']:
                if rec['id'] == rid:
                    continue
                if rec.get('knowledge_source') != 'witnessed':
                    continue
                if rec['content'] != target['content']:
                    continue
                if _ref_key_set(rec.get('source_refs') or []) != target_refs:
                    continue
                rec['flagged_wrong'] = bool(flagged_wrong)
                affected_ids.append(rec['id'])
            for fact in _facts_store()['items']:
                if fact['content'] != target['content']:
                    continue
                if _ref_key_set(fact.get('source_refs') or []) != target_refs:
                    continue
                fact['flagged_wrong'] = bool(flagged_wrong)
                affected_ids.append(fact['id'])

        # P2：secret 组内同文误信一并标错（同 secret_group_id + secret_role=='misbelief' + content 完全相同）。
        # 只扩到记录，不扩到 owner/knower/suspect，不扩到 world_facts，不扩到同组不同文的 misbelief。
        if (target.get('origin') == 'secret'
                and target.get('secret_role') == 'misbelief'
                and str(target.get('secret_group_id', '') or '')):
            group_id = target['secret_group_id']
            for rec in r_store['items']:
                if rec['id'] == rid:
                    continue
                if rec.get('origin') != 'secret':
                    continue
                if rec.get('secret_role') != 'misbelief':
                    continue
                if str(rec.get('secret_group_id', '') or '') != group_id:
                    continue
                if rec.get('content') != target.get('content'):
                    continue
                rec['flagged_wrong'] = bool(flagged_wrong)
                if rec['id'] not in affected_ids:
                    affected_ids.append(rec['id'])

        created_fact = None
        notice = None
        if flagged_wrong and corr_text:
            b_facts = baseline_facts if baseline_facts is not None else load_baseline_authority_facts()
            conflict = find_higher_authority_conflict(
                corr_text, target.get('about', []), 'player_correction', f_store['items'], baseline_facts=b_facts,
            )
            downgrade_enabled = is_conflict_downgrade_enabled()
            c_with = conflict.get('content', '') if conflict else ''
            c_reason = conflict.get('reason', '') if conflict else ''
            if conflict and conflict.get('authority') == 'card':
                notice = {
                    'type': 'correction_card_conflict',
                    'turn': 0,
                    'content': corr_text,
                    'conflict_with': c_with,
                    'conflict_reason': c_reason,
                    'message': (
                        f'玩家更正“{corr_text}”与角色卡设定“{c_with}”冲突（{c_reason}），'
                        + ('未自动写入。' if downgrade_enabled else '已标记冲突并写入。')
                    ),
                    'timestamp': int(time.time() * 1000),
                }
                r_store['notices'].append(notice)
                r_store['notices'] = r_store['notices'][-50:]
            if not (conflict and conflict.get('authority') == 'card' and downgrade_enabled):
                facts_items = _facts_store()['items']
                fid = make_fact_id('player_correction', corr_text, salt=rid)
                created_fact = _upsert_world_fact(facts_items, _normalize_world_fact({
                    'id': fid,
                    'content': corr_text,
                    'about': list(target.get('about', [])),
                    'authority': 'player_correction',
                    'source_refs': [],
                    'conflict_with': c_with,
                    'conflict_reason': c_reason,
                }))

        if f_store is not None:
            save_world_facts_store(session_id, f_store)
        save_records_store(session_id, r_store)
        return {
            'record': target,
            'correction_fact': created_fact,
            'notice': notice,
            'affected_ids': affected_ids,
        }
