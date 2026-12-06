#!/usr/bin/env python3
"""M3 单元测试：候选池过滤、RRF+结构打分、去重、配额截断、总预算与隐私隔离。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import memory_records as mr
from narrator_input import build_narrator_input


def _patch_env(monkeypatch, tmp_path, *, records_enabled=True):
    def _fake_resolve(sid, create=False):
        d = tmp_path / sid
        if create:
            d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr('memory_records.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('simple_memory.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('runtime_store.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('memory_records.load_runtime_config', lambda: {'memory': {'records_enabled': records_enabled}})


def test_recall_filtering_dedup_pinned_and_quota(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm3_recall'

    mr.save_records_store(sid, {
        'version': 1,
        'migrated_secrets': True,
        'notices': [],
        'items': [
            # 1. 不在场 NPC -> 排除
            {'id': 'rec_off', 'owner': '陈掌柜', 'about': ['密室'], 'content': '密室在柴房底下', 'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True, 'created_turn': 1, 'importance': 0.9},
            # 2. 标错 -> 排除
            {'id': 'rec_flag', 'owner': '主角', 'about': ['古井'], 'content': '古井已经干涸', 'knowledge_source': 'inferred', 'certainty': 0.5, 'truth': False, 'created_turn': 1, 'flagged_wrong': True},
            # 3. 置顶 -> 直接进入
            {'id': 'rec_pin', 'owner': '主角', 'about': ['铜牌'], 'content': '怀里揣着半块铜牌', 'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True, 'created_turn': 1, 'pinned': True},
            # 4. 同文重复（一条 witnessed 一条 rumor）-> 去重保留高分
            {'id': 'rec_dup1', 'owner': '林大夫', 'about': ['井水'], 'content': '井水昨夜发苦', 'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True, 'created_turn': 5, 'importance': 0.8},
            {'id': 'rec_dup2', 'owner': '林大夫', 'about': ['井水'], 'content': '井水昨夜发苦', 'knowledge_source': 'rumor', 'certainty': 0.3, 'truth': 'unknown', 'created_turn': 4, 'importance': 0.5},
            # 5. 低可信传闻，测试配额截断
            {'id': 'rec_rumor', 'owner': '林大夫', 'about': ['集市'], 'content': '听说东街集市明天涨价' + '很长' * 60, 'knowledge_source': 'rumor', 'certainty': 0.25, 'truth': 'unknown', 'created_turn': 2, 'importance': 0.2},
        ],
    })

    res = mr.recall_memory_for_turn(
        sid,
        query='井水为什么发苦',
        state={'onstage': ['林大夫'], 'location': '青石镇药铺'},
        current_turn=6,
        max_chars=260,
        baseline_facts=[],
    )

    injected_ids = [it['id'] for it in res['injected_items']]
    assert 'rec_pin' in injected_ids
    assert 'rec_dup1' in injected_ids
    assert 'rec_off' not in injected_ids
    assert 'rec_flag' not in injected_ids
    assert 'rec_dup2' not in injected_ids
    assert 'rec_rumor' not in injected_ids

    trace_by_id = {t['id']: t for t in res['injection_trace']}
    assert trace_by_id['rec_off']['drop_reason'] == 'offstage'
    assert trace_by_id['rec_flag']['drop_reason'] == 'flagged_wrong'
    assert trace_by_id['rec_dup2']['drop_reason'] == 'dedup'
    assert trace_by_id['rec_rumor']['drop_reason'] == 'quota'
    assert trace_by_id['rec_dup1']['score_breakdown']['rumor_penalty'] == 0.0
    assert trace_by_id['rec_rumor']['score_breakdown']['rumor_penalty'] == -0.2
    assert '### 主角' in res['recall_block']
    assert '### 林大夫' in res['recall_block']


def test_lying_truth_not_exposed_to_listener_in_recall_block(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm3_lie_privacy'

    mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['林大夫']},
        parsed={
            'told': [{'speaker': '林大夫', 'listener': '主角', 'content': '地窖里只有普通药材', 'about': ['地窖'], 'speaker_believes': False}],
        },
        reply_hash='h1',
        baseline_facts=[],
    )

    # 仅主角在场时（林大夫不在场），只能看到主角的 told 记录，绝不能出现 truth=false 或假话字样
    res_pc_only = mr.recall_memory_for_turn(
        sid,
        query='地窖里有什么',
        state={'onstage': [], 'location': '地窖'},
        current_turn=2,
        max_chars=2000,
        baseline_facts=[],
    )
    assert '地窖里只有普通药材' in res_pc_only['recall_block']
    assert '假话' not in res_pc_only['recall_block']
    assert 'false' not in res_pc_only['recall_block'].lower()


def test_total_prompt_budget_keeps_at_least_4_recent_turns():
    history = []
    for i in range(1, 11):
        history.append({'role': 'user', 'content': f'第{i}轮行动：' + '走动观察' * 30})
        history.append({'role': 'assistant', 'content': f'第{i}轮正文：' + '周围静悄悄的。' * 60, 'completion_status': 'complete'})

    context = {
        'runtime_rules': '固定规则',
        'character_core': {'name': '测试世界'},
        'active_preset': {'reply_rules': ['规则1']},
        'memory_context': {
            'super_summary_block': '超级总结内容',
            'big_summary_block': '\n'.join(f'大总结第{i}段：' + '剧情推进' * 40 for i in range(1, 50)),  # > 6000
            'turn_summary_block': '\n'.join(f'第{i}轮：小结内容' * 20 for i in range(1, 30)),  # > 3000
            'recall_memory_block': '### 主角\n- （亲眼所见，确信）测试记忆',
            'state_block': '地点：药铺',
        },
        'recent_history': history,
        'recent_full_prose_turns': 10,
        'total_prompt_chars': 18000,
        'scene_facts': {'location': '药铺', 'onstage_npcs': []},
    }

    sys_prompt, _ = build_narrator_input(context, '继续观察')
    assert '【召回记忆】' in sys_prompt
    # 至少保留 4 轮（第 7、8、9、10 轮）
    assert '第10轮正文' in sys_prompt
    assert '第7轮正文' in sys_prompt
    # 旧的第 1 轮应被总预算裁剪掉
    assert '第1轮正文' not in sys_prompt


def test_pinned_over_quota_writes_quota_pinned_and_sequential_budget_truncation(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm3_pinned_quota'
    mr.save_records_store(sid, {
        'version': 1,
        'migrated_secrets': True,
        'notices': [],
        'items': [
            {'id': 'pin_hi', 'owner': '主角', 'about': ['古井'], 'content': '古井井沿有暗红符文' + '很长' * 30, 'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True, 'created_turn': 5, 'importance': 0.9, 'pinned': True},
            {'id': 'pin_lo', 'owner': '主角', 'about': ['客栈'], 'content': '客栈门前有石狮' + '很长' * 40, 'knowledge_source': 'rumor', 'certainty': 0.25, 'truth': 'unknown', 'created_turn': 1, 'importance': 0.1, 'pinned': True},
        ],
    })
    res = mr.recall_memory_for_turn(
        sid,
        query='古井符文',
        state={'onstage': [], 'location': '古井'},
        current_turn=6,
        max_chars=160,
        baseline_facts=[],
    )
    trace_by_id = {t['id']: t for t in res['injection_trace']}
    assert trace_by_id['pin_hi']['injected'] is True
    assert trace_by_id['pin_lo']['injected'] is False
    assert trace_by_id['pin_lo']['drop_reason'] == 'quota_pinned'

    # 即使 4 轮原文仍超总预算时，依次截断 召回（按条目从低分到高分删，保留开头说明与分组标题）-> 近期小结 -> 阶段记忆
    history = []
    for i in range(1, 5):
        history.append({'role': 'user', 'content': f'第{i}轮：' + '行动' * 50})
        history.append({'role': 'assistant', 'content': f'第{i}轮：' + '正文' * 100, 'completion_status': 'complete'})
    inj_trace = [
        {'id': 'rec_lo', 'content': '低分召回条目', 'injected': True, 'drop_reason': ''},
        {'id': 'rec_hi', 'content': '高分召回条目', 'injected': True, 'drop_reason': ''},
    ]
    recall_entries = [
        {'id': 'rec_lo', 'owner': '主角', 'line': '- 低分召回条目' + '很长' * 400, 'score': 0.2, 'pinned': False},
        {'id': 'rec_hi', 'owner': '主角', 'line': '- 高分召回条目', 'score': 0.9, 'pinned': False},
    ]
    recall_header = '以下为各在场角色的主观记忆：'
    ctx = {
        'runtime_rules': '规则',
        'character_core': {'name': '测试'},
        'active_preset': {'reply_rules': []},
        'memory_context': {
            'super_summary_block': '超级总结' * 500,
            'big_summary_block': '大总结内容',
            'turn_summary_block': '第1轮小结',
            'recall_header': recall_header,
            'recall_entries': recall_entries,
            'recall_memory_block': mr.render_recall_block(recall_header, recall_entries),
            'injection_trace': inj_trace,
            'state_block': '地点：古井',
        },
        'recent_history': history,
        'recent_full_prose_turns': 4,
        'total_prompt_chars': 8000,
        'scene_facts': {'location': '古井', 'onstage_npcs': []},
    }
    sys_prompt, _ = build_narrator_input(ctx, '查看古井')
    # 低分条目被按 id 剔除并回写 trace，高分条目与开头说明+分组标题保留
    assert '【召回记忆】' in sys_prompt
    assert recall_header in sys_prompt
    assert '### 主角' in sys_prompt
    assert '高分召回条目' in sys_prompt
    assert '低分召回条目' not in sys_prompt
    assert inj_trace[0]['injected'] is False
    assert inj_trace[0]['drop_reason'] == 'quota_total_budget'
    assert inj_trace[1]['injected'] is True


def test_world_fact_recency_uses_source_refs_and_skips_fixed_layer(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm3_fact_recency_fixed'

    baseline = [
        {'id': 'fact_fixed', 'content': '青石镇药铺由林大夫坐诊', 'about': ['林大夫'], 'authority': 'lorebook', 'source_refs': []},
        {'id': 'fact_unfixed', 'content': '古井位于青石镇东头', 'about': ['林大夫', '古井'], 'authority': 'lorebook', 'source_refs': []},
    ]
    mr.save_world_facts_store(sid, {
        'version': 1,
        'items': [
            {'id': 'fact_old', 'content': '林大夫去年冬天去过省城', 'about': ['林大夫'], 'authority': 'player_correction', 'source_refs': [{'turn_id': 'turn-0001', 'role': 'analysis', 'hash': 'h1'}]},
            {'id': 'fact_recent', 'content': '林大夫刚刚锁上了药柜', 'about': ['林大夫'], 'authority': 'player_correction', 'source_refs': [{'turn_id': 'turn-0010', 'role': 'analysis', 'hash': 'h10'}]},
        ],
    })

    res = mr.recall_memory_for_turn(
        sid,
        query='林大夫',
        state={'onstage': ['林大夫'], 'location': '青石镇'},
        current_turn=11,
        max_chars=4000,
        baseline_facts=baseline,
        fixed_layer_text='【世界书基础规则】青石镇药铺由林大夫坐诊。',
    )
    injected_ids = [it['id'] for it in res['injected_items']]
    assert 'fact_fixed' not in injected_ids  # 已在固定层，不进召回候选
    assert 'fact_unfixed' in injected_ids
    # 基线事实 turn=0 不应命中近窗，而 turn-0010 应命中 recency 车道
    trace_by_id = {t['id']: t for t in res['injection_trace']}
    assert 'recency' not in ' '.join(trace_by_id['fact_unfixed']['reasons'])
    assert 'recency' in ' '.join(trace_by_id['fact_recent']['reasons'])


def test_conflict_tag_in_recall_and_cross_owner_dedup_priority(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm3_conflict_and_dedup'
    mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['林大夫']},
        parsed={'facts': [{'content': '镇东古井井水没有毒', 'about': ['古井', '井水']}]},
        reply_hash='h1',
        baseline_facts=[{'id': 'fact_lb', 'content': '镇东古井井水有毒', 'about': ['古井', '井水'], 'authority': 'lorebook', 'source_refs': []}],
    )
    res = mr.recall_memory_for_turn(
        sid,
        query='古井 井水',
        state={'onstage': ['林大夫'], 'location': '古井'},
        current_turn=2,
        max_chars=4000,
        baseline_facts=[],
    )
    # 主角 witnessed、林大夫 witnessed、world_fact 三者同文，只保留主角记录一份
    same_text_injected = [it for it in res['injected_items'] if it['content'] == '镇东古井井水没有毒']
    assert len(same_text_injected) == 1
    assert same_text_injected[0]['owner'] == '主角'
    assert '（与设定冲突，存疑）' in res['recall_block']
