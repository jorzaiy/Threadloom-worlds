#!/usr/bin/env python3
import json
import re
from importlib import import_module
from pathlib import Path

from character_assets import load_system_npcs
from keeper_record_retriever import retrieve_keeper_records
from npc_bootstrap_agent import load_npc_registry
from object_bootstrap_agent import load_object_registry
from clue_bootstrap_agent import load_clue_registry
from player_profile import build_player_profile_detail_sections, format_player_profile_detail_sections, load_effective_player_profile, render_runtime_player_profile_markdown
from selector import build_selector_decision
from runtime_store import filter_committed_history_items, is_complete_assistant_item, load_canon, load_context, load_event_summaries, load_history_pair_count, load_history_turn_pair, load_persona_index, load_recent_history, load_state, load_summary, load_summary_chunks
try:
    from simple_memory import build_memory_context, load_simple_state
except ImportError:
    from .simple_memory import build_memory_context, load_simple_state
from paths import APP_ROOT, SHARED_ROOT, read_json_file, resolve_layered_source
from name_sanitizer import protagonist_names

ROOT = SHARED_ROOT
RUNTIME_WEB = APP_ROOT
CONFIG = RUNTIME_WEB / 'config' / 'runtime.json'


def read_text(path: Path) -> str:
    return path.read_text(encoding='utf-8') if path.exists() else ''


def read_json(path: Path):
    return read_json_file(path) if path.exists() else {}


def _distilled_lore_paths(lorebook_path: Path) -> tuple[Path, Path]:
    return lorebook_path.parent / 'lorebook-foundation.json', lorebook_path.parent / 'lorebook-index.json'


def _normalize_compact_text(text: str) -> str:
    return ' '.join(str(text or '').split()).strip()


def _short_lore_text(text: str, limit: int) -> str:
    value = _normalize_compact_text(text)
    if not value:
        return ''
    if limit <= 0 or len(value) <= limit:
        return value
    return value[: max(0, limit - 3)] + '...'


def _lorebook_match_score(entry: dict, trigger_lower: str) -> tuple[int, int]:
    score = int(entry.get('priority', 0) or 0)
    keyword_hits = 0
    title = str(entry.get('title', '') or '').strip()
    runtime_scope = str(entry.get('runtimeScope', '') or '').strip()
    entry_type = str(entry.get('entryType', '') or '').strip()
    if runtime_scope == 'archive_only' or entry_type == 'runtime_dump':
        return -10**9, 0
    if runtime_scope == 'foundation':
        score += 6
    if entry.get('featured'):
        score += 4
    if entry_type in {'npc', 'cast'}:
        score += 2
    if title and title.lower() in trigger_lower:
        score += 8
        keyword_hits += 1
    for kw in entry.get('keywords', []) or []:
        token = str(kw or '').strip()
        if not token:
            continue
        if token.lower() in trigger_lower:
            score += 6
            keyword_hits += 1
    return score, keyword_hits


def _take_scored_entries(
    selected: list[dict],
    seen_ids: set[str],
    scored_items: list[tuple[int, dict]],
    *,
    limit: int,
) -> None:
    if limit <= 0:
        return
    for _score, entry in scored_items:
        if limit <= 0:
            break
        entry_id = str(entry.get('id', entry.get('title', '')) or '').strip()
        if not entry_id or entry_id in seen_ids:
            continue
        selected.append(entry)
        seen_ids.add(entry_id)
        limit -= 1


def load_lorebook(
    lorebook_path: Path,
    trigger_text: str,
    *,
    max_entries: int = 12,
    min_entries: int = 2,
    include_always_on: bool = True,
    always_on_limit: int = 3,
    matched_limit: int = 4,
    foundation_rule_limit: int = 1,
    foundation_world_limit: int = 1,
    foundation_faction_limit: int = 1,
    situational_faction_limit: int = 1,
    situational_history_limit: int = 1,
    situational_entry_limit: int = 2,
) -> list[dict]:
    """按预算加载世界书，避免 alwaysOn 整块压过最近窗口。"""
    data = read_json(lorebook_path)
    entries = data.get('entries', [])
    selected: list[dict] = []
    seen_ids: set[str] = set()
    trigger_lower = trigger_text.lower()

    always_on_scored: list[tuple[int, dict]] = []
    matched_scored: list[tuple[int, dict]] = []
    for entry in entries:
        entry_id = str(entry.get('id', entry.get('title', '')) or '').strip()
        if not entry_id:
            continue
        score, keyword_hits = _lorebook_match_score(entry, trigger_lower)
        runtime_scope = str(entry.get('runtimeScope', '') or '').strip()
        if score < -10**8:
            continue
        include_as_foundation = bool(entry.get('alwaysOn')) or runtime_scope == 'foundation'
        if include_as_foundation:
            if include_always_on:
                always_on_scored.append((score, entry))
            continue
        if keyword_hits > 0:
            matched_scored.append((score, entry))

    always_on_scored.sort(key=lambda item: item[0], reverse=True)
    matched_scored.sort(key=lambda item: item[0], reverse=True)
    all_scored = sorted(always_on_scored + matched_scored, key=lambda item: item[0], reverse=True)

    foundation_buckets = {
        'rule': [],
        'world': [],
        'faction': [],
        'other': [],
    }
    for item in always_on_scored:
        entry = item[1]
        entry_type = str(entry.get('entryType', '') or '').strip()
        if entry_type == 'rule':
            foundation_buckets['rule'].append(item)
        elif entry_type in {'world', 'region'}:
            foundation_buckets['world'].append(item)
        elif entry_type == 'faction':
            foundation_buckets['faction'].append(item)
        else:
            foundation_buckets['other'].append(item)

    foundation_budget_used = 0
    _take_scored_entries(selected, seen_ids, foundation_buckets['rule'], limit=min(always_on_limit, foundation_rule_limit))
    foundation_budget_used = len(selected)
    remaining_always_on = max(0, always_on_limit - foundation_budget_used)
    _take_scored_entries(selected, seen_ids, foundation_buckets['world'], limit=min(remaining_always_on, foundation_world_limit))
    foundation_budget_used = len(selected)
    remaining_always_on = max(0, always_on_limit - foundation_budget_used)
    _take_scored_entries(selected, seen_ids, foundation_buckets['faction'], limit=min(remaining_always_on, foundation_faction_limit))
    foundation_budget_used = len(selected)
    remaining_always_on = max(0, always_on_limit - foundation_budget_used)
    _take_scored_entries(selected, seen_ids, foundation_buckets['other'], limit=remaining_always_on)

    situational_buckets = {
        'faction': [],
        'history': [],
        'entry': [],
        'other': [],
    }
    for item in matched_scored:
        entry = item[1]
        entry_type = str(entry.get('entryType', '') or '').strip()
        if entry_type == 'faction':
            situational_buckets['faction'].append(item)
        elif entry_type == 'history':
            situational_buckets['history'].append(item)
        elif entry_type in {'entry', 'region', 'npc', 'cast'}:
            situational_buckets['entry'].append(item)
        else:
            situational_buckets['other'].append(item)

    matched_budget_used = 0
    _take_scored_entries(selected, seen_ids, situational_buckets['faction'], limit=min(matched_limit, situational_faction_limit))
    matched_budget_used = len(selected) - foundation_budget_used
    remaining_matched = max(0, matched_limit - matched_budget_used)
    _take_scored_entries(selected, seen_ids, situational_buckets['history'], limit=min(remaining_matched, situational_history_limit))
    matched_budget_used = len(selected) - foundation_budget_used
    remaining_matched = max(0, matched_limit - matched_budget_used)
    _take_scored_entries(selected, seen_ids, situational_buckets['entry'], limit=min(remaining_matched, situational_entry_limit))
    matched_budget_used = len(selected) - foundation_budget_used
    remaining_matched = max(0, matched_limit - matched_budget_used)
    _take_scored_entries(selected, seen_ids, situational_buckets['other'], limit=remaining_matched)

    minimum_target = min(max_entries, max(0, min_entries))
    if len(selected) < minimum_target:
        for pool in (always_on_scored, matched_scored, all_scored):
            for _score, entry in pool:
                if len(selected) >= minimum_target:
                    break
                entry_id = str(entry.get('id', entry.get('title', '')) or '').strip()
                if entry_id in seen_ids:
                    continue
                selected.append(entry)
                seen_ids.add(entry_id)
            if len(selected) >= minimum_target:
                break

    return selected[:max_entries]


def format_lorebook_entries(entries: list[dict], *, max_entry_chars: int = 320, max_total_chars: int = 2200) -> str:
    """将世界书条目压缩为 narrator 可用的摘要形态。"""
    if not entries:
        return '暂无相关世界书条目'

    lines = []
    total_chars = 0
    for entry in entries:
        title = entry.get('title', entry.get('id', '未命名'))
        content = _short_lore_text(entry.get('content', ''), max_entry_chars)
        if not content:
            continue
        block = f"### {title}\n{content}\n"
        if lines and total_chars + len(block) > max_total_chars:
            break
        if not lines and len(block) > max_total_chars:
            allowed = max(80, max_total_chars - len(f"### {title}\n") - 1)
            block = f"### {title}\n{_short_lore_text(content, allowed)}\n"
        lines.append(block.rstrip())
        total_chars += len(block)
    return '\n\n'.join(lines).strip() if lines else '暂无相关世界书条目'


def summarize_lorebook_entries(entries: list[dict], *, max_entry_chars: int = 320, max_total_chars: int = 2200) -> dict:
    blocks = []
    total_chars = 0
    items = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get('title', entry.get('id', '未命名')) or '未命名').strip()
        content = _short_lore_text(entry.get('content', ''), max_entry_chars)
        if not content:
            continue
        block = f"### {title}\n{content}\n"
        if blocks and total_chars + len(block) > max_total_chars:
            break
        if not blocks and len(block) > max_total_chars:
            allowed = max(80, max_total_chars - len(f"### {title}\n") - 1)
            content = _short_lore_text(content, allowed)
            block = f"### {title}\n{content}\n"
        blocks.append(block.rstrip())
        item_chars = len(block.rstrip())
        total_chars += len(block)
        items.append({
            'id': str(entry.get('id', '') or '').strip(),
            'title': title,
            'entryType': str(entry.get('entryType', '') or '').strip() or 'entry',
            'runtimeScope': str(entry.get('runtimeScope', '') or '').strip() or 'situational',
            'featured': bool(entry.get('featured', False)),
            'priority': int(entry.get('priority', 0) or 0),
            'injected_chars': item_chars,
        })
    return {
        'text': '\n\n'.join(blocks).strip() if blocks else '暂无相关世界书条目',
        'items': items,
        'total_chars': len('\n\n'.join(blocks).strip()) if blocks else 0,
    }


def select_lorebook_text_for_turn(lorebook_summary: dict, lorebook_index_hits: dict, *, opening_lorebook_turn: bool, lorebook_source_hits: dict | None = None) -> str:
    if opening_lorebook_turn:
        return str(lorebook_summary.get('text', '') or '')
    if isinstance(lorebook_source_hits, dict) and str(lorebook_source_hits.get('text', '') or '').strip():
        return str(lorebook_source_hits.get('text', '') or '')
    return str(lorebook_index_hits.get('text', '') or '') or str(lorebook_summary.get('text', '') or '')


def format_lorebook_foundation(path: Path, *, max_rule_chars: int = 180, max_total_chars: int = 1600) -> dict:
    data = read_json(path)
    rules = data.get('rules', []) if isinstance(data.get('rules', []), list) else []
    blocks = []
    items = []
    total = 0
    for item in rules:
        if not isinstance(item, dict):
            continue
        title = str(item.get('title', '') or '世界基础').strip()
        text = _short_lore_text(item.get('text', ''), max_rule_chars)
        if not text:
            continue
        block = f'- {title}: {text}'
        if blocks and total + len(block) > max_total_chars:
            break
        blocks.append(block)
        total += len(block)
        items.append({
            'title': title,
            'category': str(item.get('category', '') or '').strip(),
            'source_entry_ids': item.get('source_entry_ids', []) if isinstance(item.get('source_entry_ids', []), list) else [],
        })
    return {
        'text': '\n'.join(blocks).strip(),
        'items': items,
        'provider': str(data.get('provider', '') or '').strip(),
        'total_chars': len('\n'.join(blocks).strip()) if blocks else 0,
    }


def load_lorebook_index_hits(path: Path, trigger_text: str, *, limit: int = 4, max_item_chars: int = 220, max_total_chars: int = 1200) -> dict:
    data = read_json(path)
    items = data.get('items', []) if isinstance(data.get('items', []), list) else []
    trigger_lower = str(trigger_text or '').lower()
    scored: list[tuple[int, dict, list[str]]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get('title', '') or '').strip()
        keywords = [str(x or '').strip() for x in (item.get('keywords', []) or []) if str(x or '').strip()] if isinstance(item.get('keywords', []), list) else []
        hits = []
        score = 0
        if title and title.lower() in trigger_lower:
            score += 6
            hits.append(title)
        for keyword in keywords:
            if keyword.lower() in trigger_lower:
                score += 4
                hits.append(keyword)
        if score <= 0:
            continue
        scored.append((score, item, hits[:6]))
    scored.sort(key=lambda row: row[0], reverse=True)
    blocks = []
    hit_items = []
    total = 0
    for score, item, hits in scored[:limit]:
        title = str(item.get('title', '') or '世界书线索').strip()
        summary = _short_lore_text(item.get('summary', ''), max_item_chars)
        if not summary:
            continue
        block = f"### {title}\n{summary}"
        if blocks and total + len(block) > max_total_chars:
            break
        blocks.append(block)
        total += len(block)
        hit_items.append({
            'id': str(item.get('id', '') or '').strip(),
            'title': title,
            'score': score,
            'keyword_hits': hits,
            'category': str(item.get('category', '') or '').strip(),
            'source_entry_ids': item.get('source_entry_ids', []) if isinstance(item.get('source_entry_ids', []), list) else [],
        })
    return {
        'text': '\n\n'.join(blocks).strip(),
        'items': hit_items,
        'provider': str(data.get('provider', '') or '').strip(),
        'total_chars': len('\n\n'.join(blocks).strip()) if blocks else 0,
    }


def load_lorebook_source_hits(lorebook_path: Path, index_hits: dict, *, max_entry_chars: int = 900, max_total_chars: int = 1800) -> dict:
    data = read_json(lorebook_path)
    entries = data.get('entries', []) if isinstance(data.get('entries', []), list) else []
    entries_by_id = {
        str(entry.get('id', entry.get('title', '')) or '').strip(): entry
        for entry in entries
        if isinstance(entry, dict) and str(entry.get('id', entry.get('title', '')) or '').strip()
    }
    blocks = []
    items = []
    seen_ids = set()
    total = 0
    for hit in index_hits.get('items', []) if isinstance(index_hits, dict) else []:
        if not isinstance(hit, dict):
            continue
        source_ids = [str(x or '').strip() for x in (hit.get('source_entry_ids', []) or []) if str(x or '').strip()] if isinstance(hit.get('source_entry_ids', []), list) else []
        for source_id in source_ids:
            if source_id in seen_ids:
                continue
            entry = entries_by_id.get(source_id)
            if not isinstance(entry, dict):
                continue
            title = str(entry.get('title', entry.get('id', '世界书条目')) or '世界书条目').strip()
            content = _short_lore_text(entry.get('content', ''), max_entry_chars)
            if not content:
                continue
            block = f"### {title}\n{content}"
            if blocks and total + len(block) > max_total_chars:
                break
            if not blocks and len(block) > max_total_chars:
                allowed = max(120, max_total_chars - len(f"### {title}\n") - 1)
                content = _short_lore_text(entry.get('content', ''), allowed)
                block = f"### {title}\n{content}"
            blocks.append(block)
            total += len(block)
            seen_ids.add(source_id)
            items.append({
                'id': source_id,
                'title': title,
                'source_index_id': str(hit.get('id', '') or '').strip(),
                'index_score': int(hit.get('score', 0) or 0),
                'keyword_hits': hit.get('keyword_hits', []) if isinstance(hit.get('keyword_hits', []), list) else [],
                'injected_chars': len(block),
            })
        if total >= max_total_chars:
            break
    return {
        'text': '\n\n'.join(blocks).strip(),
        'items': items,
        'total_chars': len('\n\n'.join(blocks).strip()) if blocks else 0,
    }


def extract_lorebook_npc_candidates(entries: list[dict], onstage: list[str], relevant: list[str], limit: int = 8) -> list[dict]:
    names_in_use = set(onstage or []) | set(relevant or [])
    candidates: list[dict] = []
    seen: set[str] = set()
    for entry in entries:
        title = (entry.get('title') or '').strip()
        if not title.startswith('NPC：'):
            continue
        npc_name = title.split('NPC：', 1)[1].split('/', 1)[0].strip()
        if not npc_name or npc_name in names_in_use or npc_name in seen:
            continue
        seen.add(npc_name)
        candidates.append({
            'name': npc_name,
            'title': title,
            'summary': (entry.get('content') or '').strip(),
            'priority': entry.get('priority', 0),
            'source': 'lorebook_npc',
        })
        if len(candidates) >= limit:
            break
    return candidates


def extract_system_npc_candidates(onstage: list[str], relevant: list[str], limit: int = 8) -> list[dict]:
    data = load_system_npcs()
    core_items = data.get('core', []) if isinstance(data.get('core', []), list) else []
    faction_items = data.get('faction_named', []) if isinstance(data.get('faction_named', []), list) else []
    roster_items = data.get('roster', []) if isinstance(data.get('roster', []), list) else []
    names_in_use = set(onstage or []) | set(relevant or [])
    candidates: list[dict] = []
    seen: set[str] = set()
    bucket_label = {
        'core': 'system_npc',
        'faction_named': 'system_npc_faction',
        'roster': 'system_npc_roster',
    }
    for bucket_name, bucket in (
        ('core', core_items),
        ('faction_named', faction_items),
        ('roster', roster_items),
    ):
        for item in bucket:
            if not isinstance(item, dict):
                continue
            name = str(item.get('name', '') or '').strip()
            if not name or name in names_in_use or name in seen:
                continue
            seen.add(name)
            candidates.append({
                'name': name,
                'title': f"系统级 NPC：{name}",
                'summary': str(item.get('summary', '') or '').strip(),
                'priority': int(item.get('priority', 0) or 0),
                'faction': str(item.get('faction', '') or '').strip(),
                'role_label': str(item.get('role_label', '') or '').strip(),
                'source': bucket_label.get(bucket_name, 'system_npc'),
            })
            if len(candidates) >= limit:
                return candidates
    return candidates


def _extract_keyword_names(entries: list[dict], names_in_use: set[str]) -> list[str]:
    """Extract NPC names from lorebook entry keywords."""
    names: list[str] = []
    for entry in entries:
        for kw in entry.get('keywords', []) or []:
            token = (kw or '').strip()
            if not token or len(token) < 2 or len(token) > 8:
                continue
            title = (entry.get('title') or '').strip()
            if token == title:
                continue
            if token in names_in_use or token in names:
                continue
            names.append(token)
    return names


def build_featured_cast(lorebook_path: Path, trigger_text: str, onstage: list[str], relevant: list[str], limit: int = 10) -> list[dict]:
    data = read_json(lorebook_path)
    entries = data.get('entries', [])
    names_in_use = set(onstage or []) | set(relevant or [])

    featured_entries = [
        entry for entry in entries
        if entry.get('entryType') == 'cast'
        or entry.get('featured')
        or (entry.get('priority', 0) or 0) >= 50
    ]
    if not featured_entries:
        featured_entries = [
            entry for entry in entries
            if (entry.get('priority', 0) or 0) >= 20
            and not (entry.get('title') or '').strip().startswith('NPC：')
        ]

    trigger_lower = trigger_text.lower()
    scored: list[tuple[int, dict]] = []
    seen: set[str] = set()
    for entry in featured_entries:
        title = (entry.get('title') or '').strip()
        content = (entry.get('content') or '').strip()
        base_score = int(entry.get('priority', 0) or 0)
        keywords = entry.get('keywords', []) or []
        keyword_bonus = 0
        if any((kw or '').lower() in trigger_lower for kw in keywords):
            keyword_bonus += 8
        candidate_names = _extract_keyword_names([entry], names_in_use)
        for name in candidate_names:
            if name in names_in_use or name in seen:
                continue
            seen.add(name)
            score = base_score + keyword_bonus
            if name in trigger_text:
                score += 10
            scored.append((score, {
                'name': name,
                'title': f'世界书 / {title}',
                'summary': content,
                'priority': score,
                'source': 'featured_cast',
            }))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [item for _score, item in scored[:limit]]


def load_runtime_config() -> dict:
    module_name = f'{__package__}.model_config' if __package__ else 'model_config'
    return import_module(module_name).load_runtime_config()


def resolve_source(path_str: str) -> Path:
    return resolve_layered_source(path_str)


def extract_prefixed_value(text: str, prefix: str, fallback: str = '待确认') -> str:
    for line in text.splitlines():
        if line.startswith(prefix):
            return line.split('：', 1)[1].strip().rstrip('。')
    return fallback


def extract_section_lines(text: str, section: str):
    lines = text.splitlines()
    out = []
    in_section = False
    for line in lines:
        if line.startswith('## '):
            in_section = line.strip() == f'## {section}'
            if in_section:
                continue
            elif out:
                break
        elif in_section:
            out.append(line)
    return out


def extract_scene_entities(state_text: str) -> list[dict]:
    lines = extract_section_lines(state_text, 'Scene Entities')
    entities = []
    current = None
    for line in lines:
        if line.startswith('- entity_id:'):
            if current:
                entities.append(current)
            current = {
                'entity_id': line.split(':', 1)[1].strip(),
                'primary_label': '',
                'aliases': [],
                'role_label': '待确认',
                'onstage': False,
                'possible_link': None,
            }
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped.startswith('- 当前主称呼：'):
            current['primary_label'] = stripped.split('：', 1)[1].strip()
        elif stripped.startswith('- 其他称呼：'):
            raw = stripped.split('：', 1)[1].strip()
            current['aliases'] = [x.strip() for x in raw.split('/') if x.strip()]
        elif stripped.startswith('- 身份标签：'):
            current['role_label'] = stripped.split('：', 1)[1].strip()
        elif stripped.startswith('- 是否当前在场：'):
            current['onstage'] = stripped.split('：', 1)[1].strip().startswith('是')
        elif stripped.startswith('- 可能关联：'):
            current['possible_link'] = stripped.split('：', 1)[1].strip()
    if current:
        entities.append(current)
    return entities


def extract_named_entries(state_text: str, section: str):
    names = []
    for line in extract_section_lines(state_text, section):
        if line.startswith('- ') and '：' in line:
            name = line[2:].split('：', 1)[0].strip()
            if any(name.startswith(x) for x in ['暂无', '参考模板', '单个活跃 NPC']):
                continue
            names.append(name)
    return names


def load_persona_summaries(names: list[str], limit: int = 6, session_id: str | None = None) -> list[dict]:
    persona_index = load_persona_index(session_id)
    if not persona_index:
        return []
    out = []
    ordered_names = list(dict.fromkeys(names or []))
    for display in ordered_names:
        data = persona_index.get(display)
        if not data:
            continue
        hooks = data.get('persona_seed', {}).get('runtime_hooks', {})
        out.append({
            'name': display,
            'layer': data.get('seed_layer', 'scene'),
            'tier': data.get('seed_confidence_tier', 'normal'),
            'mbti': data.get('persona_seed', {}).get('mbti', {}),
            'archetype': data.get('persona_seed', {}).get('archetype', {}),
            'hooks': {
                'decision_style': hooks.get('decision_style', {}).get('value', '待确认'),
                'social_strategy': hooks.get('social_strategy', {}).get('value', '待确认'),
                'conflict_style': hooks.get('conflict_style', {}).get('value', '待确认'),
                'speech_rhythm': hooks.get('speech_rhythm', {}).get('value', '待确认'),
                'stress_response': hooks.get('stress_response', {}).get('value', '待确认'),
            }
        })
        if len(out) >= limit:
            break
    return out[:limit]


def select_persona_summaries_for_runtime(names: list[str], *, session_id: str | None = None, unified_memory_transaction: bool = False) -> list[dict]:
    if unified_memory_transaction:
        return []
    return load_persona_summaries(names, session_id=session_id)


def _format_persona_profile_content(seed: dict) -> str:
    identity = seed.get('identity', {}) if isinstance(seed.get('identity', {}), dict) else {}
    persona_seed = seed.get('persona_seed', {}) if isinstance(seed.get('persona_seed', {}), dict) else {}
    hooks = persona_seed.get('runtime_hooks', {}) if isinstance(persona_seed.get('runtime_hooks', {}), dict) else {}
    observations = seed.get('observations', {}) if isinstance(seed.get('observations', {}), dict) else {}
    lines = [
        f"seed_layer: {seed.get('seed_layer', 'scene')}",
        f"role_label: {identity.get('role_label', '待确认')}",
        f"faction: {identity.get('faction', '待确认')}",
        f"base_region: {identity.get('base_region', '待确认')}",
        f"archetype: {persona_seed.get('archetype', {}).get('value', '待确认') if isinstance(persona_seed.get('archetype', {}), dict) else persona_seed.get('archetype', '待确认')}",
    ]
    for key in ('decision_style', 'social_strategy', 'conflict_style', 'speech_rhythm', 'stress_response'):
        value = hooks.get(key, {}) if isinstance(hooks.get(key, {}), dict) else {}
        text = str(value.get('value', '') or '').strip()
        if text:
            lines.append(f"{key}: {text}")
    seen_observations = set()
    for key in ('recent_behavior', 'recent_detail', 'recent_relationship', 'appearance_note', 'voice_note', 'mannerism_note', 'personality_note'):
        value = str(observations.get(key, '') or '').strip()
        if value and value not in seen_observations:
            lines.append(f"{key}: {value}")
            seen_observations.add(value)
    snippets = observations.get('recent_story_snippets', []) if isinstance(observations.get('recent_story_snippets', []), list) else []
    seen_snippets = set()
    for snippet in snippets[:3]:
        text = str(snippet or '').strip()
        if text and text not in seen_snippets and text not in seen_observations:
            lines.append(f"- observed: {text}")
            seen_snippets.add(text)
    return '\n'.join(lines)


def load_npc_profiles(npc_dir: Path, names: list[str], limit: int = 4, session_id: str | None = None) -> list[dict]:
    """加载 NPC 档案内容（而不仅仅是路径）"""
    out = []
    requested = list(dict.fromkeys(str(name or '').strip() for name in (names or []) if str(name or '').strip()))
    if npc_dir.exists():
        for path in sorted(npc_dir.glob('*.md')):
            name = path.stem
            if requested and name not in requested:
                continue
            content = read_text(path)
            out.append({'name': name, 'content': content})
            if len(out) >= limit:
                return out[:limit]
    if requested and session_id and len(out) < limit:
        loaded_names = {item['name'] for item in out}
        persona_index = load_persona_index(session_id)
        for name in requested:
            if name in loaded_names:
                continue
            seed = persona_index.get(name)
            if not seed:
                continue
            out.append({'name': name, 'content': _format_persona_profile_content(seed), 'source': 'session_persona'})
            loaded_names.add(name)
            if len(out) >= limit:
                break
    return out[:limit]


def npc_profile_load_audit(npc_dir: Path, requested: list[str], loaded: list[dict]) -> dict:
    requested_names = [str(name or '').strip() for name in (requested or []) if str(name or '').strip()]
    loaded_names = [str(item.get('name', '') or '').strip() for item in (loaded or []) if isinstance(item, dict) and str(item.get('name', '') or '').strip()]
    available = []
    if npc_dir.exists():
        available = [path.stem for path in sorted(npc_dir.glob('*.md'))[:20]]
    missing = [name for name in requested_names if name not in loaded_names]
    return {
        'requested': requested_names,
        'loaded': loaded_names,
        'missing': missing,
        'profile_dir_exists': npc_dir.exists(),
        'profile_dir': str(npc_dir),
        'available_profile_names': available,
        'reason': 'loaded' if loaded_names else ('no_targets' if not requested_names else ('profile_dir_missing' if not npc_dir.exists() else 'target_profile_missing')),
    }


def select_recent_history_window(items: list[dict], limit_pairs: int) -> list[dict]:
    if limit_pairs <= 0:
        return []
    filtered = filter_committed_history_items(items)
    if not filtered:
        return []

    pair_count = 0
    start_index = len(filtered)
    pending_user = False
    for index in range(len(filtered) - 1, -1, -1):
        role = filtered[index].get('role')
        if role == 'assistant':
            pending_user = True
            start_index = index
        elif role == 'user' and pending_user:
            pair_count += 1
            pending_user = False
            start_index = index
            if pair_count >= limit_pairs:
                break
    if pair_count == 0:
        return filtered[-max(1, limit_pairs * 2):]
    return filtered[start_index:]


def count_complete_turn_pairs(items: list[dict]) -> int:
    pair_count = 0
    pending_user = False
    for item in items or []:
        role = item.get('role')
        if role == 'user':
            pending_user = True
        elif role == 'assistant' and pending_user and is_complete_assistant_item(item):
            pair_count += 1
            pending_user = False
    return pair_count


def _complete_history_pair_records(items: list[dict]) -> list[dict]:
    pairs: list[dict] = []
    current_user = None
    for item in filter_committed_history_items(items):
        if not isinstance(item, dict):
            continue
        role = item.get('role')
        if role == 'user':
            current_user = item
        elif role == 'assistant' and current_user is not None and is_complete_assistant_item(item):
            pairs.append({
                'turn_index': len(pairs) + 1,
                'user': current_user,
                'assistant': item,
            })
            current_user = None
    return pairs


def _source_turn_index_from_event(item: dict) -> int:
    for field in ('turn_id', 'event_id'):
        text = str(item.get(field, '') or '')
        match = re.search(r'(\d+)$', text)
        if match:
            try:
                return int(match.group(1))
            except Exception:
                return 0
    return 0


def _user_requests_prior_relation_evidence(user_text: str) -> bool:
    """Return true when the user is asking to relate/explain prior clues.

    These are discourse-level cues, not story-specific tokens. The intent is to
    hydrate source prose whenever the user is hypothesizing about old material,
    so summaries/indexes do not become the only grounding surface.
    """
    text = str(user_text or '').strip()
    if not text:
        return False
    relation_cues = (
        '是否', '是不是', '会不会', '有没有可能', '可能', '也许', '难道',
        '有关', '关系', '关联', '同源', '类似', '像是', '是不是同',
        '为什么', '原因', '来历', '背景', '过去', '以前', '怎么回事',
        '猜', '推测', '怀疑', '验证', '确认', '查清', '弄清', '解释',
    )
    if any(cue in text for cue in relation_cues):
        return True
    return '?' in text or '？' in text


def _clip_history_excerpt(text: str, *, max_chars: int = 520) -> str:
    value = _normalize_compact_text(text)
    if not value:
        return ''
    if len(value) <= max_chars:
        return value
    return value[: max(0, max_chars - 8)].rstrip() + '...[截断]'


def _event_requires_source_evidence(event: dict, user_text: str, hit: dict | None = None) -> bool:
    if _user_requests_prior_relation_evidence(user_text):
        return True
    if isinstance(hit, dict) and str(hit.get('reason', '') or '') == 'long_range_background':
        return True
    return False


def build_history_evidence_pack(*, history_items: list[dict] | None = None, selected_events: list[dict], event_hits: list[dict], user_text: str = '', session_id: str = '', max_items: int = 8, max_total_chars: int = 3600) -> dict:
    pairs = _complete_history_pair_records(history_items or [])
    if not pairs and not session_id:
        return {'items': [], 'total_chars': 0, 'dropped': 0}
    pairs_by_turn = {int(pair['turn_index']): pair for pair in pairs}
    hits_by_id = {
        str(hit.get('event_id', '') or '').strip(): hit
        for hit in (event_hits or [])
        if isinstance(hit, dict) and str(hit.get('event_id', '') or '').strip()
    }
    out: list[dict] = []
    total_chars = 0
    seen_turns: set[int] = set()
    for event in selected_events:
        if not isinstance(event, dict):
            continue
        event_id = str(event.get('event_id', '') or event.get('turn_id', '') or '').strip()
        hit = hits_by_id.get(event_id) or hits_by_id.get(str(event.get('turn_id', '') or '').strip())
        if not _event_requires_source_evidence(event, user_text, hit):
            continue
        turn_index = _source_turn_index_from_event(event)
        pair = load_history_turn_pair(session_id, turn_index) if session_id else pairs_by_turn.get(turn_index)
        if not pair:
            pair = pairs_by_turn.get(turn_index)
        if not pair or turn_index in seen_turns:
            continue
        user_excerpt = _clip_history_excerpt(str(pair['user'].get('content', '') or ''), max_chars=220)
        assistant_excerpt = _clip_history_excerpt(str(pair['assistant'].get('content', '') or ''), max_chars=620)
        if not assistant_excerpt:
            continue
        remaining = max_total_chars - total_chars
        if remaining <= 240:
            break
        if len(assistant_excerpt) > remaining:
            assistant_excerpt = _clip_history_excerpt(assistant_excerpt, max_chars=remaining)
        item = {
            'evidence_id': f'H{len(out) + 1}',
            'source': f'turn-{turn_index:04d}',
            'event_id': event_id,
            'reason': str(hit.get('reason', '') or 'selected_event') if isinstance(hit, dict) else 'selected_event',
            'summary': _clip_history_excerpt(str(event.get('summary', '') or ''), max_chars=180),
            'user_excerpt': user_excerpt,
            'assistant_excerpt': assistant_excerpt,
            'must_not_infer': [
                '不得把本证据与其他摘要碎片拼接成未在原文出现的旧行动链。',
                '不得新增谁曾到过某地、谁发现过某物、谁已经知情或已完成处理，除非摘录明示。',
                '若摘录只证明线索相似或来源待查，只能写成不确定/需要查证，不能写成既定历史。',
            ],
        }
        out.append(item)
        seen_turns.add(turn_index)
        total_chars += len(user_excerpt) + len(assistant_excerpt) + len(item['summary'])
        if len(out) >= max_items:
            break
    return {'items': out, 'total_chars': total_chars, 'dropped': max(0, len(selected_events) - len(out))}


def _summary_chunk_quarantine_reason(chunk: dict) -> str:
    text = json.dumps(chunk, ensure_ascii=False)
    for protagonist in protagonist_names():
        name = str(protagonist or '').strip()
        if len(name) < 2:
            continue
        for token in re.findall(r'[\u4e00-\u9fff]{2,8}', text):
            if token != name and name in token:
                start = token.find(name)
                compound = token[start:start + len(name) + 1]
                return f'protagonist_name_compound:{compound}'
    return ''


def filter_valid_summary_chunks(chunks: list[dict]) -> tuple[list[dict], list[dict]]:
    valid = []
    quarantined = []
    for chunk in chunks or []:
        if not isinstance(chunk, dict):
            quarantined.append({'chunk_id': '', 'reason': 'not_object'})
            continue
        reason = _summary_chunk_quarantine_reason(chunk)
        if reason:
            quarantined.append({'chunk_id': str(chunk.get('chunk_id', '') or ''), 'reason': reason})
            continue
        valid.append(chunk)
    return valid, quarantined


def _slim_character_core(data: dict) -> dict:
    if not isinstance(data, dict):
        return {}
    keep = {}
    top_level_keys = (
        'name',
        'role',
        'description',
        'personality',
        'scenario',
        'first_mes',
        'relationshipToUser',
        'goals',
        'mustRemember',
        'worldMechanics',
        'system_summary',
    )
    for key in top_level_keys:
        value = data.get(key)
        if value:
            keep[key] = value
    core = data.get('coreDescription') if isinstance(data.get('coreDescription'), dict) else {}
    if core:
        keep['coreDescription'] = {
            k: v
            for k, v in core.items()
            if k in {
                'title',
                'tagline',
                'summary',
                'protagonist',
                'setting',
                'genre',
                'era',
                'worldview',
                'worldRules',
                'constraints',
            }
            and v
        }
    hints = data.get('hints') if isinstance(data.get('hints'), dict) else {}
    if hints:
        keep['hints'] = {
            k: v
            for k, v in hints.items()
            if k in {
                'runtimeRules',
                'style',
                'protagonist',
                'setting',
                'genre',
                'era',
                'time_era_prefix',
                'worldRules',
                'worldMechanics',
                'forbiddenContradictions',
            }
            and v
        }
    speaking_style = data.get('speakingStyle') if isinstance(data.get('speakingStyle'), dict) else {}
    if speaking_style:
        keep['speakingStyle'] = {
            k: v
            for k, v in speaking_style.items()
            if k in {'tone', 'style', 'taboos', 'do', 'dont', 'constraints'} and v
        }
    return keep


def _get_narrator_model(cfg: dict) -> str:
    """Extract the narrator model name from config, lowercased."""
    return str((((cfg or {}).get('models', {}) or {}).get('narrator', {}) or {}).get('model', '') or '').lower()


def _runtime_rules_path_for_narrator(cfg: dict, default_path: str) -> str:
    """Model-specific narrators use positively-framed rules variants when available.
    Grok uses runtime-rules-grok.md, Claude uses runtime-rules-claude.md.
    If the variant is missing, fall back to the default."""
    try:
        model = _get_narrator_model(cfg)
        if default_path.endswith('runtime-rules.md'):
            # Check for model-specific variants in priority order
            if 'claude' in model:
                variant = default_path[:-len('runtime-rules.md')] + 'runtime-rules-claude.md'
                if resolve_source(variant).exists():
                    return variant
            elif 'grok' in model:
                variant = default_path[:-len('runtime-rules.md')] + 'runtime-rules-grok.md'
                if resolve_source(variant).exists():
                    return variant
    except Exception:
        pass
    return default_path


def _identity_reset_path_for_narrator(cfg: dict, default_path: str) -> str:
    """Model-specific narrators use tailored identity-reset prompts when available.
    Claude uses narrator-identity-reset-claude.md to avoid jailbreak-pattern language.
    If the variant is missing, fall back to the default."""
    try:
        model = _get_narrator_model(cfg)
        if default_path.endswith('narrator-identity-reset.md'):
            if 'claude' in model:
                variant = default_path[:-len('narrator-identity-reset.md')] + 'narrator-identity-reset-claude.md'
                if resolve_source(variant).exists():
                    return variant
    except Exception:
        pass
    return default_path


def build_runtime_context(session_id: str, user_text: str = '') -> dict:
    cfg = load_runtime_config()
    sources = cfg.get('sources', {})
    memory_cfg = cfg.get('memory', {}) if isinstance(cfg.get('memory', {}), dict) else {}
    refresh_policy = cfg.get('refresh_policy', {}) if isinstance(cfg.get('refresh_policy', {}), dict) else {}

    runtime_rules = read_text(resolve_source(_runtime_rules_path_for_narrator(cfg, sources['runtime_rules'])))
    narrator_identity_reset = read_text(resolve_source(_identity_reset_path_for_narrator(cfg, sources["narrator_identity_reset"]))) if sources.get("narrator_identity_reset") else ""
    state_json = load_state(session_id)
    canon_text = load_canon(session_id)
    summary_text = load_summary(session_id)
    event_summaries = load_event_summaries(session_id).get('items', [])
    raw_summary_chunks = load_summary_chunks(session_id).get('chunks', [])
    summary_chunks, quarantined_summary_chunks = filter_valid_summary_chunks(raw_summary_chunks if isinstance(raw_summary_chunks, list) else [])
    session_context = load_context(session_id)
    character_core = _slim_character_core(read_json(resolve_source(sources['character_core'])))
    player_profile_json = load_effective_player_profile()
    player_profile_md = render_runtime_player_profile_markdown(player_profile_json)
    player_profile_sections = build_player_profile_detail_sections(player_profile_json)

    preset_dir = resolve_source(sources['preset_dir'])
    active_preset_name = sources.get('active_preset', 'world-sim-balanced')
    preset = read_json(preset_dir / f'{active_preset_name}.json')

    onstage = state_json.get('onstage_npcs', [])
    relevant = state_json.get('relevant_npcs', [])

    unified_memory_transaction = bool(memory_cfg.get('unified_transaction_enabled', True))
    persona = select_persona_summaries_for_runtime(onstage + relevant, session_id=session_id, unified_memory_transaction=unified_memory_transaction)
    current_pair_count = load_history_pair_count(session_id)
    npc_registry = load_npc_registry(session_id)
    object_registry = load_object_registry(session_id)
    clue_registry = load_clue_registry(session_id)
    recent_history_pairs = int(
        memory_cfg.get(
            'recent_history_turns',
            refresh_policy.get('recent_history_turns', 12),
        ) or 12
    )
    recent_history_pairs = max(1, recent_history_pairs)
    recent_full_prose_turns = int(
        memory_cfg.get(
            'recent_full_prose_turns',
            refresh_policy.get('recent_full_prose_turns', min(6, recent_history_pairs)),
        ) or min(6, recent_history_pairs)
    )
    recent_full_prose_turns = max(1, min(recent_full_prose_turns, recent_history_pairs))
    recent_history = load_recent_history(session_id, recent_history_pairs)
    keeper_records = retrieve_keeper_records(
        session_id,
        state_json,
        recent_window_pairs=recent_history_pairs,
        current_pair_count=current_pair_count,
        limit=4,
    )
    arbiter_signals = state_json.get('arbiter_signals', {}) if isinstance(state_json.get('arbiter_signals', {}), dict) else {}
    active_threads = state_json.get('active_threads', []) if isinstance(state_json.get('active_threads', []), list) else []
    important_npcs = state_json.get('important_npcs', []) if isinstance(state_json.get('important_npcs', []), list) else []

    # --- 世界书加载：只作为 selector 候选池，不默认注入 ---
    lorebook_path = resolve_source(sources.get('lorebook', 'character/lorebook.json'))
    lorebook_foundation_path, lorebook_index_path = _distilled_lore_paths(lorebook_path)
    # Situational lore matching should stay close to the active scene, with only
    # a small recent-history tail to avoid stale opening-menu terms dominating.
    simple_state = load_simple_state(session_id)
    trigger_parts = []
    trigger_parts.append(user_text)
    if simple_state.get('goal'):
        trigger_parts.append(str(simple_state.get('goal') or ''))
    for r in simple_state.get('risks', []) or []:
        trigger_parts.append(str(r or ''))
    if simple_state.get('location'):
        trigger_parts.append(str(simple_state.get('location') or ''))
    for item in recent_history[-recent_full_prose_turns:]:
        trigger_parts.append(item.get('content', ''))
    trigger_text = '\n'.join(trigger_parts)

    lorebook_strategy = preset.get('lorebookStrategy', {})
    opening_lorebook_turn = current_pair_count == 0
    max_lore_entries = int(lorebook_strategy.get('maxEntries', 6) or 6)
    min_lore_entries = int(lorebook_strategy.get('minEntries', 2) or 2)
    include_always_on = bool(lorebook_strategy.get('includeAlwaysOn', True)) and opening_lorebook_turn
    if current_pair_count > 0:
        min_lore_entries = 0
    if opening_lorebook_turn:
        max_lore_entries = int(lorebook_strategy.get('openingMaxEntries', max(max_lore_entries, 12)) or max(max_lore_entries, 12))
        min_lore_entries = int(lorebook_strategy.get('openingMinEntries', max(min_lore_entries, 1)) or max(min_lore_entries, 1))
    always_on_limit = int(lorebook_strategy.get('alwaysOnMaxEntries', 3) or 3)
    matched_limit = int(lorebook_strategy.get('matchedMaxEntries', max(0, max_lore_entries - always_on_limit)) or max(0, max_lore_entries - always_on_limit))
    foundation_rule_limit = int(lorebook_strategy.get('foundationRuleMaxEntries', 1) or 1)
    foundation_world_limit = int(lorebook_strategy.get('foundationWorldMaxEntries', 1) or 1)
    foundation_faction_limit = int(lorebook_strategy.get('foundationFactionMaxEntries', 1) or 1)
    situational_faction_limit = int(lorebook_strategy.get('situationalFactionMaxEntries', 1) or 1)
    situational_history_limit = int(lorebook_strategy.get('situationalHistoryMaxEntries', 1) or 1)
    situational_entry_limit = int(lorebook_strategy.get('situationalEntryMaxEntries', 2) or 2)
    max_entry_chars = int(lorebook_strategy.get('maxEntryChars', 320) or 320)
    max_total_chars = int(lorebook_strategy.get('maxTotalChars', 2200) or 2200)
    if opening_lorebook_turn:
        max_entry_chars = int(lorebook_strategy.get('openingMaxEntryChars', max(max_entry_chars, 6000)) or max(max_entry_chars, 6000))
        max_total_chars = int(lorebook_strategy.get('openingMaxTotalChars', max(max_total_chars, 12000)) or max(max_total_chars, 12000))
    system_npc_limit = int(lorebook_strategy.get('systemNpcLimit', 3) or 3)
    lorebook_npc_limit = int(lorebook_strategy.get('lorebookNpcLimit', 4) or 4)
    featured_cast_limit = int(lorebook_strategy.get('featuredCastLimit', 3) or 3)

    lorebook_entries = load_lorebook(
        lorebook_path,
        trigger_text,
        max_entries=max_lore_entries,
        min_entries=min_lore_entries,
        include_always_on=include_always_on,
        always_on_limit=always_on_limit,
        matched_limit=matched_limit,
        foundation_rule_limit=foundation_rule_limit,
        foundation_world_limit=foundation_world_limit,
        foundation_faction_limit=foundation_faction_limit,
        situational_faction_limit=situational_faction_limit,
        situational_history_limit=situational_history_limit,
        situational_entry_limit=situational_entry_limit,
    )
    lorebook_summary = summarize_lorebook_entries(
        lorebook_entries,
        max_entry_chars=max_entry_chars,
        max_total_chars=max_total_chars,
    )
    lorebook_index_hits = load_lorebook_index_hits(
        lorebook_index_path,
        trigger_text,
        limit=int(lorebook_strategy.get('situationalIndexMaxItems', 2) or 2),
        max_item_chars=int(lorebook_strategy.get('situationalIndexMaxItemChars', 220) or 220),
        max_total_chars=int(lorebook_strategy.get('situationalIndexMaxTotalChars', 700) or 700),
    )
    lorebook_source_hits = load_lorebook_source_hits(
        lorebook_path,
        lorebook_index_hits,
        max_entry_chars=int(lorebook_strategy.get('situationalSourceMaxEntryChars', 900) or 900),
        max_total_chars=int(lorebook_strategy.get('situationalSourceMaxTotalChars', 1800) or 1800),
    )
    lorebook_foundation = format_lorebook_foundation(
        lorebook_foundation_path,
        max_rule_chars=int(lorebook_strategy.get('foundationMaxRuleChars', 180) or 180),
        max_total_chars=int(lorebook_strategy.get('foundationMaxTotalChars', 1600) or 1600),
    )
    lorebook_text = select_lorebook_text_for_turn(
        lorebook_summary,
        lorebook_index_hits,
        opening_lorebook_turn=opening_lorebook_turn,
        lorebook_source_hits=lorebook_source_hits,
    )
    system_npc_candidates = extract_system_npc_candidates(onstage, relevant, limit=system_npc_limit)
    lorebook_npc_candidates = extract_lorebook_npc_candidates(lorebook_entries, onstage, relevant, limit=lorebook_npc_limit)
    featured_cast = build_featured_cast(lorebook_path, trigger_text, onstage, relevant, limit=featured_cast_limit)
    merged_lorebook_candidates = list(lorebook_npc_candidates)
    seen_lorebook_candidate_names = {item['name'] for item in merged_lorebook_candidates}
    for item in featured_cast:
        if item['name'] in seen_lorebook_candidate_names:
            continue
        merged_lorebook_candidates.append(item)
        seen_lorebook_candidate_names.add(item['name'])

    continuity_candidates = list(system_npc_candidates)
    seen_candidate_names = {item['name'] for item in continuity_candidates}
    for item in merged_lorebook_candidates:
        if item['name'] in seen_candidate_names:
            continue
        continuity_candidates.append(item)
        seen_candidate_names.add(item['name'])

    selector_decision = build_selector_decision(
        state_json=state_json,
        recent_history=recent_history,
        onstage=onstage,
        relevant=relevant,
        lorebook_entries=lorebook_entries,
        system_npc_candidates=system_npc_candidates,
        lorebook_npc_candidates=merged_lorebook_candidates,
        player_profile_sections=player_profile_sections,
        user_text=user_text,
        recent_window_turns=recent_history_pairs,
    )
    player_profile_detail_ids = [str(hit.get('section_id', '') or '').strip() for hit in (selector_decision.get('player_profile_detail_hits', []) or []) if str(hit.get('section_id', '') or '').strip()]
    player_profile_detail_md = format_player_profile_detail_sections(player_profile_sections, player_profile_detail_ids)
    selected_event_ids = {
        str(hit.get('event_id', '') or '').strip()
        for hit in (selector_decision.get('event_hits', []) or [])
        if str(hit.get('event_id', '') or '').strip()
    }
    selected_event_summaries = [
        item for item in event_summaries
        if isinstance(item, dict) and (
            str(item.get('event_id', '') or '').strip() in selected_event_ids
            or str(item.get('turn_id', '') or '').strip() in selected_event_ids
        )
    ]
    history_evidence_pack = build_history_evidence_pack(
        history_items=None,
        selected_events=selected_event_summaries,
        event_hits=selector_decision.get('event_hits', []) if isinstance(selector_decision.get('event_hits', []), list) else [],
        user_text=user_text,
        session_id=session_id,
    )
    inject_lorebook_text = opening_lorebook_turn or bool(selector_decision.get('inject_lorebook_text')) or bool(lorebook_index_hits.get('items'))
    if inject_lorebook_text:
        selector_decision['inject_lorebook_text'] = True
    inject_npc_candidates = bool(selector_decision.get('inject_npc_candidates'))
    npc_profile_targets = selector_decision.get('npc_profile_targets', []) or []
    npc_profile_dir = resolve_source(sources['npc_profiles_dir'])
    npc_profiles = load_npc_profiles(npc_profile_dir, npc_profile_targets, session_id=session_id) if npc_profile_targets else []
    selector_decision['npc_profile_load'] = npc_profile_load_audit(npc_profile_dir, npc_profile_targets, npc_profiles)
    if not inject_npc_candidates:
        system_npc_candidates = []
        merged_lorebook_candidates = []
    if not inject_lorebook_text:
        lorebook_text = ''

    selected_summary_chars = int(lorebook_summary.get('total_chars', 0) or 0)
    source_hit_chars = int(lorebook_source_hits.get('total_chars', 0) or 0)
    index_hit_chars = len(str(lorebook_index_hits.get('text', '') or ''))
    foundation_chars = len(str(lorebook_foundation.get('text', '') or ''))
    effective_lorebook_chars = len(str(lorebook_text or '')) + foundation_chars

    # --- Preset 内容提取 ---
    preset_system_template = preset.get('systemTemplate', '')
    preset_reply_rules = preset.get('replyRules', [])

    # Memory V3 context
    memory_context = build_memory_context(
        session_id,
        max_memory_chars=int(memory_cfg.get('max_memory_chars', 40000) or 40000),
        current_turn=current_pair_count,
    )
    try:
        from memory_records import is_records_enabled, recall_memory_for_turn
    except ImportError:
        from .memory_records import is_records_enabled, recall_memory_for_turn

    total_prompt_chars = None
    recall_max_chars = int(memory_cfg.get('recall_max_chars', 4000) or 4000)
    if is_records_enabled():
        fixed_text = '\n'.join([
            str(lorebook_foundation.get('text', '') or ''),
            str(lorebook_text or ''),
            json.dumps(character_core, ensure_ascii=False),
        ])
        recall_res = recall_memory_for_turn(
            session_id,
            query=user_text,
            state=state_json,
            current_turn=current_pair_count + 1,
            max_chars=recall_max_chars,
            fixed_layer_text=fixed_text,
        )
        memory_context['recall_memory_block'] = recall_res.get('recall_block', '')
        memory_context['recall_header'] = recall_res.get('recall_header', '')
        memory_context['recall_entries'] = recall_res.get('recall_entries', [])
        memory_context['injection_trace'] = recall_res.get('injection_trace', [])
        memory_context['skipped_counts'] = recall_res.get('skipped_counts', {})
        total_prompt_chars = int(memory_cfg.get('total_prompt_chars', 32000) or 32000)

    return {
        'memory_context': memory_context,
        'total_prompt_chars': total_prompt_chars,
        'recall_max_chars': recall_max_chars,
        'simple_state': simple_state,
        'runtime_rules': runtime_rules,
        "narrator_identity_reset": narrator_identity_reset,
        'session_context': session_context,
        'character_core': character_core,
        'player_profile_md': player_profile_md,
        'player_profile_json': player_profile_json,
        'player_profile_detail_md': player_profile_detail_md,
        'canon': canon_text,
        'state_text': '',
        'active_preset': {
            'name': active_preset_name,
            'data': preset,
            'system_template': preset_system_template,
            'reply_rules': preset_reply_rules,
        },
        'lorebook_text': lorebook_text,
        'lorebook_entries': lorebook_entries,
        'lorebook_foundation_text': lorebook_foundation.get('text', ''),
        'lorebook_foundation': lorebook_foundation,
        'lorebook_index_hits': lorebook_index_hits,
        'lorebook_source_hits': lorebook_source_hits,
        'lorebook_injection': {
            **lorebook_summary,
            'foundation': lorebook_foundation,
            'index_hits': lorebook_index_hits,
            'source_hits': lorebook_source_hits,
            'selected_summary_chars': selected_summary_chars,
            'source_hit_chars': source_hit_chars,
            'index_hit_chars': index_hit_chars,
            'foundation_chars': foundation_chars,
            'effective_total_chars': effective_lorebook_chars,
            'mode': 'opening-source' if opening_lorebook_turn else ('source-hit' if lorebook_source_hits.get('items') else ('index-hit' if lorebook_index_hits.get('items') else 'selected-summary')),
        },
        'lorebook_npc_candidates': merged_lorebook_candidates,
        'system_npc_candidates': system_npc_candidates,
        'continuity_candidates': continuity_candidates,
        'context_audit': {
            **selector_decision,
            'quarantined_summary_chunks': quarantined_summary_chunks,
            'history_evidence_pack': {
                'items': len(history_evidence_pack.get('items', []) or []),
                'total_chars': history_evidence_pack.get('total_chars', 0),
                'dropped': history_evidence_pack.get('dropped', 0),
            },
        },
        'scene_facts': {
            'time': state_json.get('time', '待确认'),
            'location': state_json.get('location', '待确认'),
            'main_event': state_json.get('main_event', '待确认'),
            'scene_entities': state_json.get('scene_entities', []),
            'onstage_npcs': onstage,
            'relevant_npcs': relevant,
            'immediate_goal': [state_json.get('immediate_goal', '待确认')],
            'carryover_signals': state_json.get('carryover_signals', []),
            'immediate_risks': state_json.get('immediate_risks', []),
            'carryover_clues': state_json.get('carryover_clues', []),
            'tracked_objects': state_json.get('tracked_objects', []),
            'possession_state': state_json.get('possession_state', []),
            'object_visibility': state_json.get('object_visibility', []),
            'knowledge_scope': state_json.get('knowledge_scope', {}),
            'knowledge_records': state_json.get('knowledge_records', []),
            'scene_objective': state_json.get('scene_objective', {}),
            'actors': state_json.get('actors', {}),
            'actor_context_index': state_json.get('actor_context_index', {}),
            'actor_persona_hooks': state_json.get('actor_persona_hooks', {}),
            'resolved_events': state_json.get('resolved_events', []),
            'arbiter_signals': arbiter_signals,
            'active_threads': active_threads,
            'important_npcs': important_npcs,
        },
        'persona': persona,
        'npc_profiles': npc_profiles,
        'recent_history': recent_history,
        'recent_full_prose_turns': recent_full_prose_turns,
        'npc_registry': npc_registry,
        'keeper_records': keeper_records,
        'summary_text': '',
        'summary_chunks': summary_chunks,
        'selected_summary_chunks': [chunk for chunk in summary_chunks if str(chunk.get('chunk_id', '') or '') in {str(hit.get('chunk_id', '') or '') for hit in (selector_decision.get('summary_chunk_hits', []) or [])}] if bool(selector_decision.get('inject_summary')) else [],
        'event_summaries': event_summaries,
        'selected_event_summaries': selected_event_summaries,
        'history_evidence_pack': history_evidence_pack,
        'npc_roster': selector_decision.get('npc_roster', []),
    }
