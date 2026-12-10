#!/usr/bin/env python3
import copy
import hashlib
import json
import logging
import os
import re
import time
from typing import Any

try:
    from .arbiter_runtime import run_arbiter
    from .world_check import narrator_block as world_check_narrator_block, public_summary as world_check_summary, run_world_check
    from .world_skeleton import world_skeleton_for_scene
    from .arbiter_state import merge_arbiter_state
    from .continuity_resolver import resolve_important_npc_continuity
    from .continuity_hints import normalized_hint_entries
    from .important_npc_tracker import update_important_npcs
    from .thread_tracker import apply_thread_tracker
    from .runtime_store import append_history, build_state_snapshot, load_canon, load_continuity_hints, load_event_summaries, load_history, load_meta, load_session_persona_layers, load_state, load_summary, save_meta, save_state, save_turn_trace, seed_default_state, session_paths, upsert_event_summary, web_runtime_settings
    from .actor_registry import update_actor_registry
    from .summary_updater import update_summary
    from .summary_chunks import update_summary_chunks
    from .context_builder import build_runtime_context
    from .bootstrap_session import bootstrap_session
    from .opening import build_opening_choice_reply, build_opening_reply, initialize_opening_choice_state, initialize_opening_state, is_opening_command, resolve_opening_choice
    from .model_config import resolve_provider_model, load_runtime_config
    from .model_client import call_model
    from .model_client import looks_incomplete_reply, narrator_reply_rejection_reason
    from .narrator_input import build_narrator_input, extract_recall_block, prompt_block_stats
    from .paths import normalize_session_id
    from .state_fragment import build_state_fragment, build_state_from_fragment, merge_reply_skeleton
    from .state_keeper import StateKeeperCallError, call_state_keeper, call_skeleton_keeper, skeleton_keeper_enabled, retry_possession_keeper
    from .persona_updater import update_persona
    from .state_fragment import merge_state_skeleton
    from .event_ledger import build_event_ledger_with_llm, build_event_summary_item, extract_time_location_anchor
    from .memory_maintenance import canonicalize_state_memory, resolve_stale_state_threads
    from .session_auditor import run_session_audit
    from .fact_log import FactLog, merge_projected_important_npcs
    from .persona_distiller import distill_persona
    from .simple_memory import (
        enqueue_after_turn,
        load_simple_state,
        save_simple_state,
        upsert_turn_summary,
    )
except ImportError:
    from arbiter_runtime import run_arbiter
    from world_check import narrator_block as world_check_narrator_block, public_summary as world_check_summary, run_world_check
    from world_skeleton import world_skeleton_for_scene
    from arbiter_state import merge_arbiter_state
    from continuity_resolver import resolve_important_npc_continuity
    from continuity_hints import normalized_hint_entries
    from important_npc_tracker import update_important_npcs
    from thread_tracker import apply_thread_tracker
    from runtime_store import append_history, build_state_snapshot, load_canon, load_continuity_hints, load_event_summaries, load_history, load_meta, load_session_persona_layers, load_state, load_summary, save_meta, save_state, save_turn_trace, seed_default_state, session_paths, upsert_event_summary, web_runtime_settings
    from actor_registry import update_actor_registry
    from summary_updater import update_summary
    from summary_chunks import update_summary_chunks
    from context_builder import build_runtime_context
    from bootstrap_session import bootstrap_session
    from opening import build_opening_choice_reply, build_opening_reply, initialize_opening_choice_state, initialize_opening_state, is_opening_command, resolve_opening_choice
    from model_config import resolve_provider_model, load_runtime_config
    from model_client import call_model
    from model_client import looks_incomplete_reply, narrator_reply_rejection_reason
    from narrator_input import build_narrator_input, extract_recall_block, prompt_block_stats
    from paths import normalize_session_id
    from state_fragment import build_state_fragment, build_state_from_fragment, merge_reply_skeleton
    from state_keeper import StateKeeperCallError, call_state_keeper, call_skeleton_keeper, skeleton_keeper_enabled, retry_possession_keeper
    from persona_updater import update_persona
    from state_fragment import merge_state_skeleton
    from event_ledger import build_event_ledger_with_llm, build_event_summary_item, extract_time_location_anchor
    from memory_maintenance import canonicalize_state_memory, resolve_stale_state_threads
    from session_auditor import run_session_audit
    from fact_log import FactLog, merge_projected_important_npcs
    from persona_distiller import distill_persona
    from simple_memory import (
        enqueue_after_turn,
        load_simple_state,
        save_simple_state,
        upsert_turn_summary,
    )


TRACE_PROMPT_LIMIT = 4000
NARRATOR_FAILED_REPLY_TRACE_LIMIT = 12000
logger = logging.getLogger(__name__)
OBJECT_TRANSFER_TERMS = (
    '递给', '交给', '塞给', '接过', '拿走', '夺过', '收走', '放下', '放回', '搁下', '摆回',
    '收起', '亮出', '摸出', '掏出', '握住', '拿起', '取出', '归还', '还给', '落到', '交回',
)




def _trim_trace_text(text: str, limit: int = TRACE_PROMPT_LIMIT) -> str:
    value = str(text or '')
    if len(value) <= limit:
        return value
    return value[:limit] + '\n...[truncated]'


def _redact_trace_prompt(text: str) -> str:
    return re.sub(
        r'(?s)【命中玩家档案细节】\n.*?(?=\n\n【|$)',
        '【命中玩家档案细节】\n[redacted from turn trace; see prompt_block_stats for size]',
        str(text or ''),
    )


def _message_stage(stage: str, *, session_id: str, turn_id: str, client_turn_id: str = '') -> None:
    logger.info(
        'MESSAGE_STAGE stage=%s session_id=%s turn_id=%s client_turn_id=%s',
        stage,
        session_id,
        turn_id,
        client_turn_id or '-',
    )


def _slim_cached_response(response: dict) -> dict:
    """Drop the heavy state_snapshot before caching a response for idempotency.

    The snapshot is already persisted in state.json; caching a copy per turn
    (x MAX_IDEMPOTENCY_CACHE) is what bloated meta.json to multiple MB. On a
    cache hit, handle_message rehydrates state_snapshot from the current state so
    the replayed response keeps its normal shape.
    """
    if isinstance(response, dict) and 'state_snapshot' in response:
        return {k: v for k, v in response.items() if k != 'state_snapshot'}
    return response


def _cache_processed_turn(session_id: str, meta: dict, client_turn_id: str, response: dict) -> None:
    if client_turn_id:
        meta['processed_client_turn_ids'][client_turn_id] = _slim_cached_response(response)
    save_meta(session_id, meta)


def _state_keeper_failure_diagnostics(err: Exception, state_error: str) -> dict:
    usage = err.usage if isinstance(err, StateKeeperCallError) and isinstance(err.usage, dict) else None
    raw_reply = err.raw_reply if isinstance(err, StateKeeperCallError) else ''
    diagnostics = {
        'provider_requested': 'llm',
        'provider_used': 'fragment-baseline',
        'model_usage': copy.deepcopy(usage),
        'fallback_used': True,
        'fallback_reason': state_error,
    }
    if isinstance(raw_reply, str):
        diagnostics['raw_reply_empty'] = not raw_reply.strip()
        diagnostics['raw_reply_excerpt'] = _trim_trace_text(raw_reply, 600)
    return diagnostics


def _model_label(model_cfg: dict) -> str:
    return f"{model_cfg.get('provider_name', 'unknown')}:{model_cfg.get('model', {}).get('id', 'unknown')}"


def _secondary_narrator_model_cfg(primary_cfg: dict, keeper_cfg: dict) -> dict:
    secondary = copy.deepcopy(primary_cfg)
    secondary['provider_name'] = keeper_cfg.get('provider_name', secondary.get('provider_name'))
    secondary['provider'] = copy.deepcopy(keeper_cfg.get('provider', secondary.get('provider', {})))
    secondary['model'] = copy.deepcopy(keeper_cfg.get('model', secondary.get('model', {})))
    secondary['is_secondary_narrator'] = True
    secondary.pop('response_format', None)
    return secondary


def _narrator_style_retry_prompt(system_prompt: str, rejected_reply: str, *, attempt_count: int) -> str:
    excerpt = _trim_trace_text(str(rejected_reply or ''), 900)
    severity = '第二次仍然' if attempt_count >= 2 else '上一次'
    return (
        system_prompt
        + '\n\n【上次回复已被系统拒绝：叙事句式退化】\n'
        + f'{severity}出现模板化动作拆解，说明你正在复读坏句式。现在必须收束并重写本轮，不要延续上次文本。\n'
        + '严禁使用："X的方式是"、"X的方向是"、"不抖的方式是"、"抬的方向是"、"移的方向是"、"张的方式是"等解释模板。\n'
        + '严禁连续拆写嘴巴、舌头、喉结、眼珠、手指、肩背、抖动、方向、方式来填充篇幅。\n'
        + '本次回复必须更稳：用自然叙事直接写对白、事实、选择和行动结果；身体反应最多一两处，并且只能服务信息推进。\n'
        + '如果角色要回答问题，优先把答案说出来；不要让动作说明替代剧情推进。\n'
        + f'被拒绝片段摘录（不要模仿）：\n{excerpt}\n'
    )


def _narrator_micro_detail_retry_prompt(system_prompt: str, rejected_reply: str, *, attempt_count: int) -> str:
    excerpt = _trim_trace_text(str(rejected_reply or ''), 900)
    severity = '第二次仍然' if attempt_count >= 2 else '上一次'
    return (
        system_prompt
        + '\n\n【上次回复已被系统拒绝：微动作细节过密】\n'
        + f'{severity}把篇幅过多花在嘴唇、喉结、眼珠、手指、肩背、布料、呼吸等细小变化上。现在必须收束并重写本轮，不要延续上次文本。\n'
        + '保留必要的感官与动作，但只留下真正表达态度或状态的少数关键句；不要连续拆写身体部位、半寸一分、张合抖动、停顿几息来填充篇幅。\n'
        + '不要为了修正而强行加速剧情或硬塞新危险；按原本场景承接，只把无效微动作水分删掉。\n'
        + f'被拒绝片段摘录（不要模仿）：\n{excerpt}\n'
    )


PRIOR_EVENT_TEMPORAL_MARKERS = ('昨天', '前天', '之前', '先前', '上次', '刚才', '早些时候', '离开的时候')
PRIOR_EVENT_ASSERTION_MARKERS = ('明明', '已经', '曾经', '早就', '本来', '一起', '做过', '去过', '来过', '见过', '点亮过', '说过')
CONJECTURE_CUES = (
    '是否', '是不是', '会不会', '有没有可能', '可能', '也许', '难道',
    '有关', '关系', '关联', '同源', '类似', '像是', '为什么', '原因',
    '来历', '背景', '过去', '以前', '怎么回事', '猜', '推测', '怀疑',
    '验证', '确认', '查清', '弄清', '解释',
)
UNCERTAINTY_CUES = ('可能', '也许', '像是', '似乎', '大概', '推测', '猜', '怀疑', '待查', '查证', '不能确定', '未必', '暂时')
GENERIC_CLAIM_TOKENS = {
    '这个', '那个', '他们', '她们', '我们', '你们', '自己', '东西', '事情', '时候', '地方',
    '没有', '不是', '已经', '可能', '只是', '继续', '还是', '然后', '旁边', '里面', '外面',
}
SCENE_SHIFT_USER_CUES = (
    '回到', '回去', '回来', '离开', '前往', '赶往', '去往', '走到', '走向', '走进', '走出',
    '走回', '跑到', '跑向', '进入', '出去', '出来', '上车', '下车', '上去', '下去', '跳下',
    '跃下', '飞往', '传送', '抵达', '来到', '赶到', '沿着', '穿过', '跨进', '转移', '带到',
    '被带到', '梦到', '梦见', '回忆', '想起', '记起',
)
SCENE_LOCATION_STOP_TOKENS = {
    '当前', '地点', '时间', '这里', '那里', '这边', '那边', '附近', '一带', '外面', '里面',
    '边上', '方向', '原地', '途中', '路上',
}
USER_SPEECH_CUES = ('说：', '问：', '喊：', '答：', '说:', '问:', '喊:', '答:', '“', '"')
NPC_HEARD_UNSPOKEN_PATTERNS = (
    r'听见[^。\n]{0,24}(?:问题|问话|话)',
    r'听到[^。\n]{0,24}(?:问题|问话|话)',
    r'回应[^。\n]{0,24}(?:问题|问话)',
    r'回答[^。\n]{0,24}(?:问题|问话)',
)
NPC_PRIVATE_PROBE_MARKERS = (
    '贴符', '废符', '符胚', '木属性', '灵光', '压迫感', '枯河道',
    '感知到什么', '你昨晚', '你昨夜', '昨晚真去', '昨夜真去',
)


def _normal_text(text: str) -> str:
    return re.sub(r'\s+', '', str(text or ''))


def _claim_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for token in re.findall(r'[\u4e00-\u9fff]{2,8}|[A-Za-z][A-Za-z0-9_-]{1,20}', str(text or '')):
        if token in GENERIC_CLAIM_TOKENS:
            continue
        tokens.add(token)
        if re.fullmatch(r'[\u4e00-\u9fff]{3,8}', token):
            for size in (2, 3, 4):
                for idx in range(0, max(0, len(token) - size + 1)):
                    piece = token[idx:idx + size]
                    if piece not in GENERIC_CLAIM_TOKENS:
                        tokens.add(piece)
    return tokens


def _extract_current_user_text(text: str) -> str:
    value = str(text or '')
    match = re.search(r'(?s)【当前用户输入】\s*(.*?)(?:\n\s*【近端约束提醒】|\Z)', value)
    if match:
        return match.group(1).strip()
    return value


def _user_allows_scene_shift(current_user_text: str) -> bool:
    value = str(current_user_text or '')
    if not value.strip():
        return False
    return any(cue in value for cue in SCENE_SHIFT_USER_CUES)


def _user_has_spoken_text(current_user_text: str) -> bool:
    value = str(current_user_text or '')
    if not value.strip():
        return False
    return any(cue in value for cue in USER_SPEECH_CUES)


def _extract_user_spoken_text(current_user_text: str) -> str:
    value = str(current_user_text or '')
    if not value.strip():
        return ''
    parts = []
    for match in re.finditer(r'[“"]([^”"\n]{1,160})[”"]', value):
        parts.append(match.group(1))
    for match in re.finditer(r'(?:说|问|喊|答)[:：]\s*([^。！？!?\n]{1,160})', value):
        parts.append(match.group(1))
    return '\n'.join(parts)


def _reply_current_location(text: str) -> str:
    body = str(text or '')
    match = re.search(r'【\s*当前地点\s*[:：]\s*([^】]+?)\s*】', body)
    if match:
        return match.group(1).strip()
    match = re.search(r'【\s*当前时间\s*[:：][^】]*】\s*【\s*当前地点\s*[:：]\s*([^】]+?)\s*】', body)
    if match:
        return match.group(1).strip()
    return ''


def _scene_location_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for raw in re.split(r'[\s，,、/|｜;；:：()（）\[\]【】]+', str(text or '')):
        value = raw.strip(' -—._\t\r\n')
        if len(value) < 2 or value in SCENE_LOCATION_STOP_TOKENS:
            continue
        if re.fullmatch(r'[\u4e00-\u9fff]+', value):
            tokens.add(value)
            if len(value) >= 3:
                for size in (2, 3, 4):
                    for idx in range(0, max(0, len(value) - size + 1)):
                        piece = value[idx:idx + size]
                        if piece not in SCENE_LOCATION_STOP_TOKENS:
                            tokens.add(piece)
        elif len(value) >= 3:
            tokens.add(value)
    return tokens


def _scene_location_supported(location: str, grounding_text: str, current_user_text: str) -> bool:
    source = _normal_text(str(grounding_text or '') + '\n' + str(current_user_text or ''))
    if not source:
        return False
    tokens = _scene_location_tokens(location)
    if not tokens:
        return True
    return any(_normal_text(token) in source for token in tokens if len(_normal_text(token)) >= 2)


def _unsupported_scene_shift_reason(reply: str, grounding_text: str, user_text: str = '') -> str:
    """Reject narrator jumps to an unsupported explicit current location.

    This intentionally only handles explicit current-location headers. It is a
    narrow guard against model-side scene bleed while leaving ordinary movement
    and low-key spatial progression to the normal storyteller.
    """
    location = _reply_current_location(reply)
    if not location:
        return ''
    current_user_text = _extract_current_user_text(user_text)
    if _scene_location_supported(location, grounding_text, current_user_text):
        return ''
    if _user_allows_scene_shift(current_user_text):
        return ''
    return 'unsupported_scene_shift'


def _unsupported_unspoken_user_question_reason(reply: str, user_text: str = '') -> str:
    current_user_text = _extract_current_user_text(user_text)
    if _user_has_spoken_text(current_user_text):
        return ''
    if not any(cue in current_user_text for cue in ('？', '?', '为什么', '是什么', '怎么', '呢')):
        return ''
    body = str(reply or '')
    if any(re.search(pattern, body) for pattern in NPC_HEARD_UNSPOKEN_PATTERNS):
        return 'npc_heard_unspoken_user_question'
    return ''


def _extract_onstage_guard_knowledge(system_prompt: str) -> dict[str, str]:
    body = str(system_prompt or '')
    match = re.search(r'(?s)【当前在场 NPC 知情核对】\n(.*?)(?:\n\n【|\Z)', body)
    if not match:
        return {}
    out: dict[str, str] = {}
    for line in match.group(1).splitlines():
        item = line.strip()
        if not item.startswith('- ') or '：已知=' not in item:
            continue
        name, rest = item[2:].split('：已知=', 1)
        known = rest.split('；', 1)[0].strip()
        if name.strip():
            out[name.strip()] = known
    return out


def _marker_supported_for_npc(marker: str, known_text: str, spoken_user_text: str) -> bool:
    if marker and marker in str(known_text or ''):
        return True
    if marker in {'你昨晚', '你昨夜', '昨晚真去', '昨夜真去'}:
        return False
    if marker and marker in str(spoken_user_text or ''):
        return True
    if marker == '感知到什么' and '感知' in str(spoken_user_text or ''):
        return True
    return False


def _unsupported_npc_private_knowledge_reason(reply: str, system_prompt: str, user_text: str = '') -> str:
    # Memory V3 / P2.5 说明：
    # 旧版本依赖【当前在场 NPC 知情核对】区块做硬性正则关键词拦截。该旧区块在 V3 中已移除，
    # 改由【知情边界】白名单规则与当前状态中的 secrets 约束模型输出，故本旧校验已停用，直接返回空串。
    return ''


def _looks_like_conjectural_prior_query(text: str) -> bool:
    value = str(text or '')
    if not value.strip():
        return False
    return '?' in value or '？' in value or any(cue in value for cue in CONJECTURE_CUES)


def _supported_by_grounding(clean: str, source: str) -> bool:
    if not clean:
        return True
    if clean in source:
        return True
    claim_clause = re.split(r'[，,](?:可|但|却|只是|不过)', clean, maxsplit=1)[0]
    return bool(claim_clause and claim_clause in source)


def _quoted_content_supported_by_user(sentence: str, current_user_text: str) -> bool:
    user_source = _normal_text(current_user_text)
    if not user_source:
        return False
    text = str(sentence or '')
    candidates = re.findall(r'[“"]([^”"]{2,80})[”"]', text)
    candidates.extend(re.findall(r'[：:“"]([^”"。！？!?]{2,80})', text))
    for match in candidates:
        if _normal_text(match) in user_source:
            return True
    return False


def _unsupported_prior_event_assertion_reason(reply: str, grounding_text: str, user_text: str = '') -> str:
    """Reject invented prior event claims unless prompt text explicitly supports them."""
    body = str(reply or '')
    source = _normal_text(grounding_text)
    if not body.strip() or not source:
        return ''
    sentences = [item for item in re.split(r'(?<=[。！？!?])', body) if item.strip()]
    current_user_text = _extract_current_user_text(user_text)
    user_is_conjecture = _looks_like_conjectural_prior_query(current_user_text)
    user_tokens = _claim_tokens(current_user_text)
    support_source = source if user_is_conjecture else f'{source}{_normal_text(current_user_text)}'
    for sentence in sentences:
        clean = _normal_text(sentence)
        if not clean:
            continue
        if not any(marker in clean for marker in PRIOR_EVENT_TEMPORAL_MARKERS):
            continue
        if not any(marker in clean for marker in PRIOR_EVENT_ASSERTION_MARKERS):
            continue
        if _supported_by_grounding(clean, support_source):
            continue
        if not user_is_conjecture and _quoted_content_supported_by_user(sentence, current_user_text):
            continue
        return 'unsupported_prior_event_assertion'
    if user_is_conjecture and len(user_tokens) >= 2:
        windows = []
        for idx in range(len(sentences)):
            window = ''.join(sentences[idx:idx + 3]).strip()
            if window:
                windows.append(window)
        for window in windows:
            clean = _normal_text(window)
            if not clean or any(cue in clean for cue in UNCERTAINTY_CUES):
                continue
            if not any(marker in clean for marker in PRIOR_EVENT_TEMPORAL_MARKERS):
                continue
            if not any(marker in clean for marker in PRIOR_EVENT_ASSERTION_MARKERS):
                continue
            shared = _claim_tokens(window) & user_tokens
            if len(shared) < 2:
                continue
            if _supported_by_grounding(clean, source):
                continue
            if len(clean) < 12:
                continue
            return 'unsupported_conjecture_to_history_assertion'
    return ''


def _narrator_grounding_retry_prompt(system_prompt: str, rejected_reply: str, *, attempt_count: int) -> str:
    excerpt = _trim_trace_text(str(rejected_reply or ''), 900)
    severity = '第二次仍然' if attempt_count >= 2 else '上一次'
    return (
        system_prompt
        + '\n\n【上次回复已被系统拒绝：无证据既往事件断言】\n'
        + f'{severity}把多个旧事实拼成了没有证据的“昨天/之前已经做过某事”。现在必须重写本轮，不要延续上次文本。\n'
        + '严禁把用户的提问、猜测、类比、求证或人物推理改写成已完成旧事实；除非【历史原文证据包】或最近完整上下文明确支持同一人物-地点-动作链。\n'
        + '如果只能看到分散线索，就必须保留不确定性，写成角色正在怀疑、需要查证、只能暂时这么推测；不得补出具体旧场面、共同参与者、旧地点或已完成动作。\n'
        + f'被拒绝片段摘录（不要承接其中无证据断言）：\n{excerpt}\n'
    )


def _narrator_scene_drift_retry_prompt(system_prompt: str, rejected_reply: str, *, attempt_count: int) -> str:
    excerpt = _trim_trace_text(str(rejected_reply or ''), 900)
    severity = '第二次仍然' if attempt_count >= 2 else '上一次'
    return (
        system_prompt
        + '\n\n【上次回复已被系统拒绝：场景漂移】\n'
        + f'{severity}无依据改写了当前时间、地点、在场人物或主事件。现在必须重写本轮，不要延续上次文本。\n'
        + '必须承接【最近完整上下文】和【当前用户输入】里的当前场景；除非用户本轮明确移动、回忆、入梦、被带走或最近正文已经给出可见过渡，否则不得切换到新地点、新时段或新事件。\n'
        + '如果需要推进，只能让当前场景内的 NPC、物件、环境或风险产生可见反应；不要凭空跳到旧素材、远处地点、回忆片段或无因果的新镜头。\n'
        + f'被拒绝片段摘录（不要承接其中场景）：\n{excerpt}\n'
    )


def _narrator_unspoken_question_retry_prompt(system_prompt: str, rejected_reply: str, *, attempt_count: int) -> str:
    excerpt = _trim_trace_text(str(rejected_reply or ''), 900)
    severity = '第二次仍然' if attempt_count >= 2 else '上一次'
    return (
        system_prompt
        + '\n\n【上次回复已被系统拒绝：把内心疑问当成对白】\n'
        + f'{severity}让 NPC 听见或回答了用户/主角未说出口的叙述性问题。现在必须重写本轮，不要延续上次文本。\n'
        + '如果用户输入没有明确“说/问/喊/答：”或引号对白，NPC 不能听见、引用或回答其中的疑问；只能承接主角可观察的动作、神态、灵力变化、环境后果，或写主角自己继续判断。\n'
        + '可以让当前场景中的环境、物件、感知余波或已知线索回应这个内心疑问，但不能让离场 NPC 突然接话。\n'
        + f'被拒绝片段摘录（不要承接其中误听）：\n{excerpt}\n'
    )


def _narrator_private_knowledge_retry_prompt(system_prompt: str, rejected_reply: str, *, attempt_count: int) -> str:
    excerpt = _trim_trace_text(str(rejected_reply or ''), 900)
    severity = '第二次仍然' if attempt_count >= 2 else '上一次'
    return (
        system_prompt
        + '\n\n【上次回复已被系统拒绝：NPC 知道了私下信息】\n'
        + f'{severity}让当前在场 NPC 主动提及、追问或点破了主角私下探查/贴符/感知/复盘得到的信息，但知情边界没有证明该 NPC 已获知。现在必须重写本轮，不要延续上次文本。\n'
        + '旁白可以承接主角的私下经历；NPC 对白和主动行动只能基于亲眼所见、亲耳所闻、被明确告知或知情边界列明的信息。'
        + '如果本轮主角没有把私下发现说出口，NPC 只能回应可见动作、汤、脸色、离开意图、旧有禁林常识或自己的状态，不能问“你昨晚贴符/感知到什么”。\n'
        + f'被拒绝片段摘录（不要承接其中越界知情）：\n{excerpt}\n'
    )


def _call_narrator_with_retries(
    system_prompt: str,
    user_prompt: str,
    *,
    primary_max_attempts: int = 3,
    secondary_max_attempts: int = 1,
) -> tuple[str, dict, dict]:
    primary_cfg = resolve_provider_model('narrator')
    summarizer_cfg = resolve_provider_model('summarizer')
    model_plan = [
        ('primary', primary_cfg, primary_max_attempts),
        ('secondary', _secondary_narrator_model_cfg(primary_cfg, summarizer_cfg), secondary_max_attempts),
    ]
    attempts = []
    last_error = None
    attempt_count = 0
    current_system_prompt = system_prompt
    for role, model_cfg, role_budget in model_plan:
        role_attempt = 0
        while role_attempt < role_budget:
            role_attempt += 1
            attempt_count += 1
            attempt = {
                'role': role,
                'attempt': attempt_count,
                'model': _model_label(model_cfg),
            }
            try:
                reply, usage = call_model(model_cfg, current_system_prompt, user_prompt)
            except Exception as err:
                last_error = str(err)
                attempt['ok'] = False
                attempt['error'] = last_error
                attempts.append(attempt)
                continue
            finish_reason = usage.get('finish_reason') if isinstance(usage, dict) else None
            if not str(reply or '').strip():
                last_error = 'empty narrator reply'
                attempt['ok'] = False
                attempt['error'] = last_error
                attempt['finish_reason'] = finish_reason
                attempts.append(attempt)
                continue
            rejection_reason = (
                narrator_reply_rejection_reason(reply)
                or _unsupported_scene_shift_reason(reply, system_prompt, user_prompt)
                or _unsupported_unspoken_user_question_reason(reply, user_prompt)
                or _unsupported_npc_private_knowledge_reason(reply, system_prompt, user_prompt)
                or _unsupported_prior_event_assertion_reason(reply, system_prompt, user_prompt)
            )
            heuristic_incomplete = bool(rejection_reason) or looks_incomplete_reply(reply)
            if finish_reason in ('length', 'error') or heuristic_incomplete:
                last_error = 'incomplete narrator reply'
                attempt['ok'] = False
                attempt['error'] = last_error
                attempt['finish_reason'] = finish_reason or 'incomplete'
                attempt['incomplete_heuristic_rejected'] = bool(heuristic_incomplete)
                attempt['rejection_reason'] = rejection_reason or str(finish_reason or 'incomplete')
                attempt['reply_chars'] = len(str(reply or ''))
                attempt['reply_excerpt'] = _trim_trace_text(reply, 500)
                attempt['raw_reply'] = _trim_trace_text(reply, NARRATOR_FAILED_REPLY_TRACE_LIMIT)
                if rejection_reason == 'degenerated_style_template':
                    current_system_prompt = _narrator_style_retry_prompt(system_prompt, reply, attempt_count=attempt_count)
                    attempt['corrective_retry_prompt'] = 'style_template'
                elif rejection_reason == 'excessive_micro_detail_density':
                    current_system_prompt = _narrator_micro_detail_retry_prompt(system_prompt, reply, attempt_count=attempt_count)
                    attempt['corrective_retry_prompt'] = 'micro_detail_density'
                elif rejection_reason in {'unsupported_prior_event_assertion', 'unsupported_conjecture_to_history_assertion'}:
                    current_system_prompt = _narrator_grounding_retry_prompt(system_prompt, reply, attempt_count=attempt_count)
                    attempt['corrective_retry_prompt'] = 'grounding_prior_event'
                elif rejection_reason == 'unsupported_scene_shift':
                    current_system_prompt = _narrator_scene_drift_retry_prompt(system_prompt, reply, attempt_count=attempt_count)
                    attempt['corrective_retry_prompt'] = 'scene_drift'
                elif rejection_reason == 'npc_heard_unspoken_user_question':
                    current_system_prompt = _narrator_unspoken_question_retry_prompt(system_prompt, reply, attempt_count=attempt_count)
                    attempt['corrective_retry_prompt'] = 'unspoken_question'
                elif rejection_reason == 'npc_private_knowledge_leak':
                    current_system_prompt = _narrator_private_knowledge_retry_prompt(system_prompt, reply, attempt_count=attempt_count)
                    attempt['corrective_retry_prompt'] = 'private_knowledge'
                logger.warning(
                    'NARRATOR_INCOMPLETE_REJECTED attempt=%s role=%s model=%s finish_reason=%s heuristic=%s reason=%s reply_chars=%s reply_tail=%r',
                    attempt_count,
                    role,
                    attempt.get('model'),
                    finish_reason,
                    heuristic_incomplete,
                    attempt['rejection_reason'],
                    attempt['reply_chars'],
                    str(reply or '')[-500:],
                )
                attempts.append(attempt)
                continue
            attempt['ok'] = True
            attempt['finish_reason'] = finish_reason
            attempts.append(attempt)
            usage = dict(usage or {})
            usage['model_role'] = role
            usage['model'] = usage.get('model') or _model_label(model_cfg)
            trace = {
                'attempts': attempts,
                'provider_used': role,
                'model_used': _model_label(model_cfg),
                'fallback_to_secondary': role == 'secondary',
                'all_failed': False,
            }
            return reply, usage, trace
    trace = {
        'attempts': attempts,
        'provider_used': 'none',
        'model_used': None,
        'fallback_to_secondary': True,
        'all_failed': True,
        'last_error': last_error or 'narrator failed after retries',
    }
    usage = {
        'model': _model_label(primary_cfg),
        'input_tokens': 0,
        'output_tokens': 0,
        'finish_reason': 'error',
    }
    return '', usage, trace


def _keeper_fallback_bootstrapped(fragment_state: dict, skeleton_keeper_diagnostics: dict | None = None) -> bool:
    """Treat fragment/skeleton state as enough to leave bootstrap retry mode.

    A full keeper parse failure should not force every later turn back into full
    bootstrap mode; that also skips skeleton keeper and amplifies missing writes.
    """
    if isinstance(skeleton_keeper_diagnostics, dict) and not skeleton_keeper_diagnostics.get('fallback_used'):
        if skeleton_keeper_diagnostics.get('provider_used') in {'llm', 'skipped'}:
            return True
    if not isinstance(fragment_state, dict):
        return False
    usable_core = 0
    for field in ('time', 'location', 'main_event', 'immediate_goal'):
        value = str(fragment_state.get(field, '') or '').strip()
        if value and not value.startswith('待确认'):
            usable_core += 1
    if fragment_state.get('onstage_npcs'):
        usable_core += 1
    return usable_core >= 2


def _trace_context_excerpt(context: dict) -> dict:
    if not isinstance(context, dict):
        return {}
    scene = context.get('scene_facts', {}) if isinstance(context.get('scene_facts', {}), dict) else {}
    preset = context.get('active_preset', {}) if isinstance(context.get('active_preset', {}), dict) else {}
    return {
        'active_preset': preset.get('name'),
        'scene_facts': copy.deepcopy(scene),
        'context_audit': copy.deepcopy(context.get('context_audit', {})) if isinstance(context.get('context_audit', {}), dict) else {},
        'summary_text_present': bool(context.get('summary_text', '')),
        'persona_names': [item.get('name') for item in (context.get('persona', []) or []) if isinstance(item, dict)],
        'lorebook_npc_candidates': [
            {
                'name': item.get('name'),
                'title': item.get('title'),
                'summary': item.get('summary'),
                'priority': item.get('priority'),
                'source': item.get('source'),
            }
            for item in (context.get('lorebook_npc_candidates', []) or [])
            if isinstance(item, dict) and item.get('name')
        ],
        'system_npc_candidates': [
            {
                'name': item.get('name'),
                'title': item.get('title'),
                'summary': item.get('summary'),
                'priority': item.get('priority'),
                'source': item.get('source'),
            }
            for item in (context.get('system_npc_candidates', []) or [])
            if isinstance(item, dict) and item.get('name')
        ],
        'continuity_candidates': [
            {
                'name': item.get('name'),
                'title': item.get('title'),
                'summary': item.get('summary'),
                'priority': item.get('priority'),
                'source': item.get('source'),
            }
            for item in (context.get('continuity_candidates', []) or [])
            if isinstance(item, dict) and item.get('name')
        ],
        'lorebook_injection': copy.deepcopy(context.get('lorebook_injection', {})) if isinstance(context.get('lorebook_injection', {}), dict) else {},
        'recent_history_count': len(context.get('recent_history', []) or []),
    }


def _safe_count(value) -> int:
    return len(value) if isinstance(value, list) else 0


def _compact_selector_audit(selector: dict) -> dict:
    if not isinstance(selector, dict):
        return {}
    raw_profile_load = selector.get('npc_profile_load')
    profile_load: dict = raw_profile_load if isinstance(raw_profile_load, dict) else {}
    return {
        'selector_version': selector.get('selector_version'),
        'inject_lorebook_text': bool(selector.get('inject_lorebook_text')),
        'inject_npc_candidates': bool(selector.get('inject_npc_candidates')),
        'inject_summary': bool(selector.get('inject_summary')),
        'event_hit_count': _safe_count(selector.get('event_hits')),
        'summary_chunk_hit_count': _safe_count(selector.get('summary_chunk_hits')),
        'npc_profile_target_count': _safe_count(selector.get('npc_profile_targets')),
        'npc_roster_count': _safe_count(selector.get('npc_roster')),
        'npc_profile_load_reason': profile_load.get('reason'),
        'npc_profile_missing_names': [str(name) for name in (profile_load.get('missing') or [])[:8]],
        'npc_profile_loaded_names': [str(name) for name in (profile_load.get('loaded') or [])[:8]],
        'event_hit_ids': [str(item.get('event_id', '') or '') for item in (selector.get('event_hits') or []) if isinstance(item, dict) and item.get('event_id')][:8],
        'summary_chunk_ids': [str(item.get('chunk_id', '') or '') for item in (selector.get('summary_chunk_hits') or []) if isinstance(item, dict) and item.get('chunk_id')][:8],
    }


def _compact_lorebook_audit(lorebook_injection: dict) -> dict:
    if not isinstance(lorebook_injection, dict):
        return {}
    items = lorebook_injection.get('items', []) if isinstance(lorebook_injection.get('items', []), list) else []
    return {
        'item_count': len(items),
        'total_chars': lorebook_injection.get('total_chars', 0),
        'selected_summary_chars': lorebook_injection.get('selected_summary_chars', lorebook_injection.get('total_chars', 0)),
        'source_hit_chars': lorebook_injection.get('source_hit_chars', 0),
        'index_hit_chars': lorebook_injection.get('index_hit_chars', 0),
        'foundation_chars': lorebook_injection.get('foundation_chars', 0),
        'effective_total_chars': lorebook_injection.get('effective_total_chars', lorebook_injection.get('total_chars', 0)),
        'mode': lorebook_injection.get('mode'),
        'item_ids': [str(item.get('id', item.get('title', '')) or '') for item in items if isinstance(item, dict)][:8],
        'foundation_count': _safe_count((lorebook_injection.get('foundation') or {}).get('items') if isinstance(lorebook_injection.get('foundation'), dict) else []),
    }


def _build_turn_audit(context: dict, *, turn_id: str, prompt_stats: list[dict], force_full_keeper: bool = False, force_full_keeper_reason: str = '', state_keeper_diagnostics: dict | None = None) -> dict:
    selector = context.get('context_audit', {}) if isinstance(context, dict) else {}
    lorebook_injection = context.get('lorebook_injection', {}) if isinstance(context, dict) else {}
    return {
        'version': 1,
        'turn_id': turn_id,
        'selector': _compact_selector_audit(selector),
        'lorebook_injection': _compact_lorebook_audit(lorebook_injection),
        'narrator_injection': {
            'prompt_block_stats': copy.deepcopy(prompt_stats),
            'lorebook_text_injected': bool((context or {}).get('lorebook_text', '')),
            'system_npc_candidate_count': _safe_count((context or {}).get('system_npc_candidates')),
            'lorebook_npc_candidate_count': _safe_count((context or {}).get('lorebook_npc_candidates')),
            'npc_profile_count': _safe_count((context or {}).get('npc_profiles')),
            'selected_summary_chunk_count': _safe_count((context or {}).get('selected_summary_chunks')),
            'event_summary_count': _safe_count((context or {}).get('event_summaries')),
        },
        'keeper': {
            'force_full_keeper': bool(force_full_keeper),
            'force_full_keeper_reason': force_full_keeper_reason,
            'provider_used': (state_keeper_diagnostics or {}).get('provider_used') if isinstance(state_keeper_diagnostics, dict) else None,
        },
    }


def _is_object_heavy_turn(user_text: str, reply: str, state: dict, state_fragment: dict | None = None) -> bool:
    combined = f'{user_text}\n{reply}'
    if state_fragment:
        combined += '\n' + str(state_fragment.get('main_event', '') or '')
        combined += '\n' + ' '.join(str(item.get('text', '') if isinstance(item, dict) else item) for item in (state_fragment.get('carryover_signals', []) or []))
    if not any(term in combined for term in OBJECT_TRANSFER_TERMS):
        return False
    labels = []
    for item in (state.get('tracked_objects', []) or []):
        if not isinstance(item, dict):
            continue
        label = str(item.get('label', '') or '').strip()
        if label:
            labels.append(label)
        for alias in (item.get('aliases', []) or []):
            a = str(alias or '').strip()
            if a:
                labels.append(a)
    if labels and any(label in combined for label in labels):
        return True
    return False


def _merge_protagonist_knowledge_delta(state: dict, learned_items: list[str]) -> dict:
    cleaned = []
    for item in learned_items:
        text = str(item or '').strip().rstrip('。')
        if text and text not in cleaned:
            cleaned.append(text)
    if not cleaned:
        return state
    next_state = copy.deepcopy(state or {})
    scope = next_state.get('knowledge_scope', {}) if isinstance(next_state.get('knowledge_scope', {}), dict) else {}
    protagonist = scope.get('protagonist', {}) if isinstance(scope.get('protagonist', {}), dict) else {}
    learned = [str(item).strip().rstrip('。') for item in (protagonist.get('learned', []) or []) if str(item).strip()]
    for item in cleaned:
        if item not in learned:
            learned.append(item)
    if learned:
        scope['protagonist'] = {'learned': learned[-10:]}
        next_state['knowledge_scope'] = scope
    return next_state


def _add_lightweight_knowledge_delta(state: dict, narrator_reply: str) -> dict:
    if not isinstance(state, dict):
        return state
    reply = str(narrator_reply or '')
    object_labels = {
        str(item.get('object_id', '') or ''): str(item.get('label', '') or '').strip()
        for item in (state.get('tracked_objects', []) or [])
        if isinstance(item, dict) and str(item.get('object_id', '') or '').strip() and str(item.get('label', '') or '').strip()
    }
    learned: list[str] = []
    for item in state.get('possession_state', []) or []:
        if not isinstance(item, dict):
            continue
        object_id = str(item.get('object_id', '') or '').strip()
        label = object_labels.get(object_id, '')
        holder = str(item.get('holder', '') or '').strip()
        status = str(item.get('status', '') or '').strip()
        if not label or not holder or label not in reply:
            continue
        if status:
            learned.append(f'{label}由{holder}持有，状态为{status}')
        else:
            learned.append(f'{label}由{holder}持有')
    if not learned:
        return state
    records = list(state.get('knowledge_records', []) or [])
    existing_texts = {r.get('text', '') for r in records if isinstance(r, dict)}
    for text in learned[:3]:
        if text not in existing_texts:
            records.append({'holder_actor_id': 'protagonist', 'text': text, 'source_turn': 0})
            existing_texts.add(text)
    state['knowledge_records'] = records[-80:]
    return state


def _store_turn_audit(meta: dict, audit: dict) -> None:
    if not isinstance(audit, dict) or not audit:
        return
    meta['last_turn_audit'] = audit
    audits = meta.get('turn_audits', [])
    if not isinstance(audits, list):
        audits = []
    audits.append(audit)
    meta['turn_audits'] = audits[-20:]


def _build_turn_trace_base(session_id: str, turn_id: str, *, ts: int, client_turn_id: str, text: str, request_meta: dict, prev_state: dict, meta: dict) -> dict:
    return {
        'trace_version': 1,
        'session_id': session_id,
        'turn_id': turn_id,
        'ts': ts,
        'client_turn_id': client_turn_id,
        'request': {
            'text': text,
            'meta': copy.deepcopy(request_meta),
        },
        'pre_turn': {
            'last_turn_id': meta.get('last_turn_id', 0),
            'state': copy.deepcopy(prev_state),
            'state_snapshot': build_state_snapshot(prev_state),
            'summary_text': load_summary(session_id),
            'canon_text': load_canon(session_id),
            'history_items': load_history(session_id),
            'persona_layers': load_session_persona_layers(session_id),
            'continuity_hints': load_continuity_hints(session_id),
            'history_count': len(load_history(session_id)),
        },
    }


def _save_turn_trace_safe(session_id: str, turn_id: str, trace: dict) -> None:
    try:
        save_turn_trace(session_id, turn_id, trace)
    except Exception as exc:
        logger.warning('Failed to save turn trace for session=%s turn=%s: %s', session_id, turn_id, exc)


def _factlog_write_important_enabled() -> bool:
    """Write-side dual-track cutover for important_npcs. Default off: shadow-only."""
    return os.environ.get('THREADLOOM_FACTLOG_WRITE_IMPORTANT', '0') == '1'


def _load_factlog_view(session_id: str) -> dict | None:
    """Load the fact-log projection (merged cast / locked persona / knowledge
    boundary) for the narrator prompt. Flag-gated + guarded: returns None when
    disabled or on any error, so the turn falls back to legacy actor/knowledge
    rendering. Reads the log as of the previous turn (this turn isn't committed yet)."""
    if os.environ.get('THREADLOOM_FACTLOG_NARRATOR', '1') == '0':
        return None
    try:
        memory_dir = session_paths(session_id)['memory_dir']
        log = FactLog.load(memory_dir)
        if not log.facts:
            return None
        return log.project()
    except Exception as err:  # narrator must never break on a fact-log issue
        logger.warning('FACTLOG_VIEW_FAILED session=%s err=%s', session_id, err)
        return None


RETRIEVE_HIT_LIMIT = 6
RETRIEVE_HIT_CHARS = 900
RETRIEVE_NEAR_WINDOW_TURNS = 3


def _retrieve_shadow_enabled() -> bool:
    """Shadow track: ON by default. It only writes diagnostics, and the whole point
    of the dual track is to accumulate real-play evidence for / against the new
    recall before it can touch a prompt."""
    return os.environ.get('THREADLOOM_RETRIEVE_SHADOW', '1') == '1'


def _retrieve_inject_enabled() -> bool:
    """Injection track: OFF until the recall benchmark shows fact-log retrieve()
    beats the lexical selector baseline on real sessions (doc/ROADMAP.md P1)."""
    return os.environ.get('THREADLOOM_RETRIEVE_V2', '0') == '1'


def _build_retrieve_shadow_record(
    turn_id: str,
    user_text: str,
    hits: list,
    context: dict,
    *,
    fact_count: int,
    latest_turn: int,
    injected: bool,
) -> dict:
    """One comparable line per turn: what retrieve() would recall vs what the live
    lexical selector actually recalled. `beyond_window` is the number that matters —
    hits older than the near window are the long tail the near window cannot supply,
    i.e. the only place this can add value."""
    audit = context.get('context_audit') if isinstance(context.get('context_audit'), dict) else {}
    hits = [h for h in (hits or []) if isinstance(h, dict)]
    lane_counts: dict[str, int] = {}
    for hit in hits:
        for lane in (hit.get('lanes') or {}):
            lane_counts[lane] = lane_counts.get(lane, 0) + 1
    window_start = latest_turn - max(0, RETRIEVE_NEAR_WINDOW_TURNS - 1)
    return {
        'turn_id': turn_id,
        'query': str(user_text or '')[:200],
        'facts': int(fact_count),
        'latest_turn': int(latest_turn),
        'hits': [{
            'fact_id': hit.get('fact_id'),
            'turn': hit.get('turn'),
            'predicate': hit.get('predicate'),
            'lanes': hit.get('lanes'),
            'score': hit.get('score'),
            'text': str(hit.get('text', '') or '')[:120],
        } for hit in hits],
        'lane_counts': lane_counts,
        'beyond_window': [hit.get('fact_id') for hit in hits
                          if int(hit.get('turn', 0) or 0) < window_start],
        'selector_event_hits': [str(h.get('event_id', '') or '') for h in ((audit or {}).get('event_hits') or [])
                                if isinstance(h, dict)],
        'selector_summary_chunk_hits': [str(h.get('chunk_id', '') or '') for h in ((audit or {}).get('summary_chunk_hits') or [])
                                        if isinstance(h, dict)],
        'injected': bool(injected),
    }


def _factlog_recall(session_id: str, turn_id: str, user_text: str, context: dict) -> list | None:
    """Long-tail recall for this turn's input. Computed whenever either track is on
    (a BM25 fold over ~100 facts is sub-millisecond), shadow-logged for comparison,
    and returned for prompt injection only when THREADLOOM_RETRIEVE_V2=1. Fully
    guarded: recall must never break a turn."""
    if not (_retrieve_shadow_enabled() or _retrieve_inject_enabled()):
        return None
    try:
        paths = session_paths(session_id)
        log = FactLog.load(paths['memory_dir'])
        if not log.facts:
            return None
        hits = log.retrieve(user_text, limit=RETRIEVE_HIT_LIMIT, max_chars=RETRIEVE_HIT_CHARS)
        injected = _retrieve_inject_enabled()
        if _retrieve_shadow_enabled():
            record = _build_retrieve_shadow_record(
                turn_id, user_text, hits, context,
                fact_count=len(log.facts),
                latest_turn=max(int(f.get('turn', 0) or 0) for f in log.facts),
                injected=injected,
            )
            diag_dir = paths['session_dir'] / 'diagnostics'
            diag_dir.mkdir(parents=True, exist_ok=True)
            with open(diag_dir / 'retrieve_shadow.jsonl', 'a', encoding='utf-8') as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + '\n')
        return hits if injected else None
    except Exception as err:  # recall is an optimisation; a turn must survive its failure
        logger.warning('FACTLOG_RECALL_FAILED session=%s err=%s', session_id, err)
        return None


def _apply_important_npc_trackers(state: dict, session_id: str, context: dict) -> dict:
    """Legacy important roster writers. Skipped when fact-log owns important_npcs."""
    if _factlog_write_important_enabled():
        return state
    state = update_important_npcs(state, load_history(session_id), context.get('continuity_candidates', []))
    state = resolve_important_npc_continuity(state)
    return state


def _consolidate_factlog_personas(session_id: str) -> None:
    """On consolidation turns, distill a stable personality (one LLM call each) for
    emergent NPCs that have screen time but no persona yet — each NPC at most once
    (persona is locked after). Off the hot path, flag-gated, fully guarded. Persona
    here is disposition only; attitude toward the protagonist stays dynamic elsewhere."""
    if os.environ.get('THREADLOOM_FACTLOG_NARRATOR', '1') == '0':
        return
    try:
        memory_dir = session_paths(session_id)['memory_dir']
        log = FactLog.load(memory_dir)
        candidates = log.personaless_active(min_turns=3)
        if not candidates:
            return
        changed = False
        for eid in candidates:
            ent = log.resolver.entities.get(eid)
            if ent is None:
                continue
            persona = distill_persona(ent.canonical, log.entity_observations(eid))
            if persona:
                log.resolver.set_persona(eid, persona)
                changed = True
        if changed:
            log.save(memory_dir)
            logger.info('FACTLOG_PERSONA_DISTILLED session=%s candidates=%s', session_id, len(candidates))
    except Exception as err:  # persona distillation must never block the turn
        logger.warning('FACTLOG_PERSONA_DISTILL_FAILED session=%s err=%s', session_id, err)


def _append_factlog_shadow_record(
    paths: dict,
    turn_id: str,
    turn_number: int,
    log: FactLog,
    view: dict,
    state: dict,
    *,
    wrote_important: bool = False,
) -> None:
    proj_on = set(view.get('onstage_npcs') or [])
    live_on = {n for n in (state.get('onstage_npcs', []) or []) if isinstance(n, str)}
    proj_imp = {n.get('primary_label', '') for n in (view.get('important_npcs') or []) if isinstance(n, dict)}
    live_imp = {x.get('primary_label', '') for x in (state.get('important_npcs', []) or []) if isinstance(x, dict)}
    record = {
        'turn_id': turn_id,
        'turn': int(turn_number),
        'facts': len(log.facts),
        'entities': len(log.resolver.entities),
        'onstage_match': proj_on == live_on,
        'onstage_only_proj': sorted(proj_on - live_on),
        'onstage_only_live': sorted(live_on - proj_on),
        'important_overlap': len(proj_imp & live_imp),
        'important_only_proj': sorted(x for x in (proj_imp - live_imp) if x),
        'important_only_live': sorted(x for x in (live_imp - proj_imp) if x),
        'proj_distinct_events': len(set((view.get('entity_last_event') or {}).values())),
        'live_distinct_events': len({str(x.get('last_main_event', '')) for x in (state.get('important_npcs', []) or []) if isinstance(x, dict)}),
        'wrote_important': bool(wrote_important),
    }
    diag_dir = paths['session_dir'] / 'diagnostics'
    diag_dir.mkdir(parents=True, exist_ok=True)
    with open(diag_dir / 'factlog_shadow.jsonl', 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + '\n')


def _commit_fact_log_turn(
    session_id: str,
    turn_id: str,
    turn_number: int,
    prev_state: dict,
    state: dict,
    *,
    write_important: bool = False,
) -> dict:
    """Commit this turn into the fact-log and optionally own important_npcs.

    Always appends diagnostics. When write_important is True, merges the
    projected roster into state (schema-preserving) before the caller save_state.
    Fully guarded — must never break a turn; write failures keep the prior roster.
    """
    if not isinstance(state, dict):
        return state
    try:
        paths = session_paths(session_id)
        memory_dir = paths['memory_dir']
        log = FactLog.load(memory_dir)
        if not log.facts and isinstance(prev_state, dict) and prev_state.get('important_npcs'):
            log.seed_from_state(prev_state, as_of_turn=max(1, int(turn_number) - 1))
        log.commit_turn(state, int(turn_number))
        log.save(memory_dir)
        view = log.project()

        next_state = state
        wrote = False
        if write_important:
            try:
                merged = merge_projected_important_npcs(
                    state.get('important_npcs'),
                    view.get('important_npcs'),
                    entity_aliases=view.get('entity_aliases'),
                )
                next_state = dict(state)
                next_state['important_npcs'] = merged
                wrote = True
            except Exception as err:
                logger.warning(
                    'FACTLOG_WRITE_IMPORTANT_FAILED turn=%s err=%s; keeping prior important_npcs',
                    turn_id, err,
                )
                next_state = state
                wrote = False

        # Diff vs pre-merge state so shadow still shows proj vs live divergence
        # when write_important is on (useful until default-on).
        _append_factlog_shadow_record(
            paths, turn_id, turn_number, log, view, state, wrote_important=wrote,
        )
        return next_state
    except Exception as err:
        logger.warning('FACTLOG_COMMIT_FAILED turn=%s err=%s', turn_id, err)
        return state


def _shadow_commit_fact_log(session_id: str, turn_id: str, turn_number: int, prev_state: dict, state: dict) -> None:
    """Shadow-only V2 fact-log write (flag WRITE_IMPORTANT off path)."""
    _commit_fact_log_turn(
        session_id, turn_id, turn_number, prev_state, state, write_important=False,
    )


def update_stub_state(state: dict, text: str, context: dict) -> dict:
    next_state = dict(state or {})
    if not next_state:
        next_state = seed_default_state('unknown')

    scene = context.get('scene_facts', {})
    next_state['time'] = scene.get('time') or next_state.get('time') or '待确认'
    next_state['location'] = scene.get('location') or next_state.get('location') or '待确认'
    next_state['main_event'] = scene.get('main_event') or '处理当前用户输入并等待 runtime 主链接管。'
    next_state['scene_entities'] = scene.get('scene_entities', [])
    next_state['onstage_npcs'] = scene.get('onstage_npcs', [])
    next_state['relevant_npcs'] = scene.get('relevant_npcs', [])
    next_state['immediate_goal'] = (scene.get('immediate_goal') or ['先跑通最小消息链路。'])[0]
    next_state['immediate_risks'] = scene.get('immediate_risks', ['尚未接入真正 narrator/arbiter/state 更新逻辑。'])
    next_state['carryover_clues'] = scene.get('carryover_clues', [])

    next_state['last_user_input'] = text
    return next_state


def validate_message_payload(payload: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    raw_session_id = str(payload.get('session_id', '') or '').strip()
    text = str(payload.get('text', '') or '').strip()
    client_turn_id = str(payload.get('client_turn_id', '') or '').strip()
    meta = payload.get('meta', {}) or {}

    if not raw_session_id:
        return False, {'error': {'code': 'INVALID_INPUT', 'message': 'session_id is required'}}
    try:
        session_id = normalize_session_id(raw_session_id)
    except ValueError as err:
        return False, {'error': {'code': 'INVALID_INPUT', 'message': str(err)}}
    if not text:
        return False, {'error': {'code': 'INVALID_INPUT', 'message': 'text is required'}}

    return True, {
        'session_id': session_id,
        'text': text,
        'client_turn_id': client_turn_id,
        'meta': meta,
    }


def _finalize_opening_choice(choice, *, session_id, turn_id, ts, client_turn_id, debug_enabled, meta, turn_trace, finalize_response, append_turn_history):
    """Handle an opening-choice turn end-to-end: bootstrap state from the chosen
    opening, run narrator, commit history/state/meta, enqueue the V3 summary job, and
    build the response + turn trace. Extracted (dedented) from the nested closure
    in handle_message; the handle_message-local helpers finalize_response /
    append_turn_history and the per-turn locals are passed in explicitly. Covered
    by tests/test_handle_message_paths.py."""
    state = initialize_opening_choice_state(session_id, choice, persist=False)
    opening_prompt = build_opening_choice_reply(choice)
    context = build_runtime_context(session_id, user_text=opening_prompt)
    mem_ctx = context.get('memory_context') or {}
    if isinstance(mem_ctx.get('injection_trace'), list):
        turn_trace['injection_trace'] = mem_ctx['injection_trace']
        turn_trace['skipped_counts'] = mem_ctx.get('skipped_counts', {})
    scene = context.get('scene_facts', {})
    arbiter = run_arbiter(opening_prompt, scene)
    arbiter_result = arbiter.get('results', []) if arbiter.get('arbiter_needed') else None
    context['world_skeleton'] = world_skeleton_for_scene(context.get('scene_facts', {}))
    system_prompt, user_prompt = build_narrator_input(context, opening_prompt, arbiter_result=arbiter_result)
    reply, usage, narrator_retry_trace = _call_narrator_with_retries(system_prompt, user_prompt)
    _message_stage('narrator_complete', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)
    model_error = narrator_retry_trace.get('last_error') if narrator_retry_trace.get('all_failed') else None
    if narrator_retry_trace.get('all_failed'):
        response = {
            'session_id': session_id,
            'turn_id': turn_id,
            'reply': '',
            'usage': usage,
            'narrator_retry': narrator_retry_trace,
            'state_snapshot': build_state_snapshot(state),
            'web': web_runtime_settings(),
            'error': {'code': 'NARRATOR_UNAVAILABLE', 'message': '正文生成不完整，已重试 3 次，未提交本轮'},
        }
        trace = copy.deepcopy(turn_trace)
        trace['mode'] = 'opening-choice-narrator-failed'
        trace['opening'] = {
            'choice': choice,
            'opening_prompt': opening_prompt,
        }
        trace['runtime'] = {
            'context': _trace_context_excerpt(context),
            'arbiter': copy.deepcopy(arbiter),
            'narrator': {
                'system_prompt': _trim_trace_text(_redact_trace_prompt(system_prompt)),
                'user_prompt': _trim_trace_text(user_prompt),
                'prompt_block_stats': copy.deepcopy(prompt_block_stats(system_prompt)),
                'lorebook_injection': copy.deepcopy(context.get('lorebook_injection', {})) if isinstance(context.get('lorebook_injection', {}), dict) else {},
                'reply': '',
                'usage': copy.deepcopy(usage),
                'model_error': model_error,
                'retry_trace': copy.deepcopy(narrator_retry_trace),
            },
        }
        trace['post_turn'] = {
            'state': copy.deepcopy(state),
            'state_snapshot': build_state_snapshot(state),
            'not_committed': True,
        }
        return finalize_response(response, trace=trace)
    # 开局轮按 V3 流程提交：开局标记写入新格式 state.json，小结与 state 由后台生成。
    state['opening_resolved'] = True
    state['opening_started'] = True
    append_turn_history(assistant_item={'ts': ts + 1, 'role': 'assistant', 'content': reply})
    _message_stage('history_committed', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)
    save_simple_state(session_id, state)
    opening_turn_num = max(1, int(meta.get('last_turn_id', 0) or 0) + 1)
    upsert_turn_summary(session_id, {
        'turn': opening_turn_num,
        'turn_id': turn_id,
        'reply_hash': hashlib.sha1(reply.encode('utf-8')).hexdigest(),
        'status': 'pending',
        'summary': '',
        'state_after': load_simple_state(session_id),
        'edited': False,
        'error': '',
        'model': '',
        'updated_at': int(time.time() * 1000),
    })
    enqueue_after_turn(session_id, opening_turn_num, arbiter_result=arbiter_result)
    _message_stage('state_saved', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)

    response = {
        'session_id': session_id,
        'turn_id': turn_id,
        'reply': reply,
        'usage': usage,
        'narrator_retry': narrator_retry_trace,
        'state_snapshot': build_state_snapshot(state),
        'web': web_runtime_settings(),
    }
    if debug_enabled:
        response['debug'] = {
            'scene_mode': 'opening-choice',
            'arbiter_used': bool(arbiter.get('arbiter_needed')),
            'arbiter_event_count': len(arbiter.get('results', [])),
            'active_persona': [],
            'loaded_preset': context.get('active_preset', {}).get('name', 'unknown'),
            'loaded_onstage': state.get('onstage_npcs', []),
            'model_error': model_error,
            'narrator_retry': copy.deepcopy(narrator_retry_trace),
        }
    meta['last_turn_id'] += 1
    _cache_processed_turn(session_id, meta, client_turn_id, response)
    _message_stage('idempotency_cached', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)
    trace = copy.deepcopy(turn_trace)
    trace['mode'] = 'opening-choice'
    trace['opening'] = {
        'choice': choice,
        'opening_prompt': opening_prompt,
    }
    trace['runtime'] = {
        'context': _trace_context_excerpt(context),
        'arbiter': copy.deepcopy(arbiter),
        'narrator': {
            'system_prompt': _trim_trace_text(_redact_trace_prompt(system_prompt)),
            'user_prompt': _trim_trace_text(user_prompt),
            'prompt_block_stats': copy.deepcopy(prompt_block_stats(system_prompt)),
            'lorebook_injection': copy.deepcopy(context.get('lorebook_injection', {})) if isinstance(context.get('lorebook_injection', {}), dict) else {},
            'reply': reply,
            'usage': copy.deepcopy(usage),
            'model_error': model_error,
            'retry_trace': copy.deepcopy(narrator_retry_trace),
        },
    }
    trace['post_turn'] = {
        'state': copy.deepcopy(state),
        'state_snapshot': build_state_snapshot(state),
    }
    _message_stage('response_ready', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)
    return finalize_response(response, trace=trace)


def _simple_opening_response(reply, *, usage_model, scene_mode, session_id, turn_id, ts, meta, client_turn_id, debug_enabled, state, turn_trace, finalize_response, append_turn_history):
    """Commit a no-narrator opening/guard turn (opening-menu guard, already-started
    guard, opening-command). These three paths share an identical commit tail;
    only the reply text, usage model label, and scene/trace mode differ. Extracted
    from handle_message; covered by tests/test_handle_message_paths.py."""
    append_turn_history(assistant_item={'ts': ts + 1, 'role': 'assistant', 'content': reply})
    response = {
        'session_id': session_id,
        'turn_id': turn_id,
        'reply': reply,
        'usage': {'model': usage_model, 'input_tokens': 0, 'output_tokens': 0},
        'state_snapshot': build_state_snapshot(state),
        'web': web_runtime_settings(),
    }
    if debug_enabled:
        response['debug'] = {
            'scene_mode': scene_mode,
            'arbiter_used': False,
            'arbiter_event_count': 0,
            'active_persona': [],
            'loaded_preset': 'world-sim-balanced',
            'loaded_onstage': [],
            'model_error': None,
        }
    meta['last_turn_id'] += 1
    _cache_processed_turn(session_id, meta, client_turn_id, response)
    trace = copy.deepcopy(turn_trace)
    trace['mode'] = scene_mode
    trace['post_turn'] = {
        'state': copy.deepcopy(state),
        'state_snapshot': build_state_snapshot(state),
    }
    return finalize_response(response, trace=trace)


def _recent_history_pairs(history: list, limit: int = 3) -> list:
    """Collapse a flat history list into the last ``limit`` (user, assistant)
    content tuples. Extracted from handle_message; pure and independently
    testable."""
    pairs = []
    current_user = None
    for item in history:
        if item.get('role') == 'user':
            current_user = item
        elif item.get('role') == 'assistant' and current_user is not None:
            pairs.append((str(current_user.get('content', '') or ''), str(item.get('content', '') or '')))
            current_user = None
    return pairs[-limit:]


def _apply_pending_npc_bios(state: dict, turn_number: int) -> None:
    """Apply keeper-produced NPC bios onto existing actors in place, then drop
    the ``_pending_npc_bios`` marker. Runs after actor_registry so a later
    normalize pass cannot overwrite them. Extracted from handle_message."""
    pending_bios = state.pop('_pending_npc_bios', None)
    if pending_bios and isinstance(pending_bios, list):
        actors = state.get('actors', {})
        if isinstance(actors, dict):
            for item in pending_bios:
                actor_id = item.get('actor_id', '')
                bio = item.get('bio', '')
                if actor_id in actors and bio:
                    actors[actor_id]['bio'] = bio
                    actors[actor_id]['bio_updated_turn'] = turn_number


def handle_message(payload: dict[str, Any]) -> dict[str, Any]:
    ok, parsed = validate_message_payload(payload)
    if not ok:
        return parsed

    session_id = parsed['session_id']
    text = parsed['text']
    client_turn_id = parsed['client_turn_id']
    request_meta = parsed['meta']
    debug_enabled = bool(request_meta.get('debug'))
    # wait_idle 在 server._post_message 里、拿会话锁之前调用；这里持锁，不能再等。
    bootstrap_session(session_id)
    meta = load_meta(session_id)

    if client_turn_id and client_turn_id in meta['processed_client_turn_ids']:
        logger.info(
            'MESSAGE_STAGE stage=idempotency_cache_hit session_id=%s client_turn_id=%s',
            session_id,
            client_turn_id,
        )
        cached = meta['processed_client_turn_ids'][client_turn_id]
        if isinstance(cached, dict) and 'state_snapshot' not in cached:
            # Rehydrate the snapshot dropped at cache time (see _slim_cached_response).
            cached = {**cached, 'state_snapshot': build_state_snapshot(load_state(session_id))}
        return cached

    turn_id = f"turn-{meta['last_turn_id'] + 1:04d}"
    ts = int(time.time() * 1000)
    prev_state = load_state(session_id)
    turn_trace = _build_turn_trace_base(
        session_id,
        turn_id,
        ts=ts,
        client_turn_id=client_turn_id,
        text=text,
        request_meta=request_meta,
        prev_state=prev_state if isinstance(prev_state, dict) else {},
        meta=meta,
    )
    _message_stage('received', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)

    def finalize_response(response: dict[str, Any], *, trace: dict | None = None) -> dict[str, Any]:
        active_trace = trace if isinstance(trace, dict) else turn_trace
        active_trace['response'] = copy.deepcopy(response)
        _save_turn_trace_safe(session_id, turn_id, active_trace)
        return response

    def append_turn_history(*, assistant_item: dict | None = None) -> None:
        append_history(session_id, {'ts': ts, 'role': 'user', 'content': text})
        if assistant_item is not None:
            append_history(session_id, assistant_item)

    state = load_state(session_id)
    if state.get('opening_mode') == 'menu' and not state.get('opening_resolved'):
        choice = resolve_opening_choice(text)
        if choice is not None:
            return _finalize_opening_choice(
                choice,
                session_id=session_id,
                turn_id=turn_id,
                ts=ts,
                client_turn_id=client_turn_id,
                debug_enabled=debug_enabled,
                meta=meta,
                turn_trace=turn_trace,
                finalize_response=finalize_response,
                append_turn_history=append_turn_history,
            )

        reply = build_opening_reply(text) if is_opening_command(text) else '当前还在选择开局。请直接报数字、开局标题，或输入“随机开局”。'
        return _simple_opening_response(
            reply,
            usage_model='opening-menu-guard',
            scene_mode='opening-menu',
            session_id=session_id,
            turn_id=turn_id,
            ts=ts,
            meta=meta,
            client_turn_id=client_turn_id,
            debug_enabled=debug_enabled,
            state=state,
            turn_trace=turn_trace,
            finalize_response=finalize_response,
            append_turn_history=append_turn_history,
        )

    if meta['last_turn_id'] == 0:
        choice = resolve_opening_choice(text)
        if choice is not None:
            return _finalize_opening_choice(
                choice,
                session_id=session_id,
                turn_id=turn_id,
                ts=ts,
                client_turn_id=client_turn_id,
                debug_enabled=debug_enabled,
                meta=meta,
                turn_trace=turn_trace,
                finalize_response=finalize_response,
                append_turn_history=append_turn_history,
            )

    if state.get('opening_resolved') and state.get('opening_started') and is_opening_command(text):
        reply = '当前开局已经开始。若要重新选择开局，请点击“开始新游戏”。'
        return _simple_opening_response(
            reply,
            usage_model='opening-guard',
            scene_mode='opening-guard',
            session_id=session_id,
            turn_id=turn_id,
            ts=ts,
            meta=meta,
            client_turn_id=client_turn_id,
            debug_enabled=debug_enabled,
            state=state,
            turn_trace=turn_trace,
            finalize_response=finalize_response,
            append_turn_history=append_turn_history,
        )

    if meta['last_turn_id'] == 0 and is_opening_command(text):
        state = initialize_opening_state(session_id)
        reply = build_opening_reply(text)
        return _simple_opening_response(
            reply,
            usage_model='opening',
            scene_mode='opening',
            session_id=session_id,
            turn_id=turn_id,
            ts=ts,
            meta=meta,
            client_turn_id=client_turn_id,
            debug_enabled=debug_enabled,
            state=state,
            turn_trace=turn_trace,
            finalize_response=finalize_response,
            append_turn_history=append_turn_history,
        )

    context = build_runtime_context(session_id, user_text=text)
    mem_ctx = context.get('memory_context') or {}
    if isinstance(mem_ctx.get('injection_trace'), list):
        turn_trace['injection_trace'] = mem_ctx['injection_trace']
        turn_trace['skipped_counts'] = mem_ctx.get('skipped_counts', {})
    if not state:
        state = seed_default_state(session_id)
    scene = context.get('scene_facts', {})
    turn_trace['mode'] = 'runtime'
    turn_trace['runtime'] = {
        'context': _trace_context_excerpt(context),
    }
    arbiter = run_arbiter(text, scene)
    arbiter_result = arbiter.get('results', []) if arbiter.get('arbiter_needed') else None
    turn_trace['runtime']['arbiter'] = copy.deepcopy(arbiter)
    world_check = run_world_check(text, scene)
    context['world_skeleton'] = world_skeleton_for_scene(scene)
    turn_trace['runtime']['world_skeleton_chars'] = len(context['world_skeleton'])
    world_check_public = world_check_summary(world_check)
    turn_trace['runtime']['world_check'] = copy.deepcopy(world_check)
    _message_stage('world_check_complete', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)
    system_prompt, user_prompt = build_narrator_input(
        context,
        text,
        arbiter_result=arbiter_result,
        world_check_block=world_check_narrator_block(world_check),
    )
    prompt_stats = prompt_block_stats(system_prompt)
    turn_trace['runtime']['narrator'] = {
        'system_prompt': _trim_trace_text(_redact_trace_prompt(system_prompt)),
        'user_prompt': _trim_trace_text(user_prompt),
        'recalled_memories_text': extract_recall_block(system_prompt),
        'prompt_block_stats': copy.deepcopy(prompt_stats),
        'lorebook_injection': copy.deepcopy(context.get('lorebook_injection', {})) if isinstance(context.get('lorebook_injection', {}), dict) else {},
    }
    reply, usage, narrator_retry_trace = _call_narrator_with_retries(system_prompt, user_prompt)
    _message_stage('narrator_complete', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)
    model_error = narrator_retry_trace.get('last_error') if narrator_retry_trace.get('all_failed') else None
    fallback_used = bool(narrator_retry_trace.get('all_failed'))
    turn_trace['runtime']['narrator']['reply'] = reply
    turn_trace['runtime']['narrator']['usage'] = copy.deepcopy(usage)
    turn_trace['runtime']['narrator']['model_error'] = model_error
    turn_trace['runtime']['narrator']['retry_trace'] = copy.deepcopy(narrator_retry_trace)
    finish_reason = usage.get('finish_reason')
    completion_status = 'partial' if fallback_used or finish_reason in ('length', 'error') else 'complete'
    if completion_status == 'complete' and looks_incomplete_reply(reply):
        completion_status = 'partial'
        finish_reason = finish_reason or 'incomplete'
        usage['finish_reason'] = finish_reason
        logger.warning(
            'NARRATOR_INCOMPLETE_POSTCALL_REJECTED turn_id=%s finish_reason=%s reply_chars=%s reply_tail=%r',
            turn_id,
            finish_reason,
            len(str(reply or '')),
            str(reply or '')[-500:],
        )
    turn_trace['runtime']['completion'] = {
        'completion_status': completion_status,
        'finish_reason': finish_reason,
        'incomplete_heuristic_rejected': completion_status == 'partial' and looks_incomplete_reply(reply),
    }

    if fallback_used and not reply.strip():
        response = {
            'session_id': session_id,
            'turn_id': turn_id,
            'reply': '',
            'usage': usage,
            'narrator_retry': narrator_retry_trace,
            'state_snapshot': build_state_snapshot(state),
            'web': web_runtime_settings(),
            'error': {'code': 'NARRATOR_UNAVAILABLE', 'message': '正文生成不完整，已重试 3 次，未提交本轮'},
        }
        if debug_enabled:
            response['debug'] = {
                'scene_mode': 'runtime-narrator-failed',
                'arbiter_used': bool(arbiter.get('arbiter_needed')),
                'arbiter_event_count': len(arbiter.get('results', [])),
                'arbiter_analysis': arbiter.get('analysis', {}),
                'loaded_preset': context.get('active_preset', {}).get('name', 'unknown'),
                'loaded_onstage': scene.get('onstage_npcs', []),
                'model_error': model_error,
                'completion_status': completion_status,
                'finish_reason': finish_reason,
                'narrator_retry': copy.deepcopy(narrator_retry_trace),
                'prompt_block_stats': copy.deepcopy(prompt_stats),
            }
        turn_trace['post_turn'] = {
            'state': copy.deepcopy(state),
            'state_snapshot': build_state_snapshot(state),
            'not_committed': True,
        }
        return finalize_response(response)

    current_turn_num = meta['last_turn_id'] + 1

    if completion_status == 'partial':
        response = {
            'session_id': session_id,
            'turn_id': turn_id,
            'reply': '',
            'usage': usage,
            'narrator_retry': narrator_retry_trace,
            'state_snapshot': build_state_snapshot(state),
            'web': web_runtime_settings(),
            'error': {'code': 'NARRATOR_INCOMPLETE', 'message': '正文生成不完整，已重试 3 次，未提交本轮'},
        }
        if debug_enabled:
            response['debug'] = {
                'scene_mode': 'runtime-partial',
                'arbiter_used': bool(arbiter.get('arbiter_needed')),
                'arbiter_event_count': len(arbiter.get('results', [])),
                'arbiter_analysis': arbiter.get('analysis', {}),
                'loaded_preset': context.get('active_preset', {}).get('name', 'unknown'),
                'loaded_onstage': scene.get('onstage_npcs', []),
                'model_error': model_error,
                'completion_status': completion_status,
                'finish_reason': finish_reason,
                'narrator_retry': copy.deepcopy(narrator_retry_trace),
                'current_character': context.get('character_core', {}).get('name', ''),
                'current_user': context.get('player_profile_json', {}).get('name', '') or context.get('player_profile_json', {}).get('courtesyName', '') or 'user',
                'prompt_block_stats': copy.deepcopy(prompt_stats),
                'selector': copy.deepcopy(context.get('context_audit', {})) if isinstance(context.get('context_audit', {}), dict) else {},
                'lorebook_injection': copy.deepcopy(context.get('lorebook_injection', {})) if isinstance(context.get('lorebook_injection', {}), dict) else {},
                'lorebook_text_injected': bool(context.get('lorebook_text', '')),
                'system_npc_candidate_count': len(context.get('system_npc_candidates', []) or []),
                'lorebook_npc_candidate_count': len(context.get('lorebook_npc_candidates', []) or []),
                'npc_profile_count': len(context.get('npc_profiles', []) or []),
                'event_summary_count': len(load_event_summaries(session_id).get('items', [])),
            }
        turn_trace['post_turn'] = {
            'state': copy.deepcopy(state),
            'state_snapshot': build_state_snapshot(state),
            'not_committed': True,
        }
        return finalize_response(response, trace=turn_trace)

    # 方案 7.2：不再同步调用 state_keeper / skeleton_keeper / possession retry。
    # 小结与 state 由后台 summarizer 在一次调用中生成。

    assistant_item = {'ts': ts + 1, 'role': 'assistant', 'content': reply, 'completion_status': completion_status}
    if world_check_public.get('ran'):
        # Shown as a per-message chip in the web UI; never fed back to the narrator.
        assistant_item['world_check'] = copy.deepcopy(world_check_public)
    append_turn_history(assistant_item=assistant_item)
    _message_stage('history_committed', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)

    # Memory V3 流程：
    # 1. 在 turn_summaries 里写入一条 status=pending 的占位记录
    reply_hash = hashlib.sha1(reply.encode('utf-8')).hexdigest()
    simple_state = load_simple_state(session_id)
    placeholder_record = {
        'turn': current_turn_num,
        'turn_id': turn_id,
        'reply_hash': reply_hash,
        'status': 'pending',
        'summary': '',
        'state_after': simple_state,
        'edited': False,
        'error': '',
        'model': '',
        'updated_at': int(time.time() * 1000),
    }
    upsert_turn_summary(session_id, placeholder_record)

    # 2. 调度后台任务
    enqueue_after_turn(session_id, current_turn_num, arbiter_result=arbiter_result)

    # 3. 构造返回响应
    committed_response = {
        'session_id': session_id,
        'turn_id': turn_id,
        'reply': reply,
        'usage': usage,
        'state_snapshot': build_state_snapshot(simple_state),
        'web': web_runtime_settings(),
        'post_commit_status': 'state_saved',
        'memory_status': 'pending',
        'world_check': copy.deepcopy(world_check_public),
    }
    meta['last_turn_id'] += 1
    _cache_processed_turn(session_id, meta, client_turn_id, committed_response)
    _message_stage('idempotency_cached_state_saved', session_id=session_id, turn_id=turn_id, client_turn_id=client_turn_id)

    turn_audit = {
        'turn_id': turn_id,
        'narrator': {
            'model': usage.get('model'),
            'input_tokens': usage.get('input_tokens'),
            'output_tokens': usage.get('output_tokens'),
        },
        'prompt_stats': prompt_stats,
        'world_check': copy.deepcopy(world_check_public),
    }

    response = {
        'session_id': session_id,
        'turn_id': turn_id,
        'reply': reply,
        'usage': usage,
        'state_snapshot': build_state_snapshot(simple_state),
        'meta': {'turn_audit': turn_audit},
        'web': web_runtime_settings(),
        'memory_status': 'pending',
        'world_check': copy.deepcopy(world_check_public),
    }
    if debug_enabled:
        response['debug'] = {
            'scene_mode': 'runtime-v3-memory',
            'world_check': copy.deepcopy(world_check),
            'arbiter_used': bool(arbiter.get('arbiter_needed')),
            'arbiter_event_count': len(arbiter.get('results', [])),
            'arbiter_analysis': arbiter.get('analysis', {}),
            'loaded_preset': context.get('active_preset', {}).get('name', 'unknown'),
            'model_error': model_error,
            'completion_status': completion_status,
            'finish_reason': finish_reason,
            'narrator_retry': copy.deepcopy(narrator_retry_trace),
            'prompt_block_stats': copy.deepcopy(prompt_stats),
        }
    turn_trace['post_turn'] = {
        'state': copy.deepcopy(simple_state),
        'state_snapshot': build_state_snapshot(simple_state),
        'turn_audit': copy.deepcopy(turn_audit),
    }
    return finalize_response(response)
