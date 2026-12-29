#!/usr/bin/env python3
"""
Simple Memory (V3)
实现逐轮小结、大总结、超级总结及当前状态的存储、加载、上下文组装、模型生成及异步Worker调度。
"""
from __future__ import annotations

import concurrent.futures
import copy
import hashlib
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional
from urllib.error import HTTPError

try:
    from atomic_io import atomic_write_json, atomic_write_text
    from model_client import _request_timeout, call_model
    from model_config import resolve_provider_model
    from paths import (
        active_character_id,
        active_user_context,
        active_user_id,
        reset_active_character_override,
        resolve_session_dir,
        set_active_character_override,
    )
    from runtime_store import load_history_turn_pair
    from memory_records import (
        cleanup_records_from_turn,
        get_extract_limits,
        ingest_turn_extraction,
        is_records_enabled,
        migrate_secrets_if_needed,
        render_secrets_view,
        sync_state_secrets_to_records,
    )
except ImportError:
    from .atomic_io import atomic_write_json, atomic_write_text
    from .model_client import _request_timeout, call_model
    from .model_config import resolve_provider_model
    from .paths import (
        active_character_id,
        active_user_context,
        active_user_id,
        reset_active_character_override,
        resolve_session_dir,
        set_active_character_override,
    )
    from .runtime_store import load_history_turn_pair
    from .memory_records import (
        cleanup_records_from_turn,
        get_extract_limits,
        ingest_turn_extraction,
        is_records_enabled,
        migrate_secrets_if_needed,
        render_secrets_view,
        sync_state_secrets_to_records,
    )

# 模块级会话锁获取函数（避免在顶层直接 import server 导致循环依赖）
def session_lock(session_id: str) -> threading.Lock:
    try:
        from server import session_lock as _sl
        return _sl(session_id)
    except ImportError:
        from .server import session_lock as _sl
        return _sl(session_id)

logger = logging.getLogger(__name__)

# 全局读写锁，保证并发安全
_MEMORY_LOCK = threading.RLock()


def memory_dir_for_session(session_id: str) -> Path:
    session_dir = resolve_session_dir(session_id, create=True)
    mem_dir = session_dir / 'memory'
    mem_dir.mkdir(parents=True, exist_ok=True)
    return mem_dir


def turn_summaries_path(session_id: str) -> Path:
    return memory_dir_for_session(session_id) / 'turn_summaries.jsonl'


def big_summaries_path(session_id: str) -> Path:
    return memory_dir_for_session(session_id) / 'big_summaries.json'


def super_summaries_path(session_id: str) -> Path:
    return memory_dir_for_session(session_id) / 'super_summaries.json'


def state_path(session_id: str) -> Path:
    return memory_dir_for_session(session_id) / 'state.json'


# ---------------------------------------------------------------------------
# 存储接口 (Storage APIs)
# ---------------------------------------------------------------------------

def load_turn_summaries(session_id: str) -> list[dict]:
    """读取所有逐轮小结，按 turn 升序排列。"""
    path = turn_summaries_path(session_id)
    if not path.exists():
        return []
    summaries = []
    with _MEMORY_LOCK:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                        if isinstance(record, dict):
                            summaries.append(record)
                    except Exception:
                        logger.warning('Skipping malformed turn summary line in %s', path)
        except OSError:
            logger.exception('Failed to read turn summaries from %s', path)
            return []
    summaries.sort(key=lambda x: int(x.get('turn', 0) or 0))
    return summaries


def save_turn_summaries(session_id: str, items: list[dict]) -> None:
    """整写所有逐轮小结。"""
    path = turn_summaries_path(session_id)
    sorted_items = sorted(items, key=lambda x: int(x.get('turn', 0) or 0))
    lines = [json.dumps(item, ensure_ascii=False) for item in sorted_items]
    content = '\n'.join(lines) + ('\n' if lines else '')
    with _MEMORY_LOCK:
        atomic_write_text(path, content)


def upsert_turn_summary(session_id: str, record: dict) -> None:
    """添加或更新一条逐轮小结。"""
    turn = int(record.get('turn', 0) or 0)
    with _MEMORY_LOCK:
        items = load_turn_summaries(session_id)
        found = False
        new_items = []
        for it in items:
            if int(it.get('turn', 0) or 0) == turn:
                new_items.append(record)
                found = True
            else:
                new_items.append(it)
        if not found:
            new_items.append(record)
        save_turn_summaries(session_id, new_items)


def delete_turn_summaries_from(session_id: str, turn: int) -> None:
    """删除 turn >= 指定值的小结，并在启用主观记录时同步清理 source_refs。"""
    with _MEMORY_LOCK:
        items = load_turn_summaries(session_id)
        filtered = [it for it in items if int(it.get('turn', 0) or 0) < turn]
        save_turn_summaries(session_id, filtered)
    if is_records_enabled():
        try:
            cleanup_records_from_turn(session_id, turn)
        except Exception:
            logger.exception('Failed to cleanup records from turn %d', turn)


def load_big_summaries(session_id: str) -> list[dict]:
    """读取大总结列表。"""
    path = big_summaries_path(session_id)
    if not path.exists():
        return []
    with _MEMORY_LOCK:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, dict):
                    items = data.get('items', [])
                    if isinstance(items, list):
                        return items
        except Exception:
            logger.warning('Failed to load big summaries from %s', path)
    return []


def save_big_summaries(session_id: str, items: list[dict]) -> None:
    """保存大总结列表。"""
    path = big_summaries_path(session_id)
    payload = {'items': items}
    with _MEMORY_LOCK:
        atomic_write_json(path, payload)


def load_super_summaries(session_id: str) -> list[dict]:
    """读取超级总结列表。"""
    path = super_summaries_path(session_id)
    if not path.exists():
        return []
    with _MEMORY_LOCK:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, dict):
                    items = data.get('items', [])
                    if isinstance(items, list):
                        return items
        except Exception:
            logger.warning('Failed to load super summaries from %s', path)
    return []


def save_super_summaries(session_id: str, items: list[dict]) -> None:
    """保存超级总结列表。"""
    path = super_summaries_path(session_id)
    payload = {'items': items}
    with _MEMORY_LOCK:
        atomic_write_json(path, payload)


def load_simple_state(session_id: str) -> dict:
    """读取 V3 精简状态。"""
    path = state_path(session_id)
    if not path.exists():
        return {
            'session_id': session_id,
            'time': '待确认',
            'location': '待确认',
            'onstage': [],
            'goal': '待确认',
            'risks': [],
            'items': [],
            'secrets': [],
            'opening_mode': 'direct',
            'opening_resolved': True,
            'opening_started': False,
            'opening_choice': None,
        }
    with _MEMORY_LOCK:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            logger.warning('Failed to load state from %s', path)
    return {}


def save_simple_state(session_id: str, state_data: dict) -> None:
    """保存 V3 精简状态（state.json 的唯一写入口）。

    兼容旧字段名（onstage_npcs / immediate_goal / immediate_risks），方便开局、
    bootstrap、新游戏等仍按旧结构构造 state 的调用方直接切换过来。
    """
    path = state_path(session_id)
    onstage = state_data.get('onstage')
    if onstage is None:
        onstage = state_data.get('onstage_npcs', [])
    goal = state_data.get('goal')
    if not goal:
        goal = state_data.get('immediate_goal') or '待确认'
    risks = state_data.get('risks')
    if risks is None:
        risks = state_data.get('immediate_risks', [])
    # items 保护处理
    items_raw = state_data.get('items')
    if isinstance(items_raw, dict):
        items_raw = [items_raw]
    elif not isinstance(items_raw, list):
        items_raw = []

    # secrets 最多保留 8 条
    secrets_raw = state_data.get('secrets')
    if isinstance(secrets_raw, dict):
        secrets_raw = [secrets_raw]
    elif not isinstance(secrets_raw, list):
        secrets_raw = load_simple_state(session_id).get('secrets', []) if 'secrets' not in state_data else []

    cleaned_secrets = []
    for s in secrets_raw:
        if isinstance(s, dict) and s.get('content'):
            cleaned_secrets.append({
                'content': str(s.get('content', '') or '').strip(),
                'owner': str(s.get('owner', '') or '').strip(),
                'knowers': list(s.get('knowers', []) or []),
                'misbelief': dict(s.get('misbelief', {}) or {}) if isinstance(s.get('misbelief'), dict) else {},
                'suspects': dict(s.get('suspects', {}) or {}) if isinstance(s.get('suspects'), dict) else {},
            })
    # 保留最近的 8 条
    trimmed_secrets = cleaned_secrets[-8:]

    clean_state = {
        'session_id': session_id,
        'time': state_data.get('time', '待确认'),
        'location': state_data.get('location', '待确认'),
        'onstage': list(onstage or []),
        'goal': goal,
        'risks': list(risks or []),
        'items': items_raw,
        'secrets': trimmed_secrets,
        'opening_mode': state_data.get('opening_mode', 'direct'),
        'opening_resolved': bool(state_data.get('opening_resolved', True)),
        'opening_started': bool(state_data.get('opening_started', False)),
        'opening_choice': state_data.get('opening_choice'),
    }
    with _MEMORY_LOCK:
        atomic_write_json(path, clean_state)
        # 同步更新最新一条小结记录的 state_after，确保下一轮小结生成时基于手动修改后的最新状态
        turns = load_turn_summaries(session_id)
        if turns:
            latest = turns[-1]
            latest['state_after'] = copy.deepcopy(clean_state)
            save_turn_summaries(session_id, turns)


# ---------------------------------------------------------------------------
# 上下文组装 (Context Builder)
# ---------------------------------------------------------------------------

def render_state_markdown(state: dict) -> str:
    """渲染【当前状态】区块 Markdown。"""
    if not state:
        return '暂无状态'
    lines = []
    lines.append(f"- 时间：{state.get('time', '待确认')}")
    lines.append(f"- 地点：{state.get('location', '待确认')}")
    onstage = state.get('onstage', [])
    onstage_str = '、'.join(str(p) for p in onstage) if onstage else '无其他在场人物'
    lines.append(f"- 在场人物：{onstage_str}")
    lines.append(f"- 当前目标：{state.get('goal', '待确认')}")
    risks = state.get('risks', [])
    if risks:
        lines.append("- 当前风险：" + "；".join(str(r) for r in risks))
    else:
        lines.append("- 当前风险：暂无明确风险")
    items = state.get('items', [])
    if items:
        item_parts = []
        for it in items:
            if isinstance(it, dict):
                name = it.get('name', '未命名物品')
                holder = it.get('holder', '未知')
                note = it.get('note', '')
                detail = f"{name}（持有：{holder}" + (f"，{note}" if note else "") + "）"
                item_parts.append(detail)
            else:
                item_parts.append(str(it))
        lines.append("- 重要物品：" + "；".join(item_parts))
    else:
        lines.append("- 重要物品：暂无")
    secrets = state.get('secrets', [])
    if secrets:
        secret_lines = []
        for s in secrets:
            if not isinstance(s, dict):
                continue
            content = s.get('content', '')
            if not content:
                continue
            parts = [content]
            knowers = s.get('knowers', [])
            if knowers:
                parts.append("知情：" + "、".join(str(k) for k in knowers))
            misbelief = s.get('misbelief', {})
            if isinstance(misbelief, dict) and misbelief:
                mis_str = "、".join(f"{k}（{v}）" for k, v in misbelief.items())
                parts.append(f"误以为：{mis_str}")
            suspects = s.get('suspects', {})
            if isinstance(suspects, dict) and suspects:
                susp_str = "、".join(f"{k}（{v}）" for k, v in suspects.items())
                parts.append(f"有所察觉：{susp_str}")
            secret_lines.append(" —— ".join(parts))
        if secret_lines:
            lines.append("- 秘密与知情：\n  * " + "\n  * ".join(secret_lines))
    return '\n'.join(lines)


def _truncate_big_summary_plot(content: str, target_reduction: int) -> tuple[str, int]:
    """裁剪大总结中的“## 剧情”栏，人物档案/未解线索/设定原样保留。"""
    sections = re.split(r'(?m)^(?=##\s+)', content)
    new_sections = []
    reduced = 0
    for sec in sections:
        if sec.startswith('## 剧情') and target_reduction > reduced:
            header, _, body = sec.partition('\n')
            needed = target_reduction - reduced
            if len(body) <= needed:
                replacement = "（较早剧情已精简归入长期记忆）\n"
                cut_chars = len(body) - len(replacement)
                reduced += max(0, cut_chars)
                new_sections.append(f"{header}\n{replacement}")
            else:
                cut_body = body[needed:].split('\n', 1)[-1]
                reduced += (len(body) - len(cut_body))
                new_sections.append(f"{header}\n{cut_body}")
        else:
            new_sections.append(sec)
    return ''.join(new_sections), reduced


def build_memory_context(session_id: str, *, max_memory_chars: int = 40000, current_turn: int = 0) -> dict:
    """
    组装分层记忆上下文：
    1. 【长期记忆·超级总结】所有 super_summaries (status=ok)
    2. 【阶段记忆·大总结】最后一份超级总结之后的 big_summaries (status=ok)
    3. 【近期逐轮小结】最后一份总结 covered_end-9 之后的所有小结
    4. 【当前状态】state.json 渲染
    """
    # 总结读取：包含 status=ok 以及处于 regenerating=True 重生成过程中的旧内容（失败保留旧内容）
    supers = [s for s in load_super_summaries(session_id) if (s.get('status') == 'ok' or s.get('content')) and s.get('content')]
    bigs = [b for b in load_big_summaries(session_id) if (b.get('status') == 'ok' or b.get('content')) and b.get('content')]
    turn_summaries = load_turn_summaries(session_id)
    state = load_simple_state(session_id)

    # 1. 超级总结
    super_texts = []
    last_super_turn_end = 0
    super_summary_items = []
    for s in sorted(supers, key=lambda x: int(x.get('index', 0) or 0)):
        content = s.get('content', '').strip()
        if content:
            super_texts.append(content)
            last_super_turn_end = max(last_super_turn_end, int(s.get('turn_end', 0) or 0))
            super_summary_items.append({
                'index': s.get('index', len(super_summary_items) + 1),
                'turn_start': s.get('turn_start', 1),
                'turn_end': s.get('turn_end', 0),
                'text': content,
            })
    super_block = '\n\n---\n\n'.join(super_texts)

    # 2. 大总结：最后一份超级总结之后的 big_summaries
    active_bigs = [b for b in bigs if int(b.get('turn_start', 0) or 0) > last_super_turn_end] if last_super_turn_end > 0 else bigs
    if last_super_turn_end > 0 and not active_bigs:
        # 超级总结交界：补进被最新超级总结覆盖的最后一份大总结，避免交界处阶段记忆断层
        covered_bigs = [b for b in bigs if int(b.get('turn_end', 0) or 0) == last_super_turn_end]
        if covered_bigs:
            active_bigs = [max(covered_bigs, key=lambda b: int(b.get('index', 0) or 0))]
    active_big_items = []
    last_big_turn_end = 0
    for b in active_bigs:
        content = b.get('content', '').strip()
        if content:
            idx = b.get('index', 1)
            t_start = b.get('turn_start', 1)
            t_end = b.get('turn_end', 100)
            active_big_items.append({
                'header': f"### 大总结 B{idx} (第{t_start}-{t_end}轮)",
                'content': content,
                'index': idx,
                'turn_start': t_start,
                'turn_end': t_end,
            })
            last_big_turn_end = max(last_big_turn_end, int(t_end or 0))

    # 3. 近期逐轮小结：最后一份总结 covered_end-9 之后的小结
    covered_end = max(last_super_turn_end, last_big_turn_end)
    start_turn = max(1, covered_end - 9) if covered_end > 0 else 1
    recent_turns = [t for t in turn_summaries if int(t.get('turn', 0) or 0) >= start_turn]

    # 4. 当前状态
    state_block = render_state_markdown(state)

    def _format_big_block(items: list[dict]) -> str:
        return '\n\n---\n\n'.join(f"{it['header']}\n{it['content']}" for it in items)

    big_block = _format_big_block(active_big_items)

    turn_entries = []
    for t in recent_turns:
        t_num = int(t.get('turn', 0) or 0)
        summary = str(t.get('summary', '') or '').strip()
        if summary:
            turn_entries.append({'turn': t_num, 'text': f"第{t_num}轮：{summary}"})

    turns_block = '\n'.join(entry['text'] for entry in turn_entries)

    # 裁剪
    total_chars = len(super_block) + len(big_block) + len(turns_block) + len(state_block)
    if total_chars > max_memory_chars:
        excess = total_chars - max_memory_chars
        max_turn = current_turn if current_turn > 0 else (max([e['turn'] for e in turn_entries], default=0))
        overlap_threshold = max(1, max_turn - 7)

        non_overlap_entries = [e for e in turn_entries if e['turn'] < overlap_threshold]
        overlap_entries = [e for e in turn_entries if e['turn'] >= overlap_threshold]

        if overlap_entries:
            trimmed_overlap = []
            overlap_cut_chars = 0
            for e in overlap_entries:
                if overlap_cut_chars < excess:
                    overlap_cut_chars += len(e['text']) + 1
                else:
                    trimmed_overlap.append(e)
            turn_entries = non_overlap_entries + trimmed_overlap
            turns_block = '\n'.join(entry['text'] for entry in turn_entries)
            total_chars = len(super_block) + len(big_block) + len(turns_block) + len(state_block)

        if total_chars > max_memory_chars and active_big_items:
            excess = total_chars - max_memory_chars
            earliest_big = active_big_items[0]
            new_content, reduced = _truncate_big_summary_plot(earliest_big['content'], excess)
            earliest_big['content'] = new_content
            big_block = _format_big_block(active_big_items)

    # 裁剪之后生成：保证与返回的 big_summary_block 内容一致
    super_summary_items_sorted = sorted(super_summary_items, key=lambda x: int(x['index'] or 0))
    big_summary_items_sorted = [
        {
            'index': it['index'],
            'turn_start': it['turn_start'],
            'turn_end': it['turn_end'],
            'text': f"{it['header']}\n{it['content']}",
        }
        for it in sorted(active_big_items, key=lambda x: int(x['index'] or 0))
    ]

    return {
        'super_summary_block': super_block,
        'big_summary_block': big_block,
        'super_summary_items': super_summary_items_sorted,
        'big_summary_items': big_summary_items_sorted,
        'turn_summary_block': turns_block,
        'state_block': state_block,
        'state_json': state,
        'last_big_turn_end': last_big_turn_end,
        'last_super_turn_end': last_super_turn_end,
    }


# ---------------------------------------------------------------------------
# Prompt 加载与辅助
# ---------------------------------------------------------------------------

def _load_prompt_template(filename: str) -> str:
    path = Path(__file__).resolve().parent.parent / 'prompts' / 'memory' / filename
    if path.exists():
        return path.read_text(encoding='utf-8')
    return ''


_PLACEHOLDER_RE = re.compile(r'\{([a-z_]+)\}')


def fill_prompt_template(template: str, **values: str) -> str:
    """单遍替换 {name} 占位符。

    不使用 str.format：模板里的 JSON 示例、以及填入的用户/模型文本都可能含有花括号。
    单遍 re.sub 只替换已知键，未知的 {xxx}（如 JSON 示例）原样保留，
    且替换进来的值不会被二次解析。
    """
    def _sub(match: re.Match) -> str:
        key = match.group(1)
        if key in values:
            return str(values[key])
        return match.group(0)
    return _PLACEHOLDER_RE.sub(_sub, template)


def extract_starred_names(markdown_text: str) -> list[str]:
    """从人物档案栏提取所有带 ★ 的角色名。"""
    names = []
    for line in markdown_text.splitlines():
        match = re.search(r'^\s*[-*]?\s*★\s*([^\s：:（(]+)', line)
        if match:
            names.append(match.group(1).strip())
    return names


def verify_and_restore_stars(new_content: str, prev_content: str) -> tuple[str, list[str]]:
    """校验带 ★ 人物，如果新内容遗漏则从上一版的人物档案原样补回。"""
    if not prev_content:
        return new_content, []
    prev_stars = extract_starred_names(prev_content)
    if not prev_stars:
        return new_content, []

    missing = [name for name in prev_stars if f"★{name}" not in new_content and f"★ {name}" not in new_content]
    if not missing:
        return new_content, []

    # 提取上一版人物档案中丢失人物的段落
    prev_sections = re.split(r'(?m)^(?=##\s+)', prev_content)
    prev_profiles_text = ''
    prev_secrets_text = ''
    for sec in prev_sections:
        if sec.startswith('## 人物档案'):
            prev_profiles_text = sec
        elif sec.startswith('## 秘密与知情'):
            prev_secrets_text = sec

    restored_paragraphs = []
    restored_names = []
    restored_secrets = []
    for name in missing:
        pattern = rf'(?m)^[^\n]*★\s*{re.escape(name)}.*?(?=(?:^[^\n]*★)|(?:\n\n)|(?:\Z))'
        found = re.search(pattern, prev_profiles_text, re.DOTALL)
        if found:
            restored_paragraphs.append(found.group(0).strip())
            restored_names.append(name)
        # 保护与 ★ 角色相关的秘密不被删除
        if prev_secrets_text and name in prev_secrets_text:
            for s_line in prev_secrets_text.splitlines():
                if name in s_line and s_line.strip() and s_line not in new_content:
                    restored_secrets.append(s_line.strip())

    if not restored_paragraphs and not restored_secrets:
        return new_content, []

    # 将段落补回新版“## 人物档案”与“## 秘密与知情”的末尾
    new_sections = re.split(r'(?m)^(?=##\s+)', new_content)
    final_sections = []
    appended_profile = False
    appended_secrets = False
    for sec in new_sections:
        if sec.startswith('## 人物档案'):
            if restored_paragraphs:
                sec_trimmed = sec.rstrip()
                sec = sec_trimmed + '\n' + '\n'.join(restored_paragraphs) + '\n\n'
                appended_profile = True
            final_sections.append(sec)
        elif sec.startswith('## 秘密与知情'):
            if restored_secrets:
                sec_trimmed = sec.rstrip()
                sec = sec_trimmed + '\n' + '\n'.join(restored_secrets) + '\n\n'
                appended_secrets = True
            final_sections.append(sec)
        else:
            final_sections.append(sec)

    if not appended_profile and restored_paragraphs:
        final_sections.append('## 人物档案\n' + '\n'.join(restored_paragraphs) + '\n\n')
    if not appended_secrets and restored_secrets:
        final_sections.append('## 秘密与知情\n' + '\n'.join(restored_secrets) + '\n\n')

    return ''.join(final_sections), restored_names


def _build_character_core_brief(session_id: str) -> str:
    """生成包含角色设定、玩家档案与防脑补规则的概要提示。（port from prod 537c8f7）"""
    try:
        try:
            from player_profile import load_effective_player_profile
            from paths import resolve_layered_source, read_json_file
        except ImportError:
            from .player_profile import load_effective_player_profile
            from .paths import resolve_layered_source, read_json_file
        p = load_effective_player_profile()
        p_name = p.get('name') or '主角'
        p_gender = p.get('gender') or ''
        p_status = p.get('status') or ''
        p_origin = p.get('origin') or ''

        c_path = resolve_layered_source('character/character-data.json')
        c = read_json_file(c_path)
        c_name = c.get('name') or ''
        core_desc = c.get('coreDescription') or c.get('description') or ''
        if isinstance(core_desc, dict):
            c_desc = str(core_desc.get('summary') or core_desc.get('title') or '')
        else:
            c_desc = str(core_desc or '')
        c_desc = c_desc.strip().replace('\r', ' ')[:140]

        lines = []
        if c_name:
            lines.append(f"- 设定世界：{c_name}" + (f"（{c_desc}）" if c_desc else ""))
        p_str = f"姓名【{p_name}】"
        if p_gender: p_str += f"，性别【{p_gender}】"
        if p_status: p_str += f"，身份【{p_status}】"
        if p_origin: p_str += f"，出身【{p_origin}】"
        lines.append(f"- 主角基准档案：{p_str}。")
        lines.append("- 【极其重要】严禁脱离原文凭空捏造未在原文或主角档案中出现的新组织、新阵营或虚假杀手/刺客身份！")
        return '\n'.join(lines)
    except Exception as err:
        return f"请维持主角身份与世界观设定一致（{err}）"


def _verify_evidence_in_text(evidence: str, user_text: str, reply_text: str) -> bool:
    """校验 evidence 是否真实出自本轮用户输入或叙述正文。（port from prod 537c8f7）"""
    if not evidence or not isinstance(evidence, str):
        return False
    clean_ev = re.sub(r'[\s，。！？、“”"\':：；;—\-·\(\)（）]+', '', evidence.strip())
    if len(clean_ev) < 2:
        return False
    combined = (user_text or '') + '\n' + (reply_text or '')
    clean_combined = re.sub(r'[\s，。！？、“”"\':：；;—\-·\(\)（）]+', '', combined)
    return clean_ev in clean_combined


def strip_unauthorized_stars(new_content: str, prev_content: str) -> str:
    """若上一版总结中本来没有某人物的 ★，但在新总结中出现了，剥离未授权的 ★。

    方案定案规则：★ 仅由用户在面板手动添加，模型不得擅自给新人物打 ★。
    （port from prod 537c8f7）
    """
    authorized_stars = set()
    if prev_content and prev_content != "暂无上一份大总结" and prev_content != "暂无上一份超级总结":
        authorized_stars = set(extract_starred_names(prev_content))

    new_lines = []
    for line in new_content.splitlines():
        m = re.search(r'^(\s*[-*]?\s*)★\s*([^\s：:（(]+)(.*)$', line)
        if m:
            prefix, name, suffix = m.group(1), m.group(2).strip(), m.group(3)
            if name not in authorized_stars:
                # 剥离未授权的 ★
                new_lines.append(f"{prefix}{name}{suffix}")
                continue
        new_lines.append(line)
    return '\n'.join(new_lines)


def _extract_model_name(model_obj: Any) -> str:
    """从模型配置中提取干净的模型名称字符串（port from prod 537c8f7）。"""
    if isinstance(model_obj, dict):
        return str(model_obj.get('id') or model_obj.get('name') or model_obj.get('model') or '')
    return str(model_obj or '')


# ---------------------------------------------------------------------------
# 同步生成函数 (Generation Functions)
# ---------------------------------------------------------------------------

def _log_summary_parse_failure(turn: int, usage: dict | None, reply: str) -> None:
    """H4-2：小结 JSON 不可解析时先落一行 WARNING（在 _process_turn_summary 的 ERROR 之前）。"""
    u = usage if isinstance(usage, dict) else {}
    logger.warning(
        'Turn %d summary JSON unparsable: finish_reason=%s output_tokens=%d output_chars=%d',
        int(turn),
        u.get('finish_reason'),
        int(u.get('output_tokens', 0) or 0),
        len(str(reply or '')),
    )


def _parse_json_from_reply(text: str) -> dict:
    s = str(text or '').strip()
    if s.startswith('```'):
        s = re.sub(r'^```(?:json)?\s*', '', s)
        s = re.sub(r'\s*```$', '', s).strip()
    try:
        data = json.loads(s)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    first = s.find('{')
    last = s.rfind('}')
    if first != -1 and last != -1 and last > first:
        try:
            data = json.loads(s[first:last + 1])
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    raise ValueError(f"Could not extract valid JSON object from model reply: {text[:200]}")


def _recover_base_summary_from_truncated_json(text: str) -> tuple[Optional[dict], str]:
    """当输出在 records 扩展字段（facts/told/corrections）处截断时，尝试抢救基础 summary/state。"""
    s = str(text or '').strip()
    if s.startswith('```'):
        s = re.sub(r'^```(?:json)?\s*', '', s)
        s = re.sub(r'\s*```$', '', s).strip()
    first = s.find('{')
    if first == -1:
        return None, 'no opening brace'

    n = len(s)
    i = first
    depth = 0
    in_str = False
    escape = False
    last_top_comma = -1
    cut_idx = -1
    cut_key = ''

    while i < n:
        ch = s[i]
        if in_str:
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == '"':
                in_str = False
            i += 1
            continue

        if ch == '"':
            # 检查是否处于顶层对象 (depth == 1) 的键名位置
            if depth == 1:
                j = i + 1
                esc = False
                while j < n:
                    cj = s[j]
                    if esc:
                        esc = False
                    elif cj == '\\':
                        esc = True
                    elif cj == '"':
                        break
                    j += 1
                if j < n and s[j] == '"':
                    key_raw = s[i:j + 1]
                    k = j + 1
                    while k < n and s[k] in ' \t\r\n':
                        k += 1
                    if k < n and s[k] == ':':
                        try:
                            key_name = json.loads(key_raw)
                        except Exception:
                            key_name = ''
                        if key_name in {'facts', 'told', 'corrections', 'retracted'}:
                            cut_idx = last_top_comma if last_top_comma != -1 else i
                            cut_key = key_name
                            break
                    i = j + 1
                    continue
            in_str = True
            i += 1
            continue

        if ch in '{[':
            depth += 1
        elif ch in '}]':
            depth = max(0, depth - 1)
        elif ch == ',' and depth == 1:
            last_top_comma = i
        i += 1

    if cut_idx == -1:
        return None, 'truncated before records fields'

    prefix = s[first:cut_idx].rstrip()
    if prefix.endswith(','):
        prefix = prefix[:-1].rstrip()
    candidate = prefix + '\n}'
    try:
        data = json.loads(candidate)
    except Exception as exc:
        return None, f'prefix recovery failed near {cut_key}: {exc}'
    if isinstance(data, dict) and ('summary' in data or 'state' in data):
        return data, f'truncated in/after {cut_key}'
    return None, f'recovered JSON missing summary/state near {cut_key}'


def generate_turn_summary(session_id: str, turn: int, *, arbiter_result: Optional[dict] = None) -> dict:
    """一次模型调用，同时产出 summary 和 state。"""
    pair = load_history_turn_pair(session_id, turn)
    user_input = pair.get('user', {}).get('content', '') if pair else ''
    narrator_reply = pair.get('assistant', {}).get('content', '') if pair else ''
    if not user_input and not narrator_reply:
        raise ValueError(f"Turn {turn} history pair not found in session {session_id}")

    # 读取上一轮的 state
    all_turns = load_turn_summaries(session_id)
    prev_state = {}
    for t in reversed(all_turns):
        if int(t.get('turn', 0) or 0) < turn and t.get('state_after'):
            prev_state = t.get('state_after')
            break
    if not prev_state:
        prev_state = load_simple_state(session_id)

    # 最近 3 条小结
    recent_3 = [t for t in all_turns if int(t.get('turn', 0) or 0) < turn][-3:]
    recent_turn_summaries = '\n'.join(f"第{t.get('turn')}轮：{t.get('summary', '')}" for t in recent_3) or "暂无前序小结"

    # 当前大总结里的人物档案
    bigs = load_big_summaries(session_id)
    latest_big = bigs[-1].get('content', '') if bigs else ''
    big_summary_profiles = "暂无大总结档案"
    if latest_big:
        for sec in re.split(r'(?m)^(?=##\s+)', latest_big):
            if sec.startswith('## 人物档案'):
                big_summary_profiles = sec.strip()
                break

    template = _load_prompt_template('turn-summary.md')
    user_prompt = fill_prompt_template(template, 
        character_core_brief=_build_character_core_brief(session_id),
        recent_turn_summaries=recent_turn_summaries,
        big_summary_profiles=big_summary_profiles,
        previous_state=json.dumps(prev_state, ensure_ascii=False, indent=2),
        user_input=user_input,
        narrator_reply=narrator_reply,
    )
    if is_records_enabled():
        max_facts, max_told = get_extract_limits()
        user_prompt += (
            "\n\n7. 结构化记忆抽取（供代码校验落盘）：\n"
            f"   - facts：仅记录本轮在场所有人都能亲眼看到或亲耳听到的公开客观事实，只记对后续剧情发展、人物关系或线索推进有用的关键事实（最多 {max_facts} 条），每项 {{\"content\": \"事实描述\", \"about\": [\"涉及人/物/地点\"], \"said_by\": \"可选说话者\"}}；若这条其实是某人说出的话（告知、称、自称、自述、否认、叮嘱、透露、表示、坦言等），content 只写所说内容、said_by 填该说话者姓名；客观发生的事件不要填 said_by；只有部分人知道或未公开的事不要写进 facts，应写进 told 或 secrets；无则 []。\n"
            f"   - told：本轮对话中明确发生的信息告知，只记对后续剧情有用的重要告知（最多 {max_told} 条），每项 {{\"speaker\": \"说话者\", \"listener\": \"听者\", \"content\": \"告知内容\", \"speaker_believes\": true/false/\"unknown\"}}；若说话者在撒谎或明知为假则 speaker_believes 填 false；无则 []。\n"
            "   - corrections：玩家本轮明确纠正的设定（如“【设定】玩家纠正：...”），每项 {\"content\": \"纠正内容\", \"about\": [\"涉及实体\"]}；无则 []。\n"
            "   - retracted：本轮剧情明确证伪的旧说法（最多 2 条），每项 {\"owner\": \"原先相信该说法的人\", \"content\": \"被证伪的旧说法\", \"about\": [\"涉及实体\"], \"evidence\": \"本轮证据，一句话\"}；只有当本轮叙述明确推翻了某人此前相信或听来的说法时才填（例如他亲眼看到与传言相反的事实），只是出现另一种说法不算；无则 []。\n"
            "请在输出 JSON 时务必先完整输出原有的 \"summary\" 和 \"state\" 字段，再在顶层最后依次输出 \"facts\"、\"told\"、\"corrections\"、\"retracted\" 四个数组字段。"
        )
    if arbiter_result:
        user_prompt += f"\n\n- 【参考输入】本轮裁定结果：\n{json.dumps(arbiter_result, ensure_ascii=False, indent=2)}"

    system_prompt = "你是严谨的故事记忆提炼助手。你必须直接输出合法的 JSON 对象，不输出任何解释或 Markdown 格式包裹。"
    model_cfg = resolve_provider_model('summarizer')
    model_cfg['max_output_tokens'] = max(int(model_cfg.get('max_output_tokens', 4000) or 4000), 4000)
    model_cfg['stream'] = False
    model_cfg['response_format'] = {'type': 'json_object'}
    # P-6：读超时只抬不降（角色已配更大值则保持原值）
    model_cfg['timeout_seconds'] = max(
        _request_timeout(model_cfg.get('timeout_seconds')),
        TURN_SUMMARY_MIN_TIMEOUT_SECONDS,
    )

    reply, usage = call_model(model_cfg, system_prompt, user_prompt)
    records_dropped = False
    try:
        parsed = _parse_json_from_reply(reply)
    except ValueError:
        if not is_records_enabled():
            _log_summary_parse_failure(turn, usage, reply)
            raise
        recovered, reason = _recover_base_summary_from_truncated_json(reply)
        if recovered is None:
            _log_summary_parse_failure(turn, usage, reply)
            raise
        logger.warning(
            'Turn %d summary JSON truncated in records fields (%s); keeping base summary/state and dropping records extraction',
            turn, reason,
        )
        parsed = recovered
        records_dropped = True
    summary_text = str(parsed.get('summary', '') or '').strip()
    raw_state = parsed.get('state', {}) if isinstance(parsed.get('state'), dict) else {}

    # 提取并清理 secrets，做最多 8 条限制，被挤出的条目写进小结【知情】行
    secrets_in = raw_state.get('secrets')
    if secrets_in is None:
        secrets_in = prev_state.get('secrets', [])
    valid_secrets = []
    # P-4（port from prod 537c8f7）：新产生的秘密必须有原文依据，否则丢弃
    prev_secret_contents = [str(ps.get('content', '') or '').strip() for ps in (prev_state.get('secrets') or []) if isinstance(ps, dict)]
    for s in (secrets_in or []):
        if isinstance(s, dict) and s.get('content'):
            content_str = str(s.get('content', '') or '').strip()
            if content_str not in prev_secret_contents:
                ev = str(s.get('evidence', '') or '').strip()
                has_grounding = False
                if ev and _verify_evidence_in_text(ev, user_input, narrator_reply):
                    has_grounding = True
                elif not ev:
                    # 容错：未提供 evidence 字段时，用 4 字连续片段做宽松接地校验
                    clean_content = re.sub(r'[\s，。！？、“”"\':：；;—\-·\(\)（）]+', '', content_str)
                    clean_combined = re.sub(r'[\s，。！？、“”"\':：；;—\-·\(\)（）]+', '', (user_input or '') + '\n' + (narrator_reply or ''))
                    if len(clean_content) >= 4:
                        has_grounding = any(clean_content[i:i + 4] in clean_combined for i in range(len(clean_content) - 3))
                    elif clean_content:
                        has_grounding = clean_content in clean_combined
                if not has_grounding:
                    logger.warning("Discarded ungrounded secret '%s' (evidence: %r)", content_str, ev)
                    continue
            valid_secrets.append({
                'content': content_str,
                'owner': str(s.get('owner', '') or '').strip(),
                'knowers': list(s.get('knowers', []) or []),
                'misbelief': dict(s.get('misbelief', {}) or {}) if isinstance(s.get('misbelief'), dict) else {},
                'suspects': dict(s.get('suspects', {}) or {}) if isinstance(s.get('suspects'), dict) else {},
            })

    overflow_secrets = []
    if len(valid_secrets) > 8:
        overflow_secrets = valid_secrets[:-8]
        valid_secrets = valid_secrets[-8:]

    # 被挤出的条目追加进当轮小结的【知情】行
    if overflow_secrets:
        overflow_lines = []
        for os_sec in overflow_secrets:
            knowers_str = "、".join(os_sec['knowers']) if os_sec['knowers'] else "未知"
            overflow_lines.append(f"【知情】（归档）{os_sec['content']}（知情者：{knowers_str}）")
        summary_text = summary_text.rstrip() + "\n" + "\n".join(overflow_lines)

    # 保留开局等基础字段
    merged_state = {
        'session_id': session_id,
        'time': raw_state.get('time') or prev_state.get('time', '待确认'),
        'location': raw_state.get('location') or prev_state.get('location', '待确认'),
        'onstage': list(raw_state.get('onstage', []) or prev_state.get('onstage', []) or []),
        'goal': raw_state.get('goal') or prev_state.get('goal', '待确认'),
        'risks': list(raw_state.get('risks', []) or prev_state.get('risks', []) or []),
        'items': list(raw_state.get('items', []) or prev_state.get('items', []) or []),
        'secrets': valid_secrets,
        'opening_mode': prev_state.get('opening_mode', 'direct'),
        'opening_resolved': bool(prev_state.get('opening_resolved', True)),
        'opening_started': bool(prev_state.get('opening_started', False)),
        'opening_choice': prev_state.get('opening_choice'),
    }

    reply_hash = hashlib.sha1(narrator_reply.encode('utf-8')).hexdigest()
    # O1：model 配置为 dict 时存其 id 字符串，与旧记录保持一致
    model_label = model_cfg.get('model', '')
    if isinstance(model_label, dict):
        model_label = str(model_label.get('id', '') or '')
    out_record = {
        'turn': turn,
        'turn_id': f'turn-{turn:04d}',
        'reply_hash': reply_hash,
        'status': 'ok',
        'summary': summary_text,
        'state_after': merged_state,
        'edited': False,
        'error': '',
        'model': model_label,
        'updated_at': int(time.time() * 1000),
    }
    if is_records_enabled():
        diag = {
            'max_output_tokens': int(model_cfg.get('max_output_tokens', 0) or 0),
            'finish_reason': usage.get('finish_reason') if isinstance(usage, dict) else None,
            'output_chars': len(str(reply or '')),
            'input_tokens': int(usage.get('input_tokens', 0) or 0) if isinstance(usage, dict) else 0,
            'output_tokens': int(usage.get('output_tokens', 0) or 0) if isinstance(usage, dict) else 0,
        }
        if isinstance(usage, dict) and usage.get('reasoning_tokens') is not None:
            diag['reasoning_tokens'] = usage.get('reasoning_tokens')
        if isinstance(usage, dict) and usage.get('reasoning_chars') is not None:
            diag['reasoning_chars'] = int(usage.get('reasoning_chars', 0) or 0)
        if records_dropped:
            diag['raw_on_truncation'] = str(reply or '')
        out_record['_summary_diag'] = diag

    if is_records_enabled() and not records_dropped:
        try:
            bad_fields = [
                k for k in ('facts', 'told', 'corrections', 'retracted')
                if parsed.get(k) is not None and not isinstance(parsed.get(k), list)
            ]
            if bad_fields:
                logger.warning(
                    'Turn %d records extraction fields %s have invalid non-list types; dropping malformed fields',
                    turn, bad_fields,
                )
            out_record['_records_extraction'] = {
                'facts': parsed.get('facts', []) if isinstance(parsed.get('facts'), list) else [],
                'told': parsed.get('told', []) if isinstance(parsed.get('told'), list) else [],
                'corrections': parsed.get('corrections', []) if isinstance(parsed.get('corrections'), list) else [],
                'retracted': parsed.get('retracted', []) if isinstance(parsed.get('retracted'), list) else [],
            }
        except Exception as exc:
            logger.warning('Failed to extract records payload for turn %d (%s); skipping extra fields', turn, exc)
    return out_record


def _memory_thresholds() -> tuple[int, int]:
    """读取 memory.big_every / memory.super_every，缺省 100 / 5。"""
    try:
        try:
            from model_config import load_runtime_config
        except ImportError:
            from .model_config import load_runtime_config
        mem = (load_runtime_config() or {}).get('memory', {}) or {}
    except Exception:
        mem = {}
    big_every = max(1, int(mem.get('big_every', 100) or 100))
    super_every = max(1, int(mem.get('super_every', 5) or 5))
    return big_every, super_every


# R2：大/超级总结一次性长文本整合，读超时不能沿用逐轮小结的 45 秒默认值。
BIG_SUPER_SUMMARY_MIN_TIMEOUT_SECONDS = 180

# P-6（port from prod 537c8f7）：逐轮小结长 JSON 输出，读超时同样只抬不降。
TURN_SUMMARY_MIN_TIMEOUT_SECONDS = 120


_SECTION_HEADING_RE = re.compile(r'^\s*##\s*(\S.*?)\s*$')

# R4-a：大/超级总结必须具备的五个二级标题（与 prompts/memory/*.md 一致）
BIG_SUPER_REQUIRED_SECTIONS = ('剧情', '人物档案', '未解线索', '设定', '秘密与知情')


def _missing_summary_sections(content: str) -> list[str]:
    """返回 content 中缺失的二级标题名称，顺序同 BIG_SUPER_REQUIRED_SECTIONS。

    只认行首的二级标题（^##<空白><名称><空白>$），三级标题与句中出现都不算。
    """
    present = set()
    for line in str(content or '').splitlines():
        m = _SECTION_HEADING_RE.match(line)
        if m:
            present.add(m.group(1))
    return [name for name in BIG_SUPER_REQUIRED_SECTIONS if name not in present]


class SummaryIncompleteError(Exception):
    """R4-b：大/超级总结缺少必备二级标题。record 为已生成好的完整记录。"""

    def __init__(self, label: str, missing: list[str], record: dict):
        self.label = label
        self.missing = list(missing)
        self.record = record
        super().__init__(f'{label} incomplete: missing_sections={self.missing}')


def _safe_int(value) -> int:
    """把 usage 里的数值安全转成 int，异常或缺失一律按 0。"""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _log_summary_usage(label: str, model_cfg: dict, usage, reply) -> None:
    """R3-a：大/超级总结调用成功后补记 finish_reason 与 token 用量。

    纯诊断，任何异常都不得影响生成结果；records_enabled 关时不写。
    """
    try:
        if not is_records_enabled():
            return
        info = usage if isinstance(usage, dict) else {}
        reasoning_chars = info.get('reasoning_chars')
        logger.info(
            '%s: finish_reason=%s max_output_tokens=%d input_tokens=%d '
            'output_tokens=%d reasoning_tokens=%s output_chars=%d reasoning_chars=%s',
            label,
            info.get('finish_reason'),
            _safe_int(model_cfg.get('max_output_tokens')),
            _safe_int(info.get('input_tokens')),
            _safe_int(info.get('output_tokens')),
            info.get('reasoning_tokens'),
            len(str(reply or '')),
            None if reasoning_chars is None else _safe_int(reasoning_chars),
        )
    except Exception:
        pass


def _log_summary_http_error(label: str, err: Exception) -> None:
    """大/超级总结调用 HTTP 失败时，记录状态码与响应体前 500 字。

    仅写日志：读 body 失败一律吞掉，绝不因此再抛，也不改变原有失败处理逻辑。
    """
    if not isinstance(err, HTTPError):
        return
    status = getattr(err, 'code', None)
    body_text = ''
    try:
        raw = err.read()
        if isinstance(raw, (bytes, bytearray)):
            body_text = bytes(raw).decode('utf-8', 'replace')
        elif raw is None:
            body_text = ''
        else:
            body_text = str(raw)
    except Exception:
        body_text = '<body unreadable>'
    logger.warning('%s failed: http_status=%s body=%s', label, status, body_text[:500])


def generate_big_summary(session_id: str, index: int, *, big_every: int | None = None) -> dict:
    """生成第 index 份大总结（覆盖 big_every 轮小结）。"""
    if big_every is None:
        big_every, _ = _memory_thresholds()
    turn_start = (index - 1) * big_every + 1
    turn_end = index * big_every
    all_turns = load_turn_summaries(session_id)
    interval_turns = [t for t in all_turns if turn_start <= int(t.get('turn', 0) or 0) <= turn_end]

    # 检查是否有 failed 或缺失的小结
    summaries_text_lines = []
    for t_num in range(turn_start, turn_end + 1):
        matching = next((it for it in interval_turns if int(it.get('turn', 0) or 0) == t_num), None)
        if matching and matching.get('status') == 'ok' and matching.get('summary'):
            summaries_text_lines.append(f"第{t_num}轮：{matching.get('summary')}")
        else:
            # 缺失或失败的小结：附上原文
            pair = load_history_turn_pair(session_id, t_num)
            u = pair.get('user', {}).get('content', '') if pair else ''
            a = pair.get('assistant', {}).get('content', '') if pair else ''
            summaries_text_lines.append(f"第{t_num}轮小结缺失（原文：用户：{u}；叙事：{a}）")

    interval_turn_summaries = '\n'.join(summaries_text_lines)

    # 上一份大总结：按 index - 1 找前序总结，避免拿当前总结自己或更后面的总结
    bigs = load_big_summaries(session_id)
    prev_big_record = next((b for b in bigs if int(b.get('index', 0) or 0) == index - 1), None)
    prev_big_content = prev_big_record.get('content', '') if prev_big_record else "暂无上一份大总结"

    state = load_simple_state(session_id)
    template = _load_prompt_template('big-summary.md')
    user_prompt = fill_prompt_template(template, 
        previous_big_summary=prev_big_content,
        interval_turn_summaries=interval_turn_summaries,
        current_state=json.dumps(state, ensure_ascii=False, indent=2),
    )
    system_prompt = "你是长期记忆整合助手。必须严格按照'## 剧情'、'## 人物档案'、'## 未解线索'、'## 设定'、'## 秘密与知情'五个二级标题组织 Markdown 输出。"

    model_cfg = resolve_provider_model('summarizer')
    model_cfg['max_output_tokens'] = 8000
    model_cfg['stream'] = False
    # R1-a：大总结要求四段 Markdown，不能继承 summarizer 的 json_object 约束
    model_cfg['response_format'] = None
    # R2：读超时只抬不降（角色已配更大值则保持原值）
    model_cfg['timeout_seconds'] = max(
        _request_timeout(model_cfg.get('timeout_seconds')),
        BIG_SUPER_SUMMARY_MIN_TIMEOUT_SECONDS,
    )

    try:
        reply, usage = call_model(model_cfg, system_prompt, user_prompt)
    except HTTPError as err:
        _log_summary_http_error(f'Big summary B{index} call', err)
        raise
    # R3-a：纯诊断日志，放在 strip 之前以记录原始回复长度
    _log_summary_usage(f'Big summary B{index} call', model_cfg, usage, reply)
    content = reply.strip()

    # P-3（port from prod 537c8f7）：剥离模型擅自添加的未授权 ★
    content = strip_unauthorized_stars(content, prev_big_content)

    # ★ 校验与自动重试/补回
    restored_stars = []
    if prev_big_content and prev_big_content != "暂无上一份大总结":
        prev_stars = extract_starred_names(prev_big_content)
        missing_stars = [n for n in prev_stars if f"★{n}" not in content and f"★ {n}" not in content]
        if missing_stars:
            logger.info("Big summary retry for missing stars: %s", missing_stars)
            retry_prompt = user_prompt + f"\n\n注意：上一版人物档案中的重要角色 {missing_stars} 必须保留 ★ 标记与完整档案！请重新输出完整大总结。"
            try:
                retry_reply, retry_usage = call_model(model_cfg, system_prompt, retry_prompt)
                _log_summary_usage(f'Big summary B{index} ★ retry call', model_cfg, retry_usage, retry_reply)
                content = strip_unauthorized_stars(retry_reply.strip(), prev_big_content)
            except HTTPError as err:
                _log_summary_http_error(f'Big summary B{index} ★ retry call', err)
            except Exception:
                pass
            content, restored_stars = verify_and_restore_stars(content, prev_big_content)

    record = {
        'index': index,
        'turn_start': turn_start,
        'turn_end': turn_end,
        'status': 'ok',
        'content': content,
        'edited': False,
        'stale': False,
        'restored_stars': restored_stars,
        'error': '',
        'model': _extract_model_name(model_cfg.get('model', '')),
        'updated_at': int(time.time() * 1000),
    }
    # R4-b：records 开启时校验必备二级标题，缺段判失败交给调度层重试
    if is_records_enabled():
        missing_sections = _missing_summary_sections(content)
        if missing_sections:
            label = f'Big summary B{index}'
            record['status'] = 'incomplete'
            record['missing_sections'] = missing_sections
            logger.warning('%s incomplete: missing_sections=%s output_chars=%d',
                           label, missing_sections, len(content))
            raise SummaryIncompleteError(label, missing_sections, record)
    return record


def generate_super_summary(session_id: str, index: int, *, big_every: int | None = None, super_every: int | None = None) -> dict:
    """生成第 index 份超级总结（合并 super_every 份大总结）。"""
    if big_every is None or super_every is None:
        cfg_big, cfg_super = _memory_thresholds()
        big_every = big_every or cfg_big
        super_every = super_every or cfg_super
    big_start_idx = (index - 1) * super_every + 1
    big_end_idx = index * super_every
    turn_start = (big_start_idx - 1) * big_every + 1
    turn_end = big_end_idx * big_every

    bigs = load_big_summaries(session_id)
    interval_bigs = [b for b in bigs if big_start_idx <= int(b.get('index', 0) or 0) <= big_end_idx and b.get('content')]
    bigs_text = '\n\n---\n\n'.join(
        f"### 大总结 B{b.get('index')} (第{b.get('turn_start')}-{b.get('turn_end')}轮)\n{b.get('content')}"
        for b in interval_bigs
    )
    big_span_table = '；'.join(
        f'B{n}=第{(n - 1) * big_every + 1}-{n * big_every}轮'
        for n in range(1, big_end_idx + 1)
    )

    supers = load_super_summaries(session_id)
    prev_super_record = next((s for s in supers if int(s.get('index', 0) or 0) == index - 1), None)
    prev_super_content = prev_super_record.get('content', '') if prev_super_record else "暂无上一份超级总结"

    template = _load_prompt_template('super-summary.md')
    user_prompt = fill_prompt_template(template, 
        previous_super_summary=prev_super_content,
        interval_big_summaries=bigs_text,
        big_span_table=big_span_table,
    )
    system_prompt = "你是超级记忆提炼专家。必须严格按照'## 剧情'、'## 人物档案'、'## 未解线索'、'## 设定'、'## 秘密与知情'五个二级标题组织 Markdown 输出。"

    model_cfg = resolve_provider_model('summarizer')
    model_cfg['max_output_tokens'] = 8000
    model_cfg['stream'] = False
    # R1-a：超级总结要求四段 Markdown，不能继承 summarizer 的 json_object 约束
    model_cfg['response_format'] = None
    # R2：读超时只抬不降（角色已配更大值则保持原值）
    model_cfg['timeout_seconds'] = max(
        _request_timeout(model_cfg.get('timeout_seconds')),
        BIG_SUPER_SUMMARY_MIN_TIMEOUT_SECONDS,
    )

    try:
        reply, usage = call_model(model_cfg, system_prompt, user_prompt)
    except HTTPError as err:
        _log_summary_http_error(f'Super summary S{index} call', err)
        raise
    # R3-a：纯诊断日志，放在 strip 之前以记录原始回复长度
    _log_summary_usage(f'Super summary S{index} call', model_cfg, usage, reply)
    content = reply.strip()

    restored_stars = []
    reference_for_stars = prev_super_content if prev_super_content != "暂无上一份超级总结" else bigs_text
    # P-3（port from prod 537c8f7）：剥离模型擅自添加的未授权 ★（参照同上）
    content = strip_unauthorized_stars(content, reference_for_stars)
    if reference_for_stars:
        prev_stars = extract_starred_names(reference_for_stars)
        missing_stars = [n for n in prev_stars if f"★{n}" not in content and f"★ {n}" not in content]
        if missing_stars:
            retry_prompt = user_prompt + f"\n\n注意：重要角色 {missing_stars} 必须保留 ★ 标记与完整档案！请重新输出。"
            try:
                retry_reply, retry_usage = call_model(model_cfg, system_prompt, retry_prompt)
                _log_summary_usage(f'Super summary S{index} ★ retry call', model_cfg, retry_usage, retry_reply)
                content = strip_unauthorized_stars(retry_reply.strip(), reference_for_stars)
            except HTTPError as err:
                _log_summary_http_error(f'Super summary S{index} ★ retry call', err)
            except Exception:
                pass
            content, restored_stars = verify_and_restore_stars(content, reference_for_stars)

    record = {
        'index': index,
        'turn_start': turn_start,
        'turn_end': turn_end,
        'big_range': [big_start_idx, big_end_idx],
        'status': 'ok',
        'content': content,
        'edited': False,
        'stale': False,
        'restored_stars': restored_stars,
        'error': '',
        'model': _extract_model_name(model_cfg.get('model', '')),
        'updated_at': int(time.time() * 1000),
    }
    # R4-b：records 开启时校验必备二级标题，缺段判失败交给调度层重试
    if is_records_enabled():
        missing_sections = _missing_summary_sections(content)
        if missing_sections:
            label = f'Super summary S{index}'
            record['status'] = 'incomplete'
            record['missing_sections'] = missing_sections
            logger.warning('%s incomplete: missing_sections=%s output_chars=%d',
                           label, missing_sections, len(content))
            raise SummaryIncompleteError(label, missing_sections, record)
    # T3：超过长度上限只记日志，不截断、不重试、不加调用
    if len(content) > 6500:
        logger.warning('Super summary S%d over length cap: chars=%d（cap 6500）', index, len(content))
    return record


# ---------------------------------------------------------------------------
# 异步调度与 Worker (Async Dispatcher)
# ---------------------------------------------------------------------------

_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix='simple_memory_worker')
_SESSION_FUTURES: dict[str, concurrent.futures.Future] = {}
_FUTURES_LOCK = threading.Lock()

# R4-b：大/超级总结缺段重试计数（进程内），键为 (session_id, 'big'|'super', index)
_INCOMPLETE_ATTEMPTS: dict[tuple[str, str, int], int] = {}
INCOMPLETE_MAX_ATTEMPTS = 3


def _note_incomplete_attempt(session_id: str, kind: str, index: int) -> int:
    """记一次缺段失败，返回累计次数（满 INCOMPLETE_MAX_ATTEMPTS 由调用方接受残缺产物）。"""
    key = (session_id, kind, index)
    with _FUTURES_LOCK:
        attempts = _INCOMPLETE_ATTEMPTS.get(key, 0) + 1
        _INCOMPLETE_ATTEMPTS[key] = attempts
    return attempts


def _clear_incomplete_attempts(session_id: str, kind: str, index: int) -> None:
    with _FUTURES_LOCK:
        _INCOMPLETE_ATTEMPTS.pop((session_id, kind, index), None)


# 同一会话在任务运行期间又收到 enqueue 时，记一个"需要再跑一轮"的标记，
# 任务结束时（在 _FUTURES_LOCK 内）检查并续跑，避免新一轮小结被拖到再下一轮。
_RERUN_REQUESTED: set[str] = set()
# 每个会话只保存"最新一轮"的裁定结果：(turn, arbiter_result)。
# 补跑旧轮次时不传裁定结果，避免把别的轮次的裁定喂给它。
_LATEST_ARBITER: dict[str, tuple[int, Optional[dict]]] = {}


def _current_reply_hash(session_id: str, turn: int) -> str | None:
    """返回该轮 assistant 原文的 hash；该轮不存在时返回 None。"""
    pair = load_history_turn_pair(session_id, turn)
    if not pair:
        return None
    content = pair.get('assistant', {}).get('content', '') or ''
    return hashlib.sha1(content.encode('utf-8')).hexdigest()


def _find_turn_record(session_id: str, turn: int) -> dict | None:
    for rec in load_turn_summaries(session_id):
        if int(rec.get('turn', 0) or 0) == turn:
            return rec
    return None


def _record_memory_extraction_trace(
    session_id: str,
    turn: int,
    summary_diag: Optional[dict],
    extract_stats: Optional[dict],
) -> None:
    """将本轮抽取统计与小结调用诊断写入 turn-trace（仅在 trace.enabled 时）。"""
    if isinstance(summary_diag, dict):
        logger.info(
            'Turn %d summary call: finish_reason=%s max_output_tokens=%d input_tokens=%d '
            'output_tokens=%d reasoning_tokens=%s output_chars=%d reasoning_chars=%s',
            int(turn),
            summary_diag.get('finish_reason'),
            int(summary_diag.get('max_output_tokens', 0) or 0),
            int(summary_diag.get('input_tokens', 0) or 0),
            int(summary_diag.get('output_tokens', 0) or 0),
            summary_diag.get('reasoning_tokens'),
            int(summary_diag.get('output_chars', 0) or 0),
            summary_diag.get('reasoning_chars'),
        )
    try:
        from runtime_store import load_turn_trace, save_turn_trace, trace_runtime_settings
    except ImportError:
        from .runtime_store import load_turn_trace, save_turn_trace, trace_runtime_settings
    if not (trace_runtime_settings() or {}).get('enabled'):
        return
    turn_id = f'turn-{int(turn):04d}'
    trace = load_turn_trace(session_id, turn_id)
    if not isinstance(trace, dict):
        trace = {}
    runtime = trace.setdefault('runtime', {})
    diag_payload: dict = {}
    if isinstance(extract_stats, dict):
        diag_payload.update(extract_stats)
    if isinstance(summary_diag, dict):
        summary_call = {
            'max_output_tokens': summary_diag.get('max_output_tokens', 0),
            'finish_reason': summary_diag.get('finish_reason'),
            'output_chars': summary_diag.get('output_chars', 0),
            'input_tokens': summary_diag.get('input_tokens', 0),
            'output_tokens': summary_diag.get('output_tokens', 0),
        }
        if 'reasoning_tokens' in summary_diag:
            summary_call['reasoning_tokens'] = summary_diag['reasoning_tokens']
        if 'reasoning_chars' in summary_diag:
            summary_call['reasoning_chars'] = summary_diag['reasoning_chars']
        diag_payload['summary_call'] = summary_call
        if 'raw_on_truncation' in summary_diag:
            runtime['summary_raw_on_truncation'] = summary_diag['raw_on_truncation']
    if diag_payload:
        runtime['memory_extraction'] = diag_payload
    save_turn_trace(session_id, turn_id, trace)


def _process_turn_summary(session_id: str, t_rec: dict, arbiter_for_turn: Optional[dict]) -> None:
    t_num = int(t_rec.get('turn', 0) or 0)
    expected_hash = t_rec.get('reply_hash', '')
    try:
        result = generate_turn_summary(session_id, t_num, arbiter_result=arbiter_for_turn)
        error: Exception | None = None
    except Exception as err:  # 模型失败 / JSON 解析失败
        logger.exception("Failed to generate turn summary for turn %d", t_num)
        result, error = None, err

    # 4.3 有效性校验：成功和失败两条分支都在锁内确认该轮仍然存在且原文未变
    with session_lock(session_id):
        current = _find_turn_record(session_id, t_num)
        cur_hash = _current_reply_hash(session_id, t_num)
        if current is None or cur_hash is None:
            # 该轮已被删除：丢弃结果，不"复活"记录
            logger.info("Discarding turn summary for turn %d (turn deleted)", t_num)
            return
        if (current.get('reply_hash') or '') != (expected_hash or ''):
            # 记录已被重新生成替换，新的 pending 记录会由下一次任务处理
            logger.info("Discarding turn summary for turn %d (record replaced)", t_num)
            return
        if expected_hash and cur_hash != expected_hash:
            # 原文变了但记录没被替换：标记失败计入重试，避免无限补跑
            logger.info("Discarding turn summary for turn %d (reply changed)", t_num)
            result, error = None, RuntimeError('reply changed since placeholder was written')

        if result is not None:
            if current.get('edited'):
                logger.info("Discarding turn summary for turn %d (user manually edited it)", t_num)
                return
            records_extraction = result.pop('_records_extraction', None)
            summary_diag = result.pop('_summary_diag', None)
            prev_state_before_save = load_simple_state(session_id) if is_records_enabled() else {}
            upsert_turn_summary(session_id, result)
            # 只有在这一轮仍是最新一轮时才更新全局 state.json
            latest_turns = load_turn_summaries(session_id)
            if latest_turns and int(latest_turns[-1].get('turn', 0) or 0) == t_num:
                save_simple_state(session_id, result['state_after'])
            if is_records_enabled():
                try:
                    prev_turn_num = 0
                    prev_turn_hash = ''
                    for pt in reversed(latest_turns):
                        if int(pt.get('turn', 0) or 0) < t_num:
                            prev_turn_num = int(pt.get('turn', 0) or 0)
                            prev_turn_hash = str(pt.get('reply_hash', '') or '')
                            break
                    migrate_secrets_if_needed(
                        session_id,
                        prev_state_before_save.get('secrets', []),
                        turn=prev_turn_num,
                        reply_hash=prev_turn_hash,
                    )
                    sync_state_secrets_to_records(
                        session_id,
                        (result.get('state_after') or {}).get('secrets', []),
                        turn=t_num,
                        reply_hash=result.get('reply_hash', ''),
                    )
                    extract_stats = None
                    narrator_reply = ''
                    try:
                        pair = load_history_turn_pair(session_id, t_num)
                        narrator_reply = ((pair or {}).get('assistant') or {}).get('content', '') or ''
                    except Exception:
                        logger.warning(
                            "Failed to load narrator reply for turn %d; told/said_by text fallback disabled",
                            t_num,
                        )
                        narrator_reply = ''
                    if isinstance(records_extraction, dict):
                        extract_stats = ingest_turn_extraction(
                            session_id,
                            t_num,
                            state=result.get('state_after', {}),
                            parsed=records_extraction,
                            reply_hash=result.get('reply_hash', ''),
                            narrator_reply=narrator_reply,
                        )
                    _record_memory_extraction_trace(session_id, t_num, summary_diag, extract_stats)
                except Exception:
                    logger.exception("Failed to ingest subjective records for turn %d", t_num)
        else:
            failed = dict(current)
            failed['status'] = 'failed'
            failed['error'] = str(error)
            failed['retry_count'] = int(current.get('retry_count', 0) or 0) + 1
            failed['updated_at'] = int(time.time() * 1000)
            upsert_turn_summary(session_id, failed)


def _append_big_summary_result(session_id: str, next_big_index: int, big_res: dict,
                               task_start_time: int, big_start: int, big_end: int) -> None:
    """按原有追加逻辑写入一份大总结（含 len 检查与 stale 判定）。"""
    with session_lock(session_id):
        cur_bigs = load_big_summaries(session_id)
        if len(cur_bigs) + 1 == next_big_index:
            interval_now = [
                t for t in load_turn_summaries(session_id)
                if big_start <= int(t.get('turn', 0) or 0) <= big_end
            ]
            if any(int(t.get('updated_at', 0) or 0) > task_start_time for t in interval_now):
                big_res['stale'] = True
            cur_bigs.append(big_res)
            save_big_summaries(session_id, cur_bigs)


def _append_super_summary_result(session_id: str, next_super_index: int, super_res: dict) -> None:
    """按原有追加逻辑写入一份超级总结（含 len 检查）。"""
    with session_lock(session_id):
        cur_supers = load_super_summaries(session_id)
        if len(cur_supers) + 1 == next_super_index:
            cur_supers.append(super_res)
            save_super_summaries(session_id, cur_supers)


def _run_session_memory_job(session_id: str, user_id: str, character_id: str) -> None:
    """后台任务执行体：补齐小结 -> 按轮次触发大总结 -> 按份数触发超级总结。"""
    with active_user_context(user_id):
        token = set_active_character_override(character_id)
        needs_more = False
        try:
            big_every, super_every = _memory_thresholds()

            # 1. 补齐 pending / failed 小结，每次最多 3 条
            turn_summaries = load_turn_summaries(session_id)
            need_run_turns = [
                t for t in turn_summaries
                if t.get('status') in {'pending', 'failed'} and int(t.get('retry_count', 0) or 0) < 3
            ]
            with _FUTURES_LOCK:
                latest_arbiter = _LATEST_ARBITER.get(session_id)
            for t_rec in need_run_turns[:3]:
                t_num = int(t_rec.get('turn', 0) or 0)
                arbiter_for_turn = latest_arbiter[1] if latest_arbiter and latest_arbiter[0] == t_num else None
                _process_turn_summary(session_id, t_rec, arbiter_for_turn)
            if len(need_run_turns) > 3:
                needs_more = True

            # 2. 大总结：按轮次到达触发（缺失/失败的小结在生成函数里用原文代替）
            all_turns = load_turn_summaries(session_id)
            max_turn = max((int(t.get('turn', 0) or 0) for t in all_turns), default=0)
            bigs = load_big_summaries(session_id)
            next_big_index = len(bigs) + 1
            big_start = (next_big_index - 1) * big_every + 1
            big_end = next_big_index * big_every
            if max_turn >= big_end:
                interval = [t for t in all_turns if big_start <= int(t.get('turn', 0) or 0) <= big_end]
                # 区间内还有从未尝试过的 pending 小结：先补跑，下一轮任务再生成大总结
                if any(t.get('status') == 'pending' for t in interval):
                    needs_more = True
                else:
                    task_start_time = int(time.time() * 1000)
                    try:
                        big_res = generate_big_summary(session_id, next_big_index, big_every=big_every)
                        _clear_incomplete_attempts(session_id, 'big', next_big_index)
                        _append_big_summary_result(
                            session_id, next_big_index, big_res, task_start_time, big_start, big_end,
                        )
                    except SummaryIncompleteError as err:
                        attempts = _note_incomplete_attempt(session_id, 'big', next_big_index)
                        if attempts >= INCOMPLETE_MAX_ATTEMPTS:
                            logger.warning(
                                '%s accepted after %d incomplete attempts: missing_sections=%s',
                                err.label, attempts, err.missing,
                            )
                            _append_big_summary_result(
                                session_id, next_big_index, err.record, task_start_time, big_start, big_end,
                            )
                            _clear_incomplete_attempts(session_id, 'big', next_big_index)
                    except Exception:
                        logger.exception("Failed to generate big summary %d", next_big_index)

            # 3. 超级总结：大总结份数到达触发
            bigs = load_big_summaries(session_id)
            supers = load_super_summaries(session_id)
            next_super_index = len(supers) + 1
            if len(bigs) >= next_super_index * super_every:
                try:
                    super_res = generate_super_summary(
                        session_id, next_super_index, big_every=big_every, super_every=super_every,
                    )
                    _clear_incomplete_attempts(session_id, 'super', next_super_index)
                    _append_super_summary_result(session_id, next_super_index, super_res)
                except SummaryIncompleteError as err:
                    attempts = _note_incomplete_attempt(session_id, 'super', next_super_index)
                    if attempts >= INCOMPLETE_MAX_ATTEMPTS:
                        logger.warning(
                            '%s accepted after %d incomplete attempts: missing_sections=%s',
                            err.label, attempts, err.missing,
                        )
                        _append_super_summary_result(session_id, next_super_index, err.record)
                        _clear_incomplete_attempts(session_id, 'super', next_super_index)
                except Exception:
                    logger.exception("Failed to generate super summary %d", next_super_index)
            # 4. 执行由 regenerate 接口投递的主动重生成任务
            with _FUTURES_LOCK:
                my_regen_jobs = _REGEN_JOBS.pop(session_id, [])
            for r_job in my_regen_jobs:
                j_type = r_job.get('type')
                t_id = int(r_job.get('target_id', 0) or 0)
                if j_type == 'big_summary':
                    try:
                        res = generate_big_summary(session_id, t_id, big_every=big_every)
                        with session_lock(session_id):
                            cur_bigs = load_big_summaries(session_id)
                            for i, b in enumerate(cur_bigs):
                                if int(b.get('index', 0) or 0) == t_id:
                                    res['regenerating'] = False
                                    cur_bigs[i] = res
                                    break
                            save_big_summaries(session_id, cur_bigs)
                    except Exception as err:
                        logger.exception("Failed regenerating big summary %d", t_id)
                        with session_lock(session_id):
                            cur_bigs = load_big_summaries(session_id)
                            for b in cur_bigs:
                                if int(b.get('index', 0) or 0) == t_id:
                                    b['status'] = 'failed'
                                    b['regenerating'] = False
                                    b['error'] = str(err)
                                    break
                            save_big_summaries(session_id, cur_bigs)
                elif j_type == 'super_summary':
                    try:
                        res = generate_super_summary(session_id, t_id, big_every=big_every, super_every=super_every)
                        with session_lock(session_id):
                            cur_supers = load_super_summaries(session_id)
                            for i, s in enumerate(cur_supers):
                                if int(s.get('index', 0) or 0) == t_id:
                                    res['regenerating'] = False
                                    cur_supers[i] = res
                                    break
                            save_super_summaries(session_id, cur_supers)
                    except Exception as err:
                        logger.exception("Failed regenerating super summary %d", t_id)
                        with session_lock(session_id):
                            cur_supers = load_super_summaries(session_id)
                            for s in cur_supers:
                                if int(s.get('index', 0) or 0) == t_id:
                                    s['status'] = 'failed'
                                    s['regenerating'] = False
                                    s['error'] = str(err)
                                    break
                            save_super_summaries(session_id, cur_supers)
        finally:
            reset_active_character_override(token)
            with _FUTURES_LOCK:
                rerun = needs_more or session_id in _RERUN_REQUESTED
                _RERUN_REQUESTED.discard(session_id)
                if rerun:
                    _SESSION_FUTURES[session_id] = _EXECUTOR.submit(
                        _run_session_memory_job, session_id, user_id, character_id,
                    )
                else:
                    _SESSION_FUTURES.pop(session_id, None)


def enqueue_after_turn(session_id: str, turn: int, *, arbiter_result: Optional[dict] = None, update_arbiter: bool = True) -> None:
    """每轮提交后放入队列调度。已有任务在跑时，标记续跑而不是丢弃。"""
    user_id = active_user_id()
    char_id = active_character_id()
    with _FUTURES_LOCK:
        if update_arbiter:
            _LATEST_ARBITER[session_id] = (int(turn), arbiter_result)
        existing = _SESSION_FUTURES.get(session_id)
        if existing and not existing.done():
            _RERUN_REQUESTED.add(session_id)
            return
        _SESSION_FUTURES[session_id] = _EXECUTOR.submit(_run_session_memory_job, session_id, user_id, char_id)


def wait_idle(session_id: str, timeout_s: float = 20.0) -> bool:
    """等待该会话的后台任务（包括续跑的任务）结束，最多 timeout_s 秒。

    调用方不能持有会话锁：后台任务提交结果时需要这把锁。
    """
    deadline = time.monotonic() + timeout_s
    while True:
        with _FUTURES_LOCK:
            future = _SESSION_FUTURES.get(session_id)
        if not future or future.done():
            # done 之后 finally 可能刚续跑了新任务，再看一次
            with _FUTURES_LOCK:
                nxt = _SESSION_FUTURES.get(session_id)
            if not nxt or nxt.done() or nxt is future:
                return True
            future = nxt
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.warning("wait_idle timed out for session %s after %ss", session_id, timeout_s)
            return False
        try:
            future.result(timeout=remaining)
        except concurrent.futures.TimeoutError:
            logger.warning("wait_idle timed out for session %s after %ss", session_id, timeout_s)
            return False
        except Exception:
            logger.exception("Background memory job failed in wait_idle")


def cancel_and_wait(session_id: str, timeout_s: float = 5.0) -> None:
    """重新生成或删除前调用（锁外）。取消续跑标记，并等待正在运行的任务结束。

    已开始执行的任务无法真正取消，靠提交时的 hash / 存在性校验丢弃结果。
    """
    with _FUTURES_LOCK:
        _RERUN_REQUESTED.discard(session_id)
        _REGEN_JOBS.pop(session_id, None)
        _LATEST_ARBITER.pop(session_id, None)
        future = _SESSION_FUTURES.get(session_id)
    if not future:
        return
    future.cancel()
    try:
        future.result(timeout=timeout_s)
    except Exception:
        pass


def clean_stale_regenerating_flags(session_id: str) -> None:
    """清理服务重启后遗留的 regenerating 标记（若后台没有该会话的活动任务）。"""
    with _FUTURES_LOCK:
        future = _SESSION_FUTURES.get(session_id)
        running = bool(future and not future.done())
    if not running:
        with _MEMORY_LOCK:
            bigs = load_big_summaries(session_id)
            changed_bigs = False
            for b in bigs:
                if b.get('regenerating'):
                    b['regenerating'] = False
                    changed_bigs = True
            if changed_bigs:
                save_big_summaries(session_id, bigs)

            supers = load_super_summaries(session_id)
            changed_supers = False
            for s in supers:
                if s.get('regenerating'):
                    s['regenerating'] = False
                    changed_supers = True
            if changed_supers:
                save_super_summaries(session_id, supers)


_REGEN_JOBS: dict[str, list[dict]] = {}


def enqueue_regenerate_job(session_id: str, job_type: str, target_id: int) -> None:
    """将重新生成任务（big_summary / super_summary）排入主 worker 队列，统一走锁与 session future 管控。"""
    user_id = active_user_id()
    char_id = active_character_id()
    with _FUTURES_LOCK:
        job_list = _REGEN_JOBS.setdefault(session_id, [])
        job_list.append({'type': job_type, 'target_id': target_id})
        existing = _SESSION_FUTURES.get(session_id)
        if existing and not existing.done():
            _RERUN_REQUESTED.add(session_id)
            return
        _SESSION_FUTURES[session_id] = _EXECUTOR.submit(_run_session_memory_job, session_id, user_id, char_id)


def job_status(session_id: str) -> dict:
    """获取当前任务执行状态。"""
    with _FUTURES_LOCK:
        future = _SESSION_FUTURES.get(session_id)
        running = bool(future and not future.done())
    return {
        'running': running,
    }
