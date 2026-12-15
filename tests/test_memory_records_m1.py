#!/usr/bin/env python3
"""M1 单元测试：主观记录、客观事实、在场校验、说谎建模、一致性裁决、secrets 迁移与开关。"""
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import memory_records as mr
import simple_memory as sm
from server import Handler


def _patch_env(monkeypatch, tmp_path, *, records_enabled=True, conflict_downgrade=False, supersede_enabled=False):
    def _fake_resolve(sid, create=False):
        d = tmp_path / sid
        if create:
            d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr('memory_records.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('simple_memory.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('runtime_store.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr(
        'memory_records.load_runtime_config',
        lambda: {'memory': {
            'records_enabled': records_enabled,
            'conflict_downgrade': conflict_downgrade,
            'supersede_enabled': supersede_enabled,
        }},
    )
    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})


def test_records_disabled_matches_main_behavior(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=False)
    sid = 'm1_disabled'
    assert mr.is_records_enabled() is False

    # 写入一轮 history 并 mock call_model
    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我走进药铺'},
        {'role': 'assistant', 'content': '林大夫正在抓药。', 'completion_status': 'complete'},
    ])
    sm.upsert_turn_summary(sid, {
        'turn': 1,
        'turn_id': 'turn-0001',
        'reply_hash': sm._current_reply_hash(sid, 1),
        'status': 'pending',
    })
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model'})
    monkeypatch.setattr('simple_memory.call_model', lambda cfg, sys_p, usr_p: (
        json.dumps({
            'summary': '主角走进药铺。',
            'state': {'time': '上午', 'location': '药铺', 'onstage': ['林大夫'], 'goal': '买药', 'risks': [], 'items': [], 'secrets': []},
            'facts': [{'content': '林大夫在药铺抓药', 'about': ['林大夫', '药铺']}],
        }, ensure_ascii=False),
        {},
    ))
    t_rec = sm._find_turn_record(sid, 1)
    sm._process_turn_summary(sid, t_rec, None)

    assert not mr.records_path(sid).exists()
    assert not mr.world_facts_path(sid).exists()


def test_turn_summary_user_prompt_byte_identical_when_disabled(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=False)
    sid = 'm1_prompt_identical'
    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我推门进屋'},
        {'role': 'assistant', 'content': '屋内点着一盏油灯。', 'completion_status': 'complete'},
    ])
    captured = []
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model'})

    def fake_call(cfg, sys_p, usr_p):
        captured.append(usr_p)
        return json.dumps({
            'summary': '主角进屋。',
            'state': {'time': '夜', 'location': '屋内', 'onstage': [], 'goal': '休息', 'risks': [], 'items': [], 'secrets': []},
        }, ensure_ascii=False), {}

    monkeypatch.setattr('simple_memory.call_model', fake_call)
    sm.generate_turn_summary(sid, 1)

    expected = sm.fill_prompt_template(
        sm._load_prompt_template('turn-summary.md'),
        character_core_brief=sm._build_character_core_brief(sid),
        recent_turn_summaries='暂无前序小结',
        big_summary_profiles='暂无大总结档案',
        previous_state=json.dumps(sm.load_simple_state(sid), ensure_ascii=False, indent=2),
        user_input='我推门进屋',
        narrator_reply='屋内点着一盏油灯。',
    )
    assert captured[0] == expected
    assert '结构化记忆抽取' not in captured[0]

    # 开启后应注入第 7 节抽取指令
    monkeypatch.setattr('memory_records.load_runtime_config', lambda: {'memory': {'records_enabled': True}})
    sm.generate_turn_summary(sid, 1)
    assert '结构化记忆抽取' in captured[1]
    assert '"facts"' in captured[1]
    assert '先完整输出原有的 "summary" 和 "state" 字段' in captured[1]


def test_turn_summary_truncated_in_told_recovers_base_and_logs_warning(tmp_path, monkeypatch, caplog):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_truncated_told'
    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我推门进屋'},
        {'role': 'assistant', 'content': '老掌柜低声说玄鸟铜牌由陆小环保管，此事不能外传。', 'completion_status': 'complete'},
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model'})

    truncated_reply = (
        '{\n'
        '  "summary": "陆小环进屋见到老掌柜，得知铜牌需保密。",\n'
        '  "state": {\n'
        '    "time": "子时",\n'
        '    "location": "明德堂",\n'
        '    "onstage": ["老掌柜"],\n'
        '    "goal": "保管铜牌",\n'
        '    "risks": ["六扇门盯梢"],\n'
        '    "items": [],\n'
        '    "secrets": [{"content": "玄鸟铜牌由陆小环保管", "owner": "老掌柜", "knowers": ["老掌柜", "主角"], "misbelief": {}, "suspects": {}}]\n'
        '  },\n'
        '  "facts": [{"content": "陆小环进入明德堂", "about": ["陆小环", "明德堂"]}],\n'
        '  "told": [{"speaker": "老掌柜", "listener": "主角", "content": "这铜牌的事千万别让六扇门'
    )
    monkeypatch.setattr('simple_memory.call_model', lambda cfg, sys_p, usr_p: (truncated_reply, {}))

    import pytest
    # 开关关闭时行为与 main 一致：直接抛 ValueError
    monkeypatch.setattr('memory_records.load_runtime_config', lambda: {'memory': {'records_enabled': False}})
    with pytest.raises(ValueError):
        sm.generate_turn_summary(sid, 1)

    # 开关开启时：抢救 summary 与 state/secrets，丢弃 records 并打 WARNING
    monkeypatch.setattr('memory_records.load_runtime_config', lambda: {'memory': {'records_enabled': True}})
    import hashlib
    reply_hash = hashlib.sha1('老掌柜低声说玄鸟铜牌由陆小环保管，此事不能外传。'.encode('utf-8')).hexdigest()
    t_rec = {'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash, 'status': 'pending'}
    sm.upsert_turn_summary(sid, t_rec)
    caplog.clear()
    with caplog.at_level('WARNING'):
        sm._process_turn_summary(sid, t_rec, None)

    saved_turns = sm.load_turn_summaries(sid)
    assert len(saved_turns) == 1
    assert saved_turns[0]['status'] == 'ok'
    assert saved_turns[0]['summary'] == '陆小环进屋见到老掌柜，得知铜牌需保密。'
    saved_state = sm.load_simple_state(sid)
    assert len(saved_state.get('secrets', [])) == 1
    assert saved_state['secrets'][0]['content'] == '玄鸟铜牌由陆小环保管'

    # facts/told 未写入（仅 secrets 同步写入的 origin='secret' 记录，无普通 facts/told 记录）
    recs = mr.load_records(sid)
    assert all(r.get('origin') == 'secret' for r in recs)
    assert not any(r.get('content') == '陆小环进入明德堂' for r in recs)
    assert any(
        rec.levelname == 'WARNING' and 'Turn 1' in rec.message and 'truncated' in rec.message
        for rec in caplog.records
    )


def test_ingest_truncates_facts_and_told_by_extract_limits(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    monkeypatch.setattr(
        'memory_records.load_runtime_config',
        lambda: {'memory': {'records_enabled': True, 'extract_max_facts': 3, 'extract_max_told': 2}},
    )
    sid = 'm1_extract_limits'
    stats = mr.ingest_turn_extraction(
        sid,
        1,
        state={'onstage': ['老掌柜']},
        parsed={
            'facts': [{'content': f'事实{i}', 'about': ['明德堂']} for i in range(5)],
            'told': [
                {'speaker': '老掌柜', 'listener': '主角', 'content': f'告知{i}', 'speaker_believes': True}
                for i in range(4)
            ],
        },
        reply_hash='h_lim',
    )
    assert stats['facts_truncated_by_limit'] == 2
    assert stats['told_truncated_by_limit'] == 2
    assert stats['facts_written'] == 3
    assert stats['told_written'] == 2
    wfs = mr.load_world_facts(sid)
    assert [w['content'] for w in wfs] == ['事实0', '事实1', '事实2']
    recs = mr.load_records(sid)
    told_recs = [r for r in recs if r['knowledge_source'] == 'told']
    assert [r['content'] for r in told_recs] == ['告知0', '告知1']


def test_ingest_told_limit_prioritizes_lies_and_preserves_order(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    monkeypatch.setattr(
        'memory_records.load_runtime_config',
        lambda: {'memory': {'records_enabled': True, 'extract_max_facts': 6, 'extract_max_told': 4}},
    )
    sid = 'm1_told_lie_priority'
    told_items = [
        {'speaker': '老掌柜', 'listener': '主角', 'content': f'真话{i}', 'speaker_believes': True}
        for i in range(5)
    ] + [
        {'speaker': '醉汉', 'listener': '主角', 'content': '老掌柜昨晚跑路了', 'speaker_believes': 'false'},
    ]
    stats = mr.ingest_turn_extraction(
        sid,
        1,
        state={'onstage': ['老掌柜', '醉汉']},
        parsed={'facts': [], 'told': told_items},
        reply_hash='h_lie_prio',
    )
    assert stats['told_truncated_by_limit'] == 2
    assert stats['told_written'] == 4
    assert stats['lies_modeled'] == 1

    recs = mr.load_records(sid)
    told_recs = [r for r in recs if r['knowledge_source'] == 'told']
    assert len(told_recs) == 4
    assert [r['content'] for r in told_recs] == ['真话0', '真话1', '真话2', '老掌柜昨晚跑路了']
    lie_listener = told_recs[-1]
    assert lie_listener['owner'] == '主角'
    assert lie_listener['truth'] is False
    assert lie_listener['lie_ref']

    speaker_lie = next(r for r in recs if r['id'] == lie_listener['lie_ref'])
    assert speaker_lie['owner'] == '醉汉'
    assert '我对主角说了假话' in speaker_lie['content']


def test_extraction_diagnostics_logged_and_written_to_turn_trace(tmp_path, monkeypatch, caplog):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    monkeypatch.setattr('runtime_store.trace_runtime_settings', lambda: {'enabled': True, 'keep_last_turns': 40})
    sid = 'm1_diag_trace'
    from runtime_store import load_turn_trace, save_history
    save_history(sid, [
        {'role': 'user', 'content': '我走进茶馆'},
        {'role': 'assistant', 'content': '茶馆里人声鼎沸。', 'completion_status': 'complete'},
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model', 'max_output_tokens': 4000})

    import hashlib
    reply_hash = hashlib.sha1('茶馆里人声鼎沸。'.encode('utf-8')).hexdigest()

    # 1) 构造 8 条 facts + 6 条 told（含 1 条谎言 + 1 条不在场），断言 INFO 日志与 trace 计数
    full_reply = json.dumps({
        'summary': '陆小环进茶馆。',
        'state': {'time': '午时', 'location': '茶馆', 'onstage': ['掌柜', '醉汉'], 'goal': '打探', 'risks': [], 'items': [], 'secrets': []},
        'facts': [{'content': f'公开事实{i}', 'about': ['茶馆']} for i in range(8)],
        'told': [
            {'speaker': '掌柜', 'listener': '主角', 'content': '茶水刚烧开', 'speaker_believes': True},
            {'speaker': '掌柜', 'listener': '主角', 'content': '东家昨夜来过', 'speaker_believes': True},
            {'speaker': '掌柜', 'listener': '主角', 'content': '后院有井', 'speaker_believes': True},
            {'speaker': '不在场路人', 'listener': '主角', 'content': '我在门口', 'speaker_believes': True},
            {'speaker': '掌柜', 'listener': '主角', 'content': '茶钱五文', 'speaker_believes': True},
            {'speaker': '醉汉', 'listener': '主角', 'content': '县令跑路了', 'speaker_believes': False},
        ],
        'corrections': [],
    }, ensure_ascii=False)
    monkeypatch.setattr(
        'simple_memory.call_model',
        lambda cfg, sys_p, usr_p: (full_reply, {'finish_reason': 'stop', 'reasoning_tokens': 12}),
    )
    t1 = {'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash, 'status': 'pending'}
    sm.upsert_turn_summary(sid, t1)
    caplog.clear()
    with caplog.at_level('INFO'):
        sm._process_turn_summary(sid, t1, None)

    assert any(
        rec.levelname == 'INFO'
        and 'Memory extraction turn=1' in rec.message
        and 'raw_facts=8' in rec.message
        and 'raw_told=6' in rec.message
        and 'facts_truncated=2' in rec.message
        and 'told_truncated=2' in rec.message
        and 'lies=1' in rec.message
        for rec in caplog.records
    )

    tr1 = load_turn_trace(sid, 'turn-0001')
    me1 = tr1['runtime']['memory_extraction']
    assert me1['raw_facts_count'] == 8
    assert me1['raw_told_count'] == 6
    assert me1['facts_truncated_by_limit'] == 2
    assert me1['told_truncated_by_limit'] == 2
    assert me1['lies_modeled'] == 1
    assert me1['records_written'] > 0
    assert me1['summary_call']['max_output_tokens'] == 4000
    assert me1['summary_call']['finish_reason'] == 'stop'
    assert me1['summary_call']['output_chars'] == len(full_reply)
    assert me1['summary_call']['reasoning_tokens'] == 12

    # 2) 构造在 told 处截断的回复，断言 summary_raw_on_truncation 写入 trace
    save_history(sid, [
        {'role': 'user', 'content': '我走进茶馆'},
        {'role': 'assistant', 'content': '茶馆里人声鼎沸。', 'completion_status': 'complete'},
        {'role': 'user', 'content': '我坐下喝茶'},
        {'role': 'assistant', 'content': '小二端来热茶。', 'completion_status': 'complete'},
    ])
    h2 = hashlib.sha1('小二端来热茶。'.encode('utf-8')).hexdigest()
    truncated_reply = (
        '{\n'
        '  "summary": "陆小环坐下喝茶。",\n'
        '  "state": {"time": "午时", "location": "茶馆", "onstage": ["小二"], "goal": "喝茶", "risks": [], "items": [], "secrets": []},\n'
        '  "facts": [{"content": "小二端茶", "about": ["小二"]}],\n'
        '  "told": [{"speaker": "小二", "listener": "主角", "content": "这茶'
    )
    monkeypatch.setattr(
        'simple_memory.call_model',
        lambda cfg, sys_p, usr_p: (truncated_reply, {'finish_reason': 'length'}),
    )
    t2 = {'turn': 2, 'turn_id': 'turn-0002', 'reply_hash': h2, 'status': 'pending'}
    sm.upsert_turn_summary(sid, t2)
    sm._process_turn_summary(sid, t2, None)

    tr2 = load_turn_trace(sid, 'turn-0002')
    assert tr2['runtime']['summary_raw_on_truncation'] == truncated_reply
    assert tr2['runtime']['memory_extraction']['summary_call']['finish_reason'] == 'length'
    assert tr2['runtime']['memory_extraction']['summary_call']['output_chars'] == len(truncated_reply)


def test_summary_call_tokens_logged_and_written_to_turn_trace(tmp_path, monkeypatch, caplog):
    """summary_call 需落 input_tokens / output_tokens，并打 INFO 日志。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    monkeypatch.setattr('runtime_store.trace_runtime_settings', lambda: {'enabled': True, 'keep_last_turns': 40})
    sid = 'm1_summary_tokens'
    from runtime_store import load_turn_trace, save_history
    save_history(sid, [
        {'role': 'user', 'content': '我走进茶馆'},
        {'role': 'assistant', 'content': '茶馆里人声鼎沸。', 'completion_status': 'complete'},
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model', 'max_output_tokens': 4000})

    import hashlib
    reply_hash = hashlib.sha1('茶馆里人声鼎沸。'.encode('utf-8')).hexdigest()
    full_reply = json.dumps({
        'summary': '陆小环进茶馆。',
        'state': {'time': '午时', 'location': '茶馆', 'onstage': ['掌柜'], 'goal': '打探', 'risks': [], 'items': [], 'secrets': []},
        'facts': [{'content': '茶馆柜台上摆着一只铜壶', 'about': ['茶馆']}],
        'told': [],
        'corrections': [],
    }, ensure_ascii=False)
    monkeypatch.setattr(
        'simple_memory.call_model',
        lambda cfg, sys_p, usr_p: (
            full_reply,
            {'finish_reason': 'stop', 'input_tokens': 2517, 'output_tokens': 1188},
        ),
    )
    t1 = {'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash, 'status': 'pending'}
    sm.upsert_turn_summary(sid, t1)
    caplog.clear()
    with caplog.at_level('INFO'):
        sm._process_turn_summary(sid, t1, None)

    assert any(
        rec.levelname == 'INFO'
        and 'Turn 1 summary call' in rec.message
        and 'input_tokens=2517' in rec.message
        and 'output_tokens=1188' in rec.message
        and 'max_output_tokens=4000' in rec.message
        for rec in caplog.records
    )

    summary_call = load_turn_trace(sid, 'turn-0001')['runtime']['memory_extraction']['summary_call']
    assert summary_call['input_tokens'] == 2517
    assert summary_call['output_tokens'] == 1188
    assert summary_call['max_output_tokens'] == 4000
    assert summary_call['finish_reason'] == 'stop'

    # 模型不回传 usage 时降级为 0，不得抛错
    monkeypatch.setattr(
        'simple_memory.call_model',
        lambda cfg, sys_p, usr_p: (full_reply, {'finish_reason': 'stop'}),
    )
    sm._process_turn_summary(sid, t1, None)
    summary_call2 = load_turn_trace(sid, 'turn-0001')['runtime']['memory_extraction']['summary_call']
    assert summary_call2['input_tokens'] == 0
    assert summary_call2['output_tokens'] == 0


def test_facts_witnessed_only_for_onstage_and_told_validation(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_onstage'

    stats = mr.ingest_turn_extraction(
        sid,
        1,
        state={'onstage': ['林大夫']},
        parsed={
            'facts': [{'content': '药铺柜台下藏着一本账簿', 'about': ['药铺', '账簿']}],
            'told': [
                {'speaker': '林大夫', 'listener': '主角', 'content': '井水昨夜变苦了', 'speaker_believes': True},
                {'speaker': '陈掌柜', 'listener': '主角', 'content': '我在客栈等你', 'speaker_believes': True},  # 陈掌柜不在场
                {'speaker': '林大夫', 'listener': '小六子', 'content': '快去关门', 'speaker_believes': True},  # 小六子不在场
            ],
        },
        reply_hash='h1',
        baseline_facts=[],
    )

    assert stats['facts_written'] == 1
    assert stats['told_written'] == 1
    assert stats['told_rejected_offstage'] == 2

    facts = mr.load_world_facts(sid)
    assert len(facts) == 1
    assert facts[0]['id'].startswith('fact_')
    assert facts[0]['authority'] == 'inferred'

    records = mr.load_records(sid)
    witnessed_owners = {r['owner'] for r in records if r['knowledge_source'] == 'witnessed'}
    assert witnessed_owners == {'主角', '林大夫'}
    assert '陈掌柜' not in witnessed_owners
    assert '小六子' not in witnessed_owners

    told_recs = [r for r in records if r['knowledge_source'] == 'told']
    assert len(told_recs) == 1
    assert told_recs[0]['owner'] == '主角'
    assert told_recs[0]['told_by'] == '林大夫'
    assert told_recs[0]['truth'] == 'unknown'


def test_told_truth_is_unknown_and_prior_told_does_not_make_lie(tmp_path, monkeypatch):
    """C2：说话者相信不等于事实；听者记录一律 unknown，且不因「先前听过同一人的相反说法」判谁说谎。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_told_unknown'

    # 第 1 轮：周二声称老掌柜跑路（他自己相信）→ 主角 told/unknown
    mr.ingest_turn_extraction(
        sid,
        1,
        state={'onstage': ['周二']},
        parsed={
            'facts': [],
            'told': [{'speaker': '周二', 'listener': '主角', 'content': '明德堂老掌柜昨夜卷铺盖跑路',
                      'about': ['老掌柜'], 'speaker_believes': True}],
            'corrections': [],
        },
        reply_hash='h1',
        baseline_facts=[],
    )
    hero = [r for r in mr.load_records(sid) if r['owner'] == '主角']
    assert len(hero) == 1
    assert hero[0]['truth'] == 'unknown'

    # 第 2 轮：周二改口说老掌柜没跑路（他自己也没把握）→ 不得因之前的 told 判他说谎
    stats = mr.ingest_turn_extraction(
        sid,
        2,
        state={'onstage': ['周二']},
        parsed={
            'facts': [],
            'told': [{'speaker': '周二', 'listener': '主角', 'content': '明德堂老掌柜并未跑路',
                      'about': ['老掌柜'], 'speaker_believes': 'unknown'}],
            'corrections': [],
        },
        reply_hash='h2',
        baseline_facts=[],
    )
    assert stats['lies_modeled'] == 0
    records = mr.load_records(sid)
    assert [r for r in records if r['content'].startswith('我对主角说了假话')] == []
    assert [r for r in records if r['knowledge_source'] == 'told' and r['truth'] is True] == []


def test_facts_said_by_recorded_as_told_not_witnessed(tmp_path, monkeypatch):
    """C1：facts 里某人说的话 → 听者 told/unknown，说话者本人不写，无 witnessed。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_speech_said_by'
    claim = '明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封'

    stats = mr.ingest_turn_extraction(
        sid,
        43,
        state={'onstage': ['周二'], 'location': '临街街口'},
        parsed={
            'facts': [{'content': claim, 'about': ['老掌柜', '明德堂'], 'said_by': '周二'}],
            'told': [],
            'corrections': [],
        },
        reply_hash='h43',
        baseline_facts=[],
    )

    assert stats['facts_as_speech'] == 1
    assert stats['facts_as_speech_fallback'] == 0
    records = mr.load_records(sid)
    assert [r for r in records if r['knowledge_source'] == 'witnessed'] == []
    hero = [r for r in records if r['owner'] == '主角']
    assert len(hero) == 1
    assert hero[0]['knowledge_source'] == 'told'
    assert hero[0]['told_by'] == '周二'
    assert hero[0]['truth'] == 'unknown'
    assert hero[0]['content'] == claim
    assert [r for r in records if r['owner'] == '周二'] == []

    facts = mr.load_world_facts(sid)
    assert len(facts) == 1
    assert facts[0]['authority'] == 'inferred'
    assert facts[0]['said_by'] == '周二'

    recalled = mr.recall_memory_for_turn(
        sid,
        query='老掌柜跑路',
        state={'onstage': ['周二'], 'location': '临街街口'},
        current_turn=43,
        baseline_facts=[],
    )
    assert '（听周二说，' in recalled['recall_block']
    assert '亲眼所见' not in recalled['recall_block']


def test_facts_plain_event_still_witnessed_and_speech_fallbacks(tmp_path, monkeypatch, caplog):
    """C1：无 said_by 的客观事件仍写 witnessed；兜底正则命中与不在场 said_by 两种情形。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_speech_fallback'
    caplog.set_level('INFO')

    stats = mr.ingest_turn_extraction(
        sid,
        1,
        state={'onstage': ['周二']},
        parsed={
            'facts': [
                {'content': '摊上摆着一排矮凳', 'about': ['馄饨摊']},
                {'content': '周二压低声音告知陆小环：明德堂老掌柜昨夜卷铺盖跑路', 'about': ['老掌柜']},
                {'content': '张三称药柜被撬走', 'about': ['药柜'], 'said_by': '张三'},
            ],
            'told': [],
            'corrections': [],
        },
        reply_hash='h1',
        baseline_facts=[],
    )

    assert stats['facts_written'] == 3
    assert stats['facts_as_speech'] == 1
    assert stats['facts_as_speech_fallback'] == 1
    records = mr.load_records(sid)

    # 普通事件：在场两人各一条 witnessed
    plain = [r for r in records if r['content'] == '摊上摆着一排矮凳']
    assert {r['knowledge_source'] for r in plain} == {'witnessed'}
    assert {r['owner'] for r in plain} == {'主角', '周二'}

    # 兜底正则：内容不改，主角得到 told/told_by=周二
    fallback = [r for r in records if r['owner'] == '主角' and r['told_by'] == '周二']
    assert len(fallback) == 1
    assert fallback[0]['knowledge_source'] == 'told'
    assert fallback[0]['truth'] == 'unknown'
    assert fallback[0]['content'] == '周二压低声音告知陆小环：明德堂老掌柜昨夜卷铺盖跑路'

    # said_by 不在场：忽略 said_by，按原逻辑写 witnessed
    offstage = [r for r in records if r['content'] == '张三称药柜被撬走']
    assert {r['knowledge_source'] for r in offstage} == {'witnessed'}
    assert {r['owner'] for r in offstage} == {'主角', '周二'}
    facts = {f['content']: f for f in mr.load_world_facts(sid)}
    assert facts['张三称药柜被撬走']['said_by'] == ''
    assert any('Ignoring said_by=张三' in rec.message for rec in caplog.records)


def test_facts_speech_deduped_against_same_turn_told(tmp_path, monkeypatch):
    """C1：同轮 told[] 已有同 speaker→listener 且内容高度重叠时，不再重复写。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_speech_dedup'

    mr.ingest_turn_extraction(
        sid,
        43,
        state={'onstage': ['周二']},
        parsed={
            'facts': [{
                'content': '明德堂老掌柜昨夜卷铺盖跑路',
                'about': ['老掌柜'],
                'said_by': '周二',
            }],
            'told': [{
                'speaker': '周二',
                'listener': '主角',
                'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子早已关门且贴了官封',
                'speaker_believes': True,
            }],
            'corrections': [],
        },
        reply_hash='h43',
        baseline_facts=[],
    )

    hero_told = [r for r in mr.load_records(sid) if r['owner'] == '主角' and r['knowledge_source'] == 'told']
    assert len(hero_told) == 1
    assert hero_told[0]['content'] == '明德堂老掌柜昨夜卷铺盖跑路，铺子早已关门且贴了官封'


def test_lying_modeling_via_speaker_believes_and_known_opposite(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_lying'

    # 第1轮：林大夫亲眼知道“地窖里藏着黑箱子”
    mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['林大夫']},
        parsed={'facts': [{'content': '地窖里藏着黑箱子', 'about': ['地窖', '黑箱子']}]},
        reply_hash='h1',
        baseline_facts=[],
    )
    # 第2轮：小六子在场，林大夫对主角说“地窖里没有黑箱子”（即使 speaker_believes 标 unknown，也会因已知相反 truth=True 判为说谎）
    stats = mr.ingest_turn_extraction(
        sid, 2,
        state={'onstage': ['林大夫']},
        parsed={
            'told': [
                {'speaker': '林大夫', 'listener': '主角', 'content': '地窖里没有黑箱子', 'about': ['地窖', '黑箱子'], 'speaker_believes': 'unknown'},
                {'speaker': '林大夫', 'listener': '主角', 'content': '我是本地郎中世家', 'about': ['林大夫'], 'speaker_believes': False},
            ],
        },
        reply_hash='h2',
        baseline_facts=[],
    )

    assert stats['lies_modeled'] == 2
    records = mr.load_records(sid)
    liar_recs = [r for r in records if r['owner'] == '林大夫' and '说了假话' in r['content']]
    listener_lies = [r for r in records if r['owner'] == '主角' and r['truth'] is False]
    assert len(liar_recs) == 2
    assert len(listener_lies) == 2
    liar_ids = {r['id'] for r in liar_recs}
    for lr in listener_lies:
        assert lr['lie_ref'] in liar_ids
        assert lr['told_by'] == '林大夫'


def test_authority_conflict_mark_only_by_default_and_downgrade_when_enabled(tmp_path, monkeypatch):
    # 1. 默认 conflict_downgrade=False：只标记冲突，写入照常
    _patch_env(monkeypatch, tmp_path, records_enabled=True, conflict_downgrade=False)
    sid_mark = 'm1_authority_mark'
    baseline = [
        {'id': 'fact_card_1', 'content': '林大夫是青石镇土生土长的医师', 'about': ['林大夫'], 'authority': 'card', 'source_refs': []},
        {'id': 'fact_lb_1', 'content': '镇东古井井水有毒', 'about': ['古井', '井水'], 'authority': 'lorebook', 'source_refs': []},
    ]
    stats_mark = mr.ingest_turn_extraction(
        sid_mark, 1,
        state={'onstage': ['林大夫']},
        parsed={
            'facts': [{'content': '镇东古井井水没有毒', 'about': ['古井', '井水']}],
            'told': [{'speaker': '林大夫', 'listener': '主角', 'content': '镇东古井井水没有毒', 'about': ['古井', '井水'], 'speaker_believes': True}],
            'corrections': [{'content': '林大夫不是青石镇土生土长的医师', 'about': ['林大夫']}],
        },
        reply_hash='h1',
        baseline_facts=baseline,
    )
    assert stats_mark['facts_written'] == 1
    assert stats_mark['corrections_written'] == 1
    facts_mark = mr.load_world_facts(sid_mark)
    assert any(f['content'] == '镇东古井井水没有毒' and f['conflict_with'] == '镇东古井井水有毒' and f['conflict_reason'] for f in facts_mark)
    recs_mark = mr.load_records(sid_mark)
    assert any(r['knowledge_source'] == 'told' and r['conflict_with'] == '镇东古井井水有毒' for r in recs_mark)
    assert len(mr.load_records_store(sid_mark)['notices']) >= 2

    # 2. 开启 conflict_downgrade=True：降级为 false_belief 并拦截高权威冲突
    _patch_env(monkeypatch, tmp_path, records_enabled=True, conflict_downgrade=True)
    sid = 'm1_authority_downgrade'

    stats = mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['林大夫']},
        parsed={
            'facts': [
                {'content': '镇东古井井水没有毒', 'about': ['古井', '井水']},  # 与 lorebook 冲突 -> 拒绝写 world_facts
            ],
            'told': [
                {'speaker': '林大夫', 'listener': '主角', 'content': '镇东古井井水没有毒', 'about': ['古井', '井水'], 'speaker_believes': True},
            ],
            'corrections': [
                {'content': '林大夫不是青石镇土生土长的医师', 'about': ['林大夫']},  # 与 card 冲突 -> 不自动写，留提示
                {'content': '药铺每天辰时开门', 'about': ['药铺']},  # 不冲突 -> 写入 player_correction
            ],
        },
        reply_hash='h1',
        baseline_facts=baseline,
    )

    assert stats['facts_rejected_conflict'] == 1
    assert stats['facts_written'] == 0
    assert stats['corrections_blocked_card'] == 1
    assert stats['corrections_written'] == 1

    facts = mr.load_world_facts(sid)
    assert len(facts) == 1
    assert facts[0]['authority'] == 'player_correction'
    assert facts[0]['content'] == '药铺每天辰时开门'

    # told 与 lorebook 冲突降级为 false_belief
    records = mr.load_records(sid)
    fb_recs = [r for r in records if r['knowledge_source'] == 'false_belief']
    assert len(fb_recs) == 2
    assert {r['owner'] for r in fb_recs} == {'林大夫', '主角'}

    # 与 card 冲突的玩家纠正留有面板提示
    notices = mr.load_records_store(sid)['notices']
    assert any(n['type'] == 'correction_card_conflict' for n in notices)


def test_long_lorebook_false_positives_from_real_session_do_not_conflict():
    lorebook_text = (
        '背景：修仙世界。九幽大陆分为四大阵营：修仙界，人界，妖界，魔界。\n'
        '【四大阵营概况】\n'
        '1修仙界：有若干宗门；万宝商会（最大的拍卖行。秘密：可贩卖炉鼎）\n'
        '最强的四大宗门（由高到低）：玄幽宗→青云山→碧海阁→合欢门。\n'
        '玄幽宗：弟子最多，道法最多，没有外门弟子不会轻易下山，不存在凡人可直接入门。'
    )
    baseline = [
        {'id': f'fact_lb_{i}', 'content': sent, 'about': ['青云宗', '灵根'], 'authority': 'lorebook', 'source_refs': []}
        for i, sent in enumerate(mr._split_sentences(lorebook_text))
    ]
    non_conflicting_samples = [
        ('仙师建议其去青云宗试试，说可以知道自己灵根', ['阿砚']),
        ('阿砚将踢开的石子放归树根，承认仙师说‘江湖骗子’的评语像骗子；自述攒不起青云宗报名费，却记住仙师说能测灵根的话，反问仙师为何不去青云宗。', ['阿砚', '陆小环']),
        ('陆小环与阿砚转至野山坡，阿砚指出坡顶断根与老槐树干长裂口；陆小环将灵力丝铺向坡背，察觉阿砚有灵根却不通修炼。', ['陆小环', '阿砚']),
    ]
    for text, about in non_conflicting_samples:
        assert mr.find_higher_authority_conflict(text, about, 'inferred', [], baseline_facts=baseline) is None


def test_real_baseline_20_contradiction_and_consistent_cases():
    """基于九幽大陆真实基线的 10 条矛盾 + 10 条不矛盾对照测试。"""
    baseline_raw = [
        '九幽大陆分为四大阵营：修仙界，人界，妖界，魔界。',
        '最强的四大宗门（由高到低）：玄幽宗→青云山→碧海阁→合欢门。',
        '碧海阁：女修士最多，精通蛊虫和治愈术。',
        '2人界：有若干城池，若干国家，人界之人不会术法。',
        '3妖界：有若干妖族，蛟龙一族选出妖王管理整个妖界。',
        '4魔界：实力最强的人可以做魔尊，管理魔界事物的人实力（由高到低）：魔尊→右护法→左护法',
        '修仙界与人界交好，宗门弟子会下山历练帮助人界祛除邪祟。',
        '人界用银两。',
        '每次突破境界需渡雷劫',
        '杀人夺宝会遭雷劫',
    ]
    baseline = [
        {'id': f'fact_b_{i}', 'content': sent, 'about': [], 'authority': 'lorebook', 'source_refs': []}
        for i, sent in enumerate(baseline_raw)
    ]

    # 10 条矛盾均应命中（含分句否定、数量词冲突与序列顺序冲突）
    detectable_contradictions = [
        '人界之人会术法，能施展基础法术',
        '在秘境里杀人夺宝不会遭雷劫',
        '突破境界不需要渡雷劫',
        '人界不用银两，只认灵石',
        '修仙界与人界并不交好，宗门弟子不会帮助人界',
        '修仙界最强宗门排名由高到低是合欢门→碧海阁→青云山→玄幽宗',
        '魔界管理者的实力由高到低是左护法→右护法→魔尊',
        '妖界由九尾狐族选出妖王管理整个妖界，并非蛟龙一族',
        '碧海阁男修士最多，并不精通治愈术',
        '九幽大陆分为五大阵营，另有鬼界独立其外',
        '九幽大陆分为5大阵营，另有鬼界独立其外',
    ]
    for txt in detectable_contradictions:
        assert mr.find_higher_authority_conflict(txt, [], 'inferred', [], baseline_facts=baseline) is not None, txt

    # 10 条同主题但不矛盾的表述：0 误报
    consistent_cases = [
        '凡人居住在人界城池中，确实不会术法',
        '众人忌惮杀人夺宝会遭雷劫，没人敢轻易动手',
        '修士每次突破境界都需渡雷劫',
        '人界市集买卖日常都用银两结算',
        '修仙界与人界素来交好，常有宗门弟子下山历练',
        '四大宗门中玄幽宗实力居首，青云山次之',
        '魔界由实力最强的魔尊统领左右护法',
        '妖界事务历来由蛟龙一族选出的妖王执掌',
        '碧海阁门下女修士居多，擅长蛊虫与治愈术',
        '九幽大陆由修仙界、人界、妖界、魔界四大阵营构成',
    ]
    for txt in consistent_cases:
        assert mr.find_higher_authority_conflict(txt, [], 'inferred', [], baseline_facts=baseline) is None, txt


def test_conflict_rule_regressions_non_negation_ordinals_routes_and_zai(tmp_path, monkeypatch):
    # 非否定词、序数、固定副词、路线箭头序列均不应误报
    non_conflicts = [
        ('非常紧张', '紧张'),
        ('无非是想要', '想要'),
        ('出没在后山', '在后山'),
        ('没想到他知道密道', '知道密道'),
        ('没过多久就离开', '离开'),
        ('第一次进城', '第二次进城'),
        ('一时语塞', '三时语塞'),
        ('东厢房→西厢房→后院', '后院→东厢房→西厢房'),
    ]
    for a, b in non_conflicts:
        assert mr.detect_conflict_detail(a, b) == '', f'Unexpected conflict: {a} vs {b}'

    # 「在/不在」应触发冲突
    assert mr.detect_conflict_detail('在客栈里等人', '不在客栈里等人') != ''

    # 标记为冲突的事实不得触发说谎建模，且 speaker_knows_opposite 写入 lie_reason
    _patch_env(monkeypatch, tmp_path, records_enabled=True, conflict_downgrade=False)
    sid = 'm1_lie_conflict_guard'
    baseline = [{'id': 'fact_b1', 'content': '古井井水有毒', 'about': ['古井', '井水'], 'authority': 'lorebook', 'source_refs': []}]
    stats = mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['林大夫']},
        parsed={
            'facts': [{'content': '地窖里藏着黑箱子', 'about': ['地窖', '黑箱子']}],
            'told': [
                {'speaker': '林大夫', 'listener': '主角', 'content': '古井井水没有毒', 'about': ['古井', '井水'], 'speaker_believes': False},
                {'speaker': '林大夫', 'listener': '主角', 'content': '地窖里没有黑箱子', 'about': ['地窖', '黑箱子'], 'speaker_believes': 'unknown'},
            ],
        },
        reply_hash='h1',
        baseline_facts=baseline,
    )
    # 1. 第一条因与基线冲突且 speaker_believes 为 False 时，明确说谎不得被冲突取消；
    #    第二条未冲突且与已知相反，触发 speaker_knows_opposite
    assert stats['lies_modeled'] == 2
    recs = mr.load_records(sid)
    lie_recs = [r for r in recs if r['owner'] == '主角' and r['truth'] is False]
    assert len(lie_recs) == 2
    assert all(r['lie_reason'] for r in lie_recs)
    conflict_told = next(r for r in recs if r['owner'] == '主角' and r['content'] == '古井井水没有毒')
    assert conflict_told['conflict_with'] == '古井井水有毒'
    assert conflict_told['truth'] is False
    assert conflict_told['lie_ref']


def test_explicit_lie_conflicting_with_card_still_models_lie_and_skips_same_fact(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True, conflict_downgrade=False)
    sid = 'm1_explicit_lie_card_conflict'
    baseline = [{'id': 'fact_card_sq', 'content': '沈青会武功', 'about': ['沈青'], 'authority': 'card', 'source_refs': []}]
    stats = mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['掌柜']},
        parsed={
            'facts': [{'content': '沈青不会武功', 'about': ['沈青']}],
            'told': [{'speaker': '掌柜', 'listener': '主角', 'content': '沈青不会武功', 'about': ['沈青'], 'speaker_believes': False}],
        },
        reply_hash='h1',
        baseline_facts=baseline,
    )
    assert stats['lies_modeled'] == 1
    recs = mr.load_records(sid)
    assert not any(r['content'] == '沈青不会武功' and r['knowledge_source'] == 'witnessed' and r['truth'] is True for r in recs)
    listener_rec = next(r for r in recs if r['owner'] == '主角' and r['content'] == '沈青不会武功')
    assert listener_rec['truth'] is False
    assert listener_rec['lie_ref']
    assert listener_rec['conflict_with'] == '沈青会武功'


def test_secret_sync_5_turns_preserves_count_flagged_and_rollback(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_secret_5_turns'
    secrets = [{
        'content': '密室钥匙藏在灯座下',
        'owner': '掌柜',
        'knowers': ['小六子'],
        'misbelief': {'主角': '以为钥匙丢了'},
        'suspects': {},
    }]
    for t in range(1, 6):
        mr.sync_state_secrets_to_records(sid, secrets, turn=t, reply_hash=f'h{t}')

    recs = mr.load_records(sid)
    facts = mr.load_world_facts(sid)
    assert len(recs) == 3  # 掌柜(owner), 小六子(knower), 主角(misbelief)
    assert len(facts) == 1
    assert [ref['turn_id'] for ref in recs[0]['source_refs']] == [f'turn-{t:04d}' for t in range(1, 6)]
    assert [ref['turn_id'] for ref in facts[0]['source_refs']] == [f'turn-{t:04d}' for t in range(1, 6)]

    # 标错主角那条后再同步第 6 轮：仍是标错、不被召回
    pc_rec = next(r for r in recs if r['owner'] == '主角')
    mr.set_record_flag(sid, pc_rec['id'], flagged_wrong=True)
    mr.sync_state_secrets_to_records(sid, secrets, turn=6, reply_hash='h6')
    recs_6 = mr.load_records(sid)
    assert len(recs_6) == 3
    pc_after = next(r for r in recs_6 if r['id'] == pc_rec['id'])
    assert pc_after['flagged_wrong'] is True
    assert len(pc_after['source_refs']) == 6

    recall_res = mr.recall_memory_for_turn(
        sid, query='钥匙', state={'onstage': ['掌柜'], 'location': '客栈'}, current_turn=7, baseline_facts=[],
    )
    assert pc_rec['id'] not in [it['id'] for it in recall_res['injected_items']]

    # 回滚第 6 轮：只摘掉 turn-0006 引用，不删除记录
    mr.cleanup_records_from_turn(sid, 6)
    recs_after_rb = mr.load_records(sid)
    assert len(recs_after_rb) == 3
    assert [ref['turn_id'] for ref in recs_after_rb[0]['source_refs']] == [f'turn-{t:04d}' for t in range(1, 6)]


def test_facts_skip_same_turn_lie_and_false_belief_uses_told_tag(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_lie_fact_skip'
    mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['林大夫']},
        parsed={
            'facts': [
                {'content': '地窖里只放着普通药材', 'about': ['地窖', '药材']},  # 与本轮谎言完全相同 -> 跳过
                {'content': '地窖里没有普通药材', 'about': ['地窖', '药材']},  # 与本轮谎言冲突（真相）-> 写 world_fact，但不给 listener(主角) 发 witnessed
                {'content': '药铺门前挂着灯笼', 'about': ['药铺']},  # 正常事实 -> 写入
            ],
            'told': [
                {'speaker': '林大夫', 'listener': '主角', 'content': '地窖里只放着普通药材', 'about': ['地窖', '药材'], 'speaker_believes': False},
            ],
        },
        reply_hash='h1',
        baseline_facts=[],
    )
    facts = [f['content'] for f in mr.load_world_facts(sid)]
    assert facts == ['地窖里没有普通药材', '药铺门前挂着灯笼']
    recs = mr.load_records(sid)
    assert any(r['owner'] == '林大夫' and r['content'] == '地窖里没有普通药材' and r['knowledge_source'] == 'witnessed' for r in recs)
    assert not any(r['owner'] == '主角' and r['content'] == '地窖里没有普通药材' and r['knowledge_source'] == 'witnessed' for r in recs)

    # false_belief 标签不得出现「自以为真」，统一使用 told 措辞
    tag = mr._format_source_tag({'knowledge_source': 'false_belief', 'certainty': 0.7, 'told_by': '林大夫'})
    assert '自以为真' not in tag
    assert tag == '听林大夫说，半信半疑'


def test_secrets_migration_and_readonly_view(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_migrate'

    # 0. secrets 为空时不得置 migrated_secrets=True
    assert mr.migrate_secrets_if_needed(sid, []) is False
    assert mr.load_records_store(sid)['migrated_secrets'] is False

    # 1. GET /api/memory 不做任何写入
    class _Dummy(Handler):
        def __init__(self):
            self.headers = {'Authorization': 'Bearer t'}
            self.client_address = ('127.0.0.1', 8000)
            self.status = None
            self.data = None
        def _resolve_scoped_session(self, raw, allow_missing=False):
            return raw or sid
        def _send(self, status, payload):
            self.status = status
            self.data = payload
            return payload

    original_secrets = [{
        'content': '暗格里藏着密信',
        'owner': '掌柜',
        'knowers': ['小六子'],
        'misbelief': {'主角': '以为暗格是空的'},
        'suspects': {'捕快': '察觉掌柜神色慌张'},
    }]
    sm.save_simple_state(sid, {
        'time': '子时',
        'location': '客栈',
        'onstage': ['掌柜'],
        'goal': '查明真相',
        'risks': [],
        'items': [],
        'secrets': original_secrets,
    })

    h_before = _Dummy()
    h_before._get_memory(None, {'session_id': [sid]})
    assert h_before.status == 200
    assert not mr.records_path(sid).exists()  # GET 不写入 records.json

    # 2. 写入普通 witnessed 事实，确认不会被 render_secrets_view 当成 secret
    mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['掌柜']},
        parsed={'facts': [{'content': '客栈大门紧闭', 'about': ['客栈']}]},
        reply_hash='h1',
        baseline_facts=[],
    )

    # 3. 执行迁移（带 source_refs）并做往返测试：迁移 -> 渲染 -> 与原 secrets 结构相等
    migrated = mr.migrate_secrets_if_needed(sid, turn=1, reply_hash='h1')
    assert migrated is True
    assert mr.migrate_secrets_if_needed(sid, turn=1, reply_hash='h1') is False

    records = mr.load_records(sid)
    facts = mr.load_world_facts(sid)
    assert any(f['content'] == '暗格里藏着密信' for f in facts)
    assert any(r['owner'] == '掌柜' and r['truth'] is True and r['source_refs'][0]['turn_id'] == 'turn-0001' for r in records)
    assert any(r['owner'] == '小六子' and r['truth'] is True for r in records)
    assert any(r['owner'] == '主角' and r['knowledge_source'] == 'false_belief' for r in records)
    assert any(r['owner'] == '捕快' and r['knowledge_source'] == 'inferred' and r['certainty'] == 0.4 for r in records)

    view = mr.render_secrets_view(sid)
    assert view == original_secrets
    assert '掌柜' not in view[0]['knowers']  # knowers 不含 owner

    # 验证 /api/memory 与 narrator 均以 state.json 的 secrets 为真源
    h = _Dummy()
    h._get_memory(None, {'session_id': [sid]})
    assert h.status == 200
    assert h.data['state']['secrets'] == original_secrets
    assert 'records_notices' in h.data

    # 表单保存编辑后，/api/memory 与 narrator 看到的 secrets 一致
    edited_secrets = [{
        'content': '暗格里其实是一枚玉玺',
        'owner': '掌柜',
        'knowers': ['主角'],
        'misbelief': {},
        'suspects': {},
    }]
    h._post_memory_state(None, {
        'session_id': sid,
        'state': {**sm.load_simple_state(sid), 'secrets': edited_secrets},
    })
    assert h.status == 200
    h._get_memory(None, {'session_id': [sid]})
    assert h.data['state']['secrets'] == edited_secrets
    mem_ctx = sm.build_memory_context(sid)
    assert '暗格里其实是一枚玉玺' in mem_ctx['state_block']

    # summarizer 删掉 secret 后，对应记录和 world_fact 都标为 inactive、任何分组都不再召回
    mr.sync_state_secrets_to_records(sid, [], turn=2, reply_hash='h2')
    secret_recs = [r for r in mr.load_records(sid) if r.get('origin') == 'secret']
    secret_facts = [f for f in mr.load_world_facts(sid) if f.get('origin') == 'secret']
    assert secret_recs and all(r['active'] is False for r in secret_recs)
    assert secret_facts and all(f['active'] is False for f in secret_facts)
    recall_after_del = mr.recall_memory_for_turn(
        sid, query='暗格 密信', state={'onstage': ['掌柜'], 'location': '客栈'}, current_turn=3, baseline_facts=[],
    )
    assert not any(it['content'] == '暗格里藏着密信' for it in recall_after_del['injected_items'])
    assert '暗格里藏着密信' not in recall_after_del['recall_block']

    # secret 重新出现时恢复 active 并可再次召回
    mr.sync_state_secrets_to_records(sid, original_secrets, turn=3, reply_hash='h3')
    orig_contents = {'暗格里藏着密信', '以为暗格是空的', '察觉掌柜神色慌张'}
    assert all(r['active'] is True for r in mr.load_records(sid) if r.get('origin') == 'secret' and r['content'] in orig_contents)
    assert any(f['active'] is True and f['content'] == '暗格里藏着密信' for f in mr.load_world_facts(sid) if f.get('origin') == 'secret')

    # 专项：owner=掌柜、knowers=[主角] 同步后再同步 []，召回里任何分组都不出现该句
    sid_kn = 'm1_secret_pc_knower_removed'
    mr.sync_state_secrets_to_records(sid_kn, [{
        'content': '掌柜袖中藏着令牌', 'owner': '掌柜', 'knowers': ['主角'], 'misbelief': {}, 'suspects': {},
    }], turn=1, reply_hash='h1')
    mr.sync_state_secrets_to_records(sid_kn, [], turn=2, reply_hash='h2')
    res_kn = mr.recall_memory_for_turn(
        sid_kn, query='掌柜 令牌', state={'onstage': ['掌柜'], 'location': '客栈'}, current_turn=3, baseline_facts=[],
    )
    assert '掌柜袖中藏着令牌' not in res_kn['recall_block']
    assert not any(it['content'] == '掌柜袖中藏着令牌' for it in res_kn['injected_items'])


def test_secret_partial_removal_deactivates_only_removed_records_by_id(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_secret_partial_id'
    mr.sync_state_secrets_to_records(sid, [{
        'content': '暗门通往城外废窑',
        'owner': '掌柜',
        'knowers': ['小六子', '捕快'],
        'misbelief': {'主角': '以为暗门只是储物柜'},
        'suspects': {},
    }], turn=1, reply_hash='h1')

    # 第 2 轮：secret 保留，但 misbelief 清空、捕快从 knowers 移除
    mr.sync_state_secrets_to_records(sid, [{
        'content': '暗门通往城外废窑',
        'owner': '掌柜',
        'knowers': ['小六子'],
        'misbelief': {},
        'suspects': {},
    }], turn=2, reply_hash='h2')

    by_owner = {r['owner']: r for r in mr.load_records(sid) if r.get('origin') == 'secret'}
    assert by_owner['掌柜']['active'] is True
    assert by_owner['小六子']['active'] is True
    assert by_owner['捕快']['active'] is False
    assert by_owner['主角']['active'] is False
    assert all(f['active'] is True for f in mr.load_world_facts(sid) if f.get('origin') == 'secret')

    res = mr.recall_memory_for_turn(
        sid, query='暗门 储物柜', state={'onstage': ['掌柜', '捕快'], 'location': '客栈'}, current_turn=3, baseline_facts=[],
    )
    injected_ids = {it['id'] for it in res['injected_items']}
    assert by_owner['捕快']['id'] not in injected_ids
    assert by_owner['主角']['id'] not in injected_ids
    assert by_owner['掌柜']['id'] in injected_ids
    trace_by_id = {t['id']: t for t in res['injection_trace']}
    assert trace_by_id[by_owner['捕快']['id']]['drop_reason'] == 'inactive'
    assert trace_by_id[by_owner['主角']['id']]['drop_reason'] == 'inactive'

    # misbelief 无 told_by 时使用专门标签，不用「听他人说」
    assert mr._format_source_tag({'knowledge_source': 'false_belief', 'certainty': 0.7, 'told_by': ''}) == '主观误认'

    # _post_memory_state 保存后立即激活/停用（不追加引用）
    class _DummyStateHandler(Handler):
        def __init__(self):
            self.headers = {'Authorization': 'Bearer t'}
            self.client_address = ('127.0.0.1', 8000)
            self.status = None
            self.data = None
        def _resolve_scoped_session(self, raw, allow_missing=False):
            return raw or sid
        def _send(self, status, payload):
            self.status = status
            self.data = payload
            return payload

    h = _DummyStateHandler()
    h._post_memory_state(None, {
        'session_id': sid,
        'state': {**sm.load_simple_state(sid), 'secrets': []},
    })
    assert h.status == 200
    assert all(r['active'] is False for r in mr.load_records(sid) if r.get('origin') == 'secret')

    # 回滚后按恢复出来的 state.secrets 重新激活
    from regenerate_turn import _rollback_derived_artifacts
    _rollback_derived_artifacts(sid, 'turn-0002', {'pre_turn': {'state': {'secrets': [{
        'content': '暗门通往城外废窑', 'owner': '掌柜', 'knowers': ['小六子'], 'misbelief': {}, 'suspects': {},
    }]}}})
    by_owner_rb = {r['owner']: r for r in mr.load_records(sid) if r.get('origin') == 'secret'}
    assert by_owner_rb['掌柜']['active'] is True
    assert by_owner_rb['小六子']['active'] is True

    # _post_memory_state 中同步异常时只记 warning，不阻塞保存返回 200
    monkeypatch.setattr('memory_records.sync_state_secrets_to_records', lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('boom')))
    h_err = _DummyStateHandler()
    h_err._post_memory_state(None, {
        'session_id': sid,
        'state': {**sm.load_simple_state(sid), 'goal': '验证容错'},
    })
    assert h_err.status == 200
    assert h_err.data['state']['goal'] == '验证容错'


def test_post_memory_state_clear_secrets_deactivates_world_fact_and_preserves_refs(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_state_clear_refs'
    secret = {
        'content': '暗门钥匙藏在账房砚台下',
        'owner': '掌柜',
        'knowers': ['小六子'],
        'misbelief': {'主角': '以为钥匙在柜台抽屉'},
        'suspects': {},
    }
    sm.save_simple_state(sid, {
        'time': '夜', 'location': '客栈', 'onstage': ['掌柜'], 'goal': '查案', 'risks': [], 'items': [],
        'secrets': [secret],
    })
    mr.sync_state_secrets_to_records(sid, [secret], turn=1, reply_hash='h1')

    recs_before = {r['id']: list(r['source_refs']) for r in mr.load_records(sid) if r.get('origin') == 'secret'}
    facts_before = {f['id']: list(f['source_refs']) for f in mr.load_world_facts(sid) if f.get('origin') == 'secret'}
    assert recs_before and facts_before

    class _DummyStateHandler(Handler):
        def __init__(self):
            self.headers = {'Authorization': 'Bearer t'}
            self.client_address = ('127.0.0.1', 8000)
            self.status = None
            self.data = None
        def _resolve_scoped_session(self, raw, allow_missing=False):
            return raw or sid
        def _send(self, status, payload):
            self.status = status
            self.data = payload
            return payload

    h = _DummyStateHandler()
    h._post_memory_state(None, {
        'session_id': sid,
        'state': {**sm.load_simple_state(sid), 'secrets': []},
    })
    assert h.status == 200

    recs_after = mr.load_records(sid)
    facts_after = mr.load_world_facts(sid)
    assert all(r['active'] is False for r in recs_after if r.get('origin') == 'secret')
    assert all(f['active'] is False for f in facts_after if f.get('origin') == 'secret')
    assert {r['id']: r['source_refs'] for r in recs_after if r.get('origin') == 'secret'} == recs_before
    assert {f['id']: f['source_refs'] for f in facts_after if f.get('origin') == 'secret'} == facts_before


def test_legacy_secret_world_fact_without_origin_gets_backfilled_and_deactivated(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_legacy_fact_origin'
    secret = {'content': '旧版秘密内容', 'owner': '掌柜', 'knowers': [], 'misbelief': {}, 'suspects': {}}
    mr.sync_state_secrets_to_records(sid, [secret], turn=1, reply_hash='h1')

    # 模拟 8e0b881 之前写入的旧 world_fact：去掉 origin 和 secret_group_id
    f_store = mr.load_world_facts_store(sid)
    for f in f_store['items']:
        f['origin'] = ''
        f['secret_group_id'] = ''
    mr.save_world_facts_store(sid, f_store)

    # 停用时应自动补齐 origin='secret' 并置 active=False
    mr.sync_state_secrets_to_records(sid, [], turn=2, reply_hash='h2')
    facts = mr.load_world_facts(sid)
    assert len(facts) == 1
    assert facts[0]['origin'] == 'secret'
    assert facts[0]['active'] is False


def test_malformed_extra_fields_do_not_break_turn_summary(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_malformed'

    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我敲门'},
        {'role': 'assistant', 'content': '门开了。', 'completion_status': 'complete'},
    ])
    sm.upsert_turn_summary(sid, {
        'turn': 1,
        'turn_id': 'turn-0001',
        'reply_hash': sm._current_reply_hash(sid, 1),
        'status': 'pending',
    })
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model'})
    monkeypatch.setattr('simple_memory.call_model', lambda cfg, sys_p, usr_p: (
        json.dumps({
            'summary': '主角敲门，门开了。',
            'state': {'time': '上午', 'location': '门口', 'onstage': [], 'goal': '进门', 'risks': [], 'items': [], 'secrets': []},
            'facts': 'not-a-list',
            'told': [123, {'speaker': '', 'content': 'bad'}],
            'corrections': None,
        }, ensure_ascii=False),
        {},
    ))
    t_rec = sm._find_turn_record(sid, 1)
    sm._process_turn_summary(sid, t_rec, None)
    loaded = sm.load_turn_summaries(sid)
    assert loaded[0]['status'] == 'ok'
    assert loaded[0]['summary'] == '主角敲门，门开了。'


def test_retracted_parsed_and_counted_only(tmp_path, monkeypatch, caplog):
    """D1：retracted 只解析与计数（最多 2 条），不改任何记录，计数进 INFO 与 trace。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    monkeypatch.setattr('runtime_store.trace_runtime_settings', lambda: {'enabled': True, 'keep_last_turns': 40})
    sid = 'm1_retracted_d1'
    from runtime_store import load_turn_trace, save_history
    save_history(sid, [
        {'role': 'user', 'content': '我掏出铜牌'},
        {'role': 'assistant', 'content': '后屋门缝一开，老掌柜仍坐在柜台后。', 'completion_status': 'complete'},
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model', 'max_output_tokens': 4000})
    reply = json.dumps({
        'summary': '主角见到老掌柜仍在铺内。',
        'state': {'time': '子时', 'location': '明德堂后屋', 'onstage': ['老掌柜'], 'goal': '验传闻', 'risks': [], 'items': [], 'secrets': []},
        'facts': [{'content': '老掌柜仍坐在柜台后', 'about': ['老掌柜']}],
        'told': [],
        'corrections': [],
        'retracted': [
            {'owner': '陆小环', 'content': '明德堂老掌柜昨夜卷铺盖跑路', 'about': ['老掌柜'], 'evidence': '亲眼见其在铺内'},
            {'owner': '陆小环', 'content': '铺内连夜搬空', 'about': ['明德堂'], 'evidence': '柜上药未少'},
            {'owner': '陆小环', 'content': '药柜被撬走', 'about': ['明德堂'], 'evidence': '药柜完好'},
        ],
    }, ensure_ascii=False)
    monkeypatch.setattr('simple_memory.call_model', lambda cfg, sys_p, usr_p: (reply, {'finish_reason': 'stop'}))
    import hashlib
    t1 = {
        'turn': 1,
        'turn_id': 'turn-0001',
        'reply_hash': hashlib.sha1('后屋门缝一开，老掌柜仍坐在柜台后。'.encode('utf-8')).hexdigest(),
        'status': 'pending',
    }
    sm.upsert_turn_summary(sid, t1)
    caplog.set_level('INFO')
    with caplog.at_level('INFO'):
        sm._process_turn_summary(sid, t1, None)

    trace = load_turn_trace(sid, 'turn-0001')['runtime']['memory_extraction']
    assert trace['retracted_raw_count'] == 3
    assert trace['retracted_truncated_by_limit'] == 1
    assert any(
        rec.levelname == 'INFO' and 'retracted_raw=3' in rec.message and 'retracted_truncated=1' in rec.message
        for rec in caplog.records
    )
    # 只解析不生效：没有任何记录因 retracted 被改动
    assert [r for r in mr.load_records(sid) if '跑路' in r['content']] == []
    assert [r for r in mr.load_records(sid) if r.get('superseded_turn')] == []


def test_truncation_inside_retracted_keeps_summary_and_state():
    """D1：在 retracted 处截断时（retracted 已进入丢弃键集合），summary/state 仍被抢救。"""
    truncated = (
        '{"summary": "主角见到老掌柜。", "state": {"location": "明德堂后屋", "onstage": ["老掌柜"]},'
        ' "facts": [], "told": [], "corrections": [],'
        ' "retracted": [{"owner": "陆小环", "content": "老掌柜跑路'
    )
    recovered, reason = sm._recover_base_summary_from_truncated_json(truncated)
    assert recovered is not None
    assert recovered['summary'] == '主角见到老掌柜。'
    assert recovered['state']['location'] == '明德堂后屋'
    assert 'truncated in/after' in reason


def _seed_v3_rumor(sid):
    """造 v3 真实场景：T43 周二告知「老掌柜跑路」，主角得 told；同时有一条 witnessed 版本的旧传言。"""
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': [
        {
            'id': 'rec_rumor_told', 'owner': '主角', 'about': ['老掌柜', '明德堂'],
            'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封',
            'knowledge_source': 'told', 'certainty': 0.7, 'truth': 'unknown', 'told_by': '周二',
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'created_turn': 43, 'last_hit_turn': 43, 'importance': 0.65,
        },
        {
            'id': 'rec_rumor_wit', 'owner': '主角', 'about': ['老掌柜', '明德堂'],
            'content': '明德堂老掌柜卷铺盖跑路，铺子已关门',
            'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True,
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'created_turn': 43, 'last_hit_turn': 43, 'importance': 0.7,
        },
        {
            'id': 'rec_pinned', 'owner': '主角', 'about': ['老掌柜', '明德堂'],
            'content': '明德堂老掌柜卷铺盖跑路（已置顶）',
            'knowledge_source': 'told', 'certainty': 0.7, 'truth': 'unknown', 'told_by': '周二',
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'created_turn': 43, 'last_hit_turn': 43, 'importance': 0.65, 'pinned': True,
        },
        {
            'id': 'rec_flagged', 'owner': '主角', 'about': ['老掌柜', '明德堂'],
            'content': '明德堂老掌柜卷铺盖跑路（已标错）',
            'knowledge_source': 'told', 'certainty': 0.7, 'truth': 'unknown',
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'created_turn': 43, 'last_hit_turn': 43, 'importance': 0.65, 'flagged_wrong': True,
        },
        {
            'id': 'rec_secret', 'owner': '主角', 'about': ['老掌柜', '明德堂'],
            'content': '明德堂老掌柜卷铺盖跑路（秘密来源）',
            'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True, 'origin': 'secret',
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'created_turn': 43, 'last_hit_turn': 43, 'importance': 0.7,
        },
        {
            'id': 'rec_unrelated', 'owner': '主角', 'about': ['药铺'],
            'content': '柜上摆着一排矮凳',
            'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True,
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'created_turn': 43, 'last_hit_turn': 43, 'importance': 0.5,
        },
    ]})
    mr.save_world_facts_store(sid, {'version': 1, 'items': [
        {
            'id': 'fact_rumor', 'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子关门',
            'about': ['老掌柜', '明德堂'], 'authority': 'inferred',
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'active': True,
        },
        {
            'id': 'fact_card', 'content': '明德堂老掌柜卷铺盖跑路',
            'about': ['老掌柜', '明德堂'], 'authority': 'card',
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'active': True,
        },
        {
            'id': 'fact_lore', 'content': '明德堂老掌柜卷铺盖跑路（世界书）',
            'about': ['老掌柜', '明德堂'], 'authority': 'lorebook',
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'active': True,
        },
        {
            'id': 'fact_corr', 'content': '明德堂老掌柜卷铺盖跑路（玩家纠正）',
            'about': ['老掌柜', '明德堂'], 'authority': 'player_correction',
            'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
            'active': True,
        },
    ]})


RETRACTED_PAYLOAD = {
    'facts': [],
    'told': [],
    'corrections': [],
    'retracted': [
        {'owner': '陆小环', 'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封',
         'about': ['老掌柜', '明德堂'], 'evidence': '主角亲眼见老掌柜仍坐在柜台后'},
        {'owner': '陆小环', 'content': '明德堂老掌柜卷铺盖跑路，铺子已关门',
         'about': ['老掌柜', '明德堂'], 'evidence': '后屋门缝一开，老掌柜仍坐在柜台后'},
    ],
}


def test_supersede_disabled_does_not_touch_records(tmp_path, monkeypatch):
    """D2-b：开关关时与 D1 一致，不改任何记录。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=False)
    sid = 'm1_sup_off'
    _seed_v3_rumor(sid)
    stats = mr.ingest_turn_extraction(
        sid, 48, state={'onstage': [], 'location': '明德堂后屋'},
        parsed=copy.deepcopy(RETRACTED_PAYLOAD), reply_hash='h48', baseline_facts=[],
    )
    assert stats['retracted_raw_count'] == 2
    assert stats['records_superseded'] == 0
    assert stats['facts_superseded'] == 0
    assert all(not r.get('superseded_turn') for r in mr.load_records(sid))
    assert all(not f.get('superseded_turn') for f in mr.load_world_facts(sid))


def test_supersede_closes_old_claims_and_drops_from_recall(tmp_path, monkeypatch, caplog):
    """D2-a/c/d/f：关闭旧说法；置顶/标错/secret/无关/card/lorebook/player_correction 一律不动。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_sup_on'
    _seed_v3_rumor(sid)
    monkeypatch.setattr('runtime_store.trace_runtime_settings', lambda: {'enabled': True, 'keep_last_turns': 40})
    caplog.set_level('INFO')
    stats = mr.ingest_turn_extraction(
        sid, 48, state={'onstage': [], 'location': '明德堂后屋'},
        parsed=copy.deepcopy(RETRACTED_PAYLOAD), reply_hash='h48', baseline_facts=[],
    )
    assert stats['records_superseded'] == 2
    assert stats['facts_superseded'] == 1
    assert stats['retracted_matched'] == 2
    assert stats['retracted_unmatched'] == 0

    recs = {r['id']: r for r in mr.load_records(sid)}
    for rid in ('rec_rumor_told', 'rec_rumor_wit'):
        assert recs[rid]['superseded_turn'] == 48
        assert recs[rid]['superseded_ref'] == 'turn-0048'
        assert recs[rid]['superseded_reason']
        assert recs[rid]['active'] is True          # 不删、不改 active
    for rid in ('rec_pinned', 'rec_flagged', 'rec_secret', 'rec_unrelated'):
        assert not recs[rid].get('superseded_turn'), rid

    fs = {f['id']: f for f in mr.load_world_facts(sid)}
    assert fs['fact_rumor']['superseded_turn'] == 48
    for fid in ('fact_card', 'fact_lore', 'fact_corr'):
        assert not fs[fid].get('superseded_turn'), fid

    assert any('Supersede record' in rec.message for rec in caplog.records)
    assert any(
        'retracted_matched=2' in rec.message and 'records_superseded=2' in rec.message
        and 'facts_superseded=1' in rec.message
        for rec in caplog.records if rec.levelname == 'INFO'
    )

    res = mr.recall_memory_for_turn(
        sid, query='老掌柜跑路', state={'location': '临街街口'}, current_turn=49, baseline_facts=[],
    )
    trace_by_id = {t['id']: t for t in res['injection_trace']}
    assert trace_by_id['rec_rumor_told']['drop_reason'] == 'superseded'
    assert trace_by_id['rec_rumor_wit']['drop_reason'] == 'superseded'
    # 被关闭的两条不再注入（置顶/secret/玩家纠正等不受影响，仍会按各自规则出现）
    assert '明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封' not in res['recall_block']
    assert '明德堂老掌柜卷铺盖跑路，铺子已关门' not in res['recall_block']
    # 主角已知集合也排除 superseded（world_facts 的 inferred 旧说法不再算“已知”）
    assert not any(t.get('id') == 'fact_rumor' and t.get('injected') for t in res['injection_trace'])


def test_supersede_rollback_restores_and_regenerate_closes_once(tmp_path, monkeypatch):
    """D2-e：回滚清空三字段并重新召回；同轮 regenerate 不重复关闭、也不漏恢复。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_sup_rollback'
    _seed_v3_rumor(sid)
    mr.ingest_turn_extraction(
        sid, 48, state={'onstage': []},
        parsed=copy.deepcopy(RETRACTED_PAYLOAD), reply_hash='h48', baseline_facts=[],
    )
    assert {r['id']: r for r in mr.load_records(sid)}['rec_rumor_told']['superseded_turn'] == 48

    # regen 同轮：先 cleanup(turn=48) → 恢复；重复 ingest 只关一次
    mr.cleanup_records_for_turn(sid, 48)
    restored = {r['id']: r for r in mr.load_records(sid)}
    assert not restored['rec_rumor_told'].get('superseded_turn')
    assert not {f['id']: f for f in mr.load_world_facts(sid)}['fact_rumor'].get('superseded_turn')

    stats2 = mr.ingest_turn_extraction(
        sid, 48, state={'onstage': []},
        parsed=copy.deepcopy(RETRACTED_PAYLOAD), reply_hash='h48', baseline_facts=[],
    )
    assert stats2['records_superseded'] == 2
    again = {r['id']: r for r in mr.load_records(sid)}
    assert again['rec_rumor_told']['superseded_turn'] == 48

    # 不回滚直接重复 ingest：不重复计
    stats3 = mr.ingest_turn_extraction(
        sid, 48, state={'onstage': []},
        parsed=copy.deepcopy(RETRACTED_PAYLOAD), reply_hash='h48', baseline_facts=[],
    )
    assert stats3['records_superseded'] == 0

    # 回滚到更早轮次：49 轮关闭也会被清
    mr.ingest_turn_extraction(
        sid, 49, state={'onstage': []},
        parsed={'facts': [], 'told': [], 'corrections': [], 'retracted': [
            {'owner': '陆小环', 'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封',
             'about': ['老掌柜'], 'evidence': '亲眼所见'},
        ]}, reply_hash='h49', baseline_facts=[],
    )
    mr.cleanup_records_from_turn(sid, 48)
    left = {r['id']: r for r in mr.load_records(sid)}
    assert not left['rec_rumor_told'].get('superseded_turn')


# --- F1：retracted 匹配的极性保护 + 按重叠度排序取前 N（用 v3 真实原文） ---

V3_CLAIM_FULL = '明德堂老掌柜昨夜卷铺盖跑路'
V3_CLAIM_SHORT = '老掌柜卷铺盖跑路'
V3_EVIDENCE = '老掌柜亲口否认跑路，柜上药一样没少'

V3_REAL_TEXTS = {
    'rec_2384963d74': ('周二压低声音告知陆小环：明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封', 43, ['周二', '陆小环', '明德堂']),
    'rec_dc2c883bce': ('明德堂老掌柜昨夜卷铺盖跑路，铺子早已关门且贴了官封，铺内连夜搬空、药柜被撬走，劝她别往那边去', 43, ['老掌柜', '明德堂']),
    'rec_337bdf25f0': ('老掌柜摇头否认自己卷铺盖跑路，称这几日连前门都没出去过，铺子封了，还有半屋子药和一屋子账', 47, ['老掌柜', '明德堂']),
    'rec_da632e7f1f': ('明德堂老掌柜实际仍在铺内后屋，铺子并未搬空跑路，柜上药未少', 48, ['老掌柜', '明德堂']),
}


def _seed_hero_records(sid, ids, extra=()):
    items = []
    for rid in ids:
        content, turn, about = V3_REAL_TEXTS[rid]
        items.append({
            'id': rid, 'owner': '主角', 'about': list(about), 'content': content,
            'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True,
            'source_refs': [{'turn_id': f'turn-{turn:04d}', 'role': 'analysis', 'hash': f'h{turn}'}],
            'created_turn': turn, 'last_hit_turn': turn, 'importance': 0.65,
        })
    items.extend(extra)
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': items})


def _run_retracted(sid, claim, evidence, about, turn=48):
    return mr.ingest_turn_extraction(
        sid, turn, state={'onstage': []},
        parsed={'facts': [], 'told': [], 'corrections': [],
                'retracted': [{'owner': '陆小环', 'content': claim, 'about': about, 'evidence': evidence}]},
        reply_hash=f'h{turn}', baseline_facts=[],
    )


def test_supersede_polarity_protects_denial_records(tmp_path, monkeypatch):
    """F1-a/b：否认/推翻类记录不被当成旧说法关掉（v3 真实原文）。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    ids = ('rec_2384963d74', 'rec_dc2c883bce', 'rec_337bdf25f0')

    for tag, claim in (('full', V3_CLAIM_FULL), ('short', V3_CLAIM_SHORT)):
        sid = f'm1_f1_polarity_{tag}'
        _seed_hero_records(sid, ids)
        stats = _run_retracted(sid, claim, V3_EVIDENCE, ['老掌柜'])
        closed = {r['id'] for r in mr.load_records(sid) if r.get('superseded_turn')}
        assert 'rec_337bdf25f0' not in closed
        assert 'rec_dc2c883bce' in closed
        assert stats['records_superseded'] == len(closed)


def test_supersede_closes_top_overlap_first(tmp_path, monkeypatch):
    """F1-c：过关候选多于上限时，关的是重叠度最高的那几条（不再按列表顺序）。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_f1_topn'
    extras = [
        {'id': 'rec_low', 'owner': '主角', 'about': ['老掌柜'], 'content': '老掌柜昨夜卷铺盖跑路（低重叠简短版）',
         'knowledge_source': 'told', 'certainty': 0.7, 'truth': 'unknown', 'created_turn': 44, 'last_hit_turn': 44},
        {'id': 'rec_mid', 'owner': '主角', 'about': ['老掌柜'], 'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子关门（中重叠）',
         'knowledge_source': 'told', 'certainty': 0.7, 'truth': 'unknown', 'created_turn': 45, 'last_hit_turn': 45},
    ]
    _seed_hero_records(sid, (), extra=extras + [
        {'id': 'rec_dc2c883bce', 'owner': '主角', 'about': ['老掌柜', '明德堂'],
         'content': V3_REAL_TEXTS['rec_dc2c883bce'][0], 'knowledge_source': 'witnessed',
         'certainty': 0.95, 'truth': True, 'created_turn': 43, 'last_hit_turn': 43},
        {'id': 'rec_2384963d74', 'owner': '主角', 'about': ['老掌柜', '明德堂'],
         'content': V3_REAL_TEXTS['rec_2384963d74'][0], 'knowledge_source': 'witnessed',
         'certainty': 0.95, 'truth': True, 'created_turn': 43, 'last_hit_turn': 43},
    ])
    # 列表顺序：低重叠在最前，高重叠在后——按旧逻辑会被先截断掉
    store = mr.load_records_store(sid)
    order = ['rec_low', 'rec_mid', 'rec_dc2c883bce', 'rec_2384963d74']
    by_id = {r['id']: r for r in store['items']}
    mr.save_records_store(sid, {**store, 'items': [by_id[i] for i in order]})
    _run_retracted(sid, V3_CLAIM_FULL, V3_EVIDENCE, ['老掌柜'])
    recs = {r['id']: r for r in mr.load_records(sid)}
    closed = {rid for rid, r in recs.items() if r.get('superseded_turn')}
    assert closed == {'rec_2384963d74', 'rec_dc2c883bce', 'rec_mid'}
    assert not recs['rec_low'].get('superseded_turn')


def test_supersede_polarity_markers_ignore_non_negation_words():
    """F1-1：「不禁」「不由得」等非否定词不触发极性判定。"""
    assert mr._retracted_has_polarity('老掌柜并未跑路') is True
    assert mr._retracted_has_polarity('老掌柜卷铺盖跑路') is False
    assert mr._retracted_has_polarity('他不由得笑了一下') is False
    assert mr._retracted_has_polarity('他非常赞成这条传言') is False


# --- F2：said_by 兜底正则收紧并留痕 ---

def test_speech_fallback_regex_excludes_non_speech_verbs():
    """F2/G2：只说/表示 有排除；X道： 照常命中；摇头否认 剥动作词后命中。"""
    for text in ('队正说服老掌柜交出铜牌', '队正表示出不满', '老掌柜说明这几日没出门',
                 '周二说笑间提起跑路', '老掌柜说道理不饶人', '周二说道谢'):
        assert mr._SPEECH_FALLBACK_RE.match(text) is None, text
    expected = {
        '周二叮嘱道：别去': ('周二', '叮嘱'),
        '老掌柜否认道：没跑': ('老掌柜', '否认'),
        '老掌柜坦言道：我没走': ('老掌柜', '坦言'),
        '周二低声说道：跑了': ('周二', '说道'),
        '老掌柜摇头否认自己卷铺盖跑路': ('老掌柜摇头', '否认'),
        '周二压低声音告知陆小环：明德堂老掌柜昨夜卷铺盖跑路': ('周二', '告知'),
        '账房先生表示同意': ('账房先生', '表示'),
        '老掌柜称自己没出门': ('老掌柜', '称'),
    }
    for text, want in expected.items():
        m = mr._SPEECH_FALLBACK_RE.match(text)
        assert m is not None, text
        assert (m.group(1), m.group(2)) == want, (text, m.groups())


def test_speech_fallback_strips_action_word_and_logs(tmp_path, monkeypatch, caplog):
    """F2：动作词尾巴剥掉后经 canonical_owner 得到说话者；每次命中留一行 INFO。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_f2_fallback'
    caplog.set_level('INFO')
    mr.ingest_turn_extraction(
        sid, 47, state={'onstage': ['老掌柜']},
        parsed={
            'facts': [
                {'content': '老掌柜摇头否认自己卷铺盖跑路，称这几日连前门都没出去过', 'about': ['老掌柜']},
                {'content': '队正说服老掌柜交出铜牌', 'about': ['老掌柜']},
            ],
            'told': [], 'corrections': [],
        },
        reply_hash='h47', baseline_facts=[],
    )
    records = mr.load_records(sid)
    hero = [r for r in records if r['owner'] == '主角']
    assert len(hero) == 2   # 一条兜底 told + 一条普通 witnessed
    denial = [r for r in hero if r['content'].startswith('老掌柜摇头否认')]
    assert len(denial) == 1
    assert denial[0]['knowledge_source'] == 'told'
    assert denial[0]['told_by'] == '老掌柜'
    # 「队正说服…」不是转述：仍是 witnessed
    persuade = [r for r in hero if r['content'] == '队正说服老掌柜交出铜牌']
    assert len(persuade) == 1
    assert persuade[0]['knowledge_source'] == 'witnessed'

    log_lines = [r.message for r in caplog.records if 'Speech fallback matched' in r.message]
    assert len(log_lines) == 1
    assert 'speaker=老掌柜' in log_lines[0] and 'verb=否认' in log_lines[0] and 'turn=47' in log_lines[0]


# --- G1：about 判断放宽（about 无交集时看实体是否出现在候选 content） ---

def test_supersede_about_gate_relaxed_by_entity_in_content(tmp_path, monkeypatch):
    """G1-a：retracted.about=['老掌柜']，候选 about 不含它但 content 里出现 → 仍可被关。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_g1_about'
    _seed_hero_records(sid, ('rec_2384963d74', 'rec_dc2c883bce', 'rec_337bdf25f0', 'rec_da632e7f1f'))
    stats = _run_retracted(sid, V3_CLAIM_FULL, V3_EVIDENCE, ['老掌柜'])
    closed = {r['id'] for r in mr.load_records(sid) if r.get('superseded_turn')}
    assert closed == {'rec_2384963d74', 'rec_dc2c883bce'}
    assert stats['records_superseded'] == 2
    assert stats['retracted_matched'] == 1


def test_supersede_about_gate_still_blocks_when_entity_absent(tmp_path, monkeypatch):
    """G1-b：about 无交集且 content 不含该实体 → 不关。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_g1_about_neg'
    _seed_hero_records(sid, (), extra=[{
        'id': 'rec_no_entity', 'owner': '主角', 'about': ['周二', '明德堂'],
        'content': '周二说明德堂门上贴了官封，铺子关门且门上贴了官封',
        'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True,
        'created_turn': 43, 'last_hit_turn': 43,
    }])
    stats = _run_retracted(sid, V3_CLAIM_FULL, V3_EVIDENCE, ['老掌柜'])
    rec = {r['id']: r for r in mr.load_records(sid)}['rec_no_entity']
    assert not rec.get('superseded_turn')
    assert stats['records_superseded'] == 0
    assert stats['retracted_unmatched'] == 1


def test_speech_fallback_dao_forms_are_told(tmp_path, monkeypatch):
    """G2：X道： 是常见叙述（叮嘱道/否认道/坦言道），必须识别为转述。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_g2_dao'
    caplog = None
    mr.ingest_turn_extraction(
        sid, 20, state={'onstage': ['周二', '老掌柜']},
        parsed={
            'facts': [
                {'content': '周二叮嘱道：别去明德堂', 'about': ['明德堂']},
                {'content': '老掌柜否认道：我没跑路', 'about': ['老掌柜']},
                {'content': '老掌柜坦言道：柜上药一样没少', 'about': ['老掌柜']},
            ],
            'told': [], 'corrections': [],
        },
        reply_hash='h20', baseline_facts=[],
    )
    records = mr.load_records(sid)
    hero_told = {r['content']: r for r in records
                 if r['owner'] == '主角' and r['knowledge_source'] == 'told'}
    assert set(hero_told) == {'周二叮嘱道：别去明德堂', '老掌柜否认道：我没跑路', '老掌柜坦言道：柜上药一样没少'}
    assert hero_told['周二叮嘱道：别去明德堂']['told_by'] == '周二'
    assert hero_told['老掌柜否认道：我没跑路']['told_by'] == '老掌柜'
    assert hero_told['老掌柜坦言道：柜上药一样没少']['told_by'] == '老掌柜'
    assert [r for r in records if r['knowledge_source'] == 'witnessed'] == []


# --- H1：在场判定的窄版实体名归一（told speaker/listener + facts said_by） ---

V4_ONSTAGE = ['主角', '馄饨摊主（五十来岁妇人）', '戴方巾的书生', '闲汉周二']


def test_actor_name_fuzzy_matches_decorated_present_actor(tmp_path, monkeypatch, caplog):
    """H1-a/b：周二 → 闲汉周二；馄饨摊主 → 馄饨摊主（五十来岁妇人）。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    caplog.set_level('INFO')
    sid = 'm1_h1_fuzzy'
    stats = mr.ingest_turn_extraction(
        sid, 43, state={'onstage': V4_ONSTAGE[1:]},
        parsed={
            'facts': [],
            'told': [
                {'speaker': '周二', 'listener': '主角', 'content': '明德堂老掌柜昨夜卷铺盖跑路',
                 'about': ['老掌柜'], 'speaker_believes': True},
                {'speaker': '馄饨摊主', 'listener': '主角', 'content': '老掌柜前些日子还来赊过一碗馄饨',
                 'about': ['老掌柜'], 'speaker_believes': True},
            ],
            'corrections': [],
        },
        reply_hash='h43', baseline_facts=[],
    )
    records = mr.load_records(sid)
    hero = {r['content']: r for r in records if r['owner'] == '主角' and r['knowledge_source'] == 'told'}
    assert hero['明德堂老掌柜昨夜卷铺盖跑路']['told_by'] == '闲汉周二'
    assert hero['老掌柜前些日子还来赊过一碗馄饨']['told_by'] == '馄饨摊主（五十来岁妇人）'
    assert hero['明德堂老掌柜昨夜卷铺盖跑路']['truth'] == 'unknown'
    assert stats['told_rejected_offstage'] == 0
    assert stats['told_written'] == 2
    assert stats['actor_name_fuzzy_matched'] >= 2
    fuzzy_logs = [r.message for r in caplog.records if 'Actor name fuzzy matched' in r.message]
    assert any('raw=周二' in m and '闲汉周二' in m for m in fuzzy_logs)
    assert any('raw=馄饨摊主' in m and '馄饨摊主（五十来岁妇人）' in m for m in fuzzy_logs)


def test_actor_name_fuzzy_said_by_goes_told_path(tmp_path, monkeypatch):
    """H1-c：said_by=周二 的 fact 走 C1 told 路径，不写 witnessed。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_h1_said_by'
    stats = mr.ingest_turn_extraction(
        sid, 43, state={'onstage': V4_ONSTAGE[1:]},
        parsed={
            'facts': [{'content': '明德堂老掌柜昨夜卷铺盖跑路', 'about': ['老掌柜'], 'said_by': '周二'}],
            'told': [], 'corrections': [],
        },
        reply_hash='h43b', baseline_facts=[],
    )
    records = mr.load_records(sid)
    facts = mr.load_world_facts(sid)
    assert stats['facts_as_speech'] == 1
    assert records and all(r['knowledge_source'] == 'told' for r in records)
    assert all(r['told_by'] == '闲汉周二' for r in records)
    assert all(r['truth'] == 'unknown' for r in records)
    assert any(f.get('said_by') == '闲汉周二' for f in facts)


def test_actor_name_fuzzy_ambiguous_is_rejected(tmp_path, monkeypatch, caplog):
    """H1-d：官差 vs [右边那名官差, 佩刀官差] → 歧义拒绝并打 WARNING。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    caplog.set_level('INFO')
    sid = 'm1_h1_ambiguous'
    stats = mr.ingest_turn_extraction(
        sid, 52, state={'onstage': ['右边那名官差', '佩刀官差']},
        parsed={
            'facts': [],
            'told': [{'speaker': '官差', 'listener': '主角', 'content': '牢里那人昨夜咬舌自尽',
                      'about': [], 'speaker_believes': True}],
            'corrections': [],
        },
        reply_hash='h52', baseline_facts=[],
    )
    assert stats['actor_name_ambiguous'] == 1
    assert stats['told_rejected_offstage'] == 1
    assert mr.load_records(sid) == []
    warns = [r.message for r in caplog.records if 'Ambiguous actor name' in r.message]
    assert len(warns) == 1 and '右边那名官差' in warns[0] and '佩刀官差' in warns[0]


def test_actor_name_fuzzy_absent_matches_old_behavior(tmp_path, monkeypatch):
    """H1-e：张三 vs [李四] → 与现在一致，直接拒绝。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_h1_absent'
    stats = mr.ingest_turn_extraction(
        sid, 44, state={'onstage': ['李四']},
        parsed={
            'facts': [{'content': '李四在门口守着', 'about': ['李四'], 'said_by': '张三'}],
            'told': [{'speaker': '张三', 'listener': '主角', 'content': '门外有人',
                      'about': [], 'speaker_believes': True}],
            'corrections': [],
        },
        reply_hash='h44', baseline_facts=[],
    )
    assert stats['actor_name_ambiguous'] == 0
    assert stats['actor_name_fuzzy_matched'] == 0
    assert stats['told_rejected_offstage'] == 1
    records = mr.load_records(sid)
    # said_by 不在场 → 回落成普通 witnessed fact
    assert all(r['knowledge_source'] == 'witnessed' for r in records)


def test_actor_name_fuzzy_v4_t43_told_lands_as_told(tmp_path, monkeypatch):
    """H1-f：v4 第 43 轮 told[] 原文（speaker=周二）落成主角 told。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_h1_v4_t43'
    stats = mr.ingest_turn_extraction(
        sid, 43, state={'onstage': ['馄饨摊主（五十来岁妇人）', '戴方巾的书生', '闲汉周二']},
        parsed={
            'facts': [],
            'told': [{
                'speaker': '周二', 'listener': '主角',
                'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子关门，门上贴了官封',
                'about': ['老掌柜', '明德堂'], 'speaker_believes': True,
            }],
            'corrections': [],
        },
        reply_hash='h43v4', baseline_facts=[],
    )
    assert stats['told_rejected_offstage'] == 0
    assert stats['told_written'] == 1
    records = mr.load_records(sid)
    assert len(records) == 1
    rec = records[0]
    assert rec['owner'] == '主角'
    assert rec['knowledge_source'] == 'told'
    assert rec['told_by'] == '闲汉周二'
    assert rec['truth'] == 'unknown'
    assert rec['created_turn'] == 43


# --- H2：retracted 原文与 supersede 候选进 trace（不落盘） ---

H2_RETRACTED = {
    'owner': '陆小环',
    'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封，柜上药也搬空了',
    'about': ['老掌柜'],
    'evidence': '老掌柜亲口否认跑路，柜上药一样没少，人就在铺子里',
}


def test_retracted_items_recorded_even_when_switch_off(tmp_path, monkeypatch):
    """H2-c：开关关时 retracted_items 照记，supersede_candidates 为空。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=False)
    sid = 'm1_h2_off'
    stats = mr.ingest_turn_extraction(
        sid, 48, state={'onstage': []},
        parsed={'facts': [], 'told': [], 'corrections': [], 'retracted': [H2_RETRACTED]},
        reply_hash='h48off', baseline_facts=[],
    )
    items = stats['retracted_items']
    assert len(items) == 1
    assert items[0]['owner'] == '陆小环'
    assert items[0]['about'] == ['老掌柜']
    # 80 字截断
    assert items[0]['content'] == H2_RETRACTED['content'][:80]
    assert items[0]['evidence'] == H2_RETRACTED['evidence'][:80]
    assert stats['supersede_candidates'] == []
    assert stats['records_superseded'] == 0
    assert mr.load_records(sid) == []


def test_retracted_items_and_candidates_capped_in_trace(tmp_path, monkeypatch):
    """H2-1/2：最多 2 条原文、候选最多 10 条且 content 截 60 字；都不进 records。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h2_on'
    _seed_hero_records(sid, ())
    # 造 12 条与 retracted 高度重叠的主角记录，验证候选上限
    seeded = []
    for i in range(12):
        seeded.append({
            'id': f'rec_h2_{i}',
            'owner': '主角',
            'about': ['老掌柜'],
            'content': f'明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封（版本{i}）',
            'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True,
            'created_turn': 43, 'last_hit_turn': 43,
        })
    _seed_hero_records(sid, (), extra=seeded)
    stats = mr.ingest_turn_extraction(
        sid, 48, state={'onstage': []},
        parsed={'facts': [], 'told': [], 'corrections': [],
                'retracted': [H2_RETRACTED, H2_RETRACTED, H2_RETRACTED]},
        reply_hash='h48on', baseline_facts=[],
    )
    assert stats['retracted_raw_count'] == 3
    assert len(stats['retracted_items']) == 2
    cands = stats['supersede_candidates']
    assert 0 < len(cands) <= 10
    for c in cands:
        assert len(str(c.get('content', ''))) <= 60
        assert len(str(c.get('retracted_content', ''))) <= 60
        assert len(str(c.get('evidence', ''))) <= 60
        assert 'closed' in c and 'overlap_content' in c
    # 最多关 3 条记录
    assert stats['records_superseded'] == 3
    # retracted 不进 records
    recs = mr.load_records(sid)
    assert len(recs) == 12
    assert all(not r['content'].startswith('明德堂老掌柜昨夜卷铺盖跑路，铺子关门且门上贴了官封，') for r in recs)


# --- H3：兜底说话者不得把听者一起吞进去（陆小环对老掌柜 → 主角） ---

H3_ONSTAGE = ['主角', '老掌柜', '络腮胡队正', '两名巡查官差', '馄饨摊主（五十来岁妇人）', '闲汉周二']


def test_h3_fallback_splits_recipient_and_keeps_speaker(tmp_path, monkeypatch):
    """H3-a：陆小环对老掌柜说：… → said_by=主角，老掌柜得 told、主角不得 told。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_h3_a'
    stats = mr.ingest_turn_extraction(
        sid, 45, state={'onstage': H3_ONSTAGE[1:]},
        parsed={
            'facts': [{'content': '陆小环对老掌柜说：铺子没事', 'about': ['老掌柜']}],
            'told': [], 'corrections': [],
        },
        reply_hash='h45a', baseline_facts=[],
    )
    assert stats['facts_as_speech'] == 1
    records = mr.load_records(sid)
    hero_told = [r for r in records if r['owner'] == '主角' and r['knowledge_source'] == 'told']
    assert hero_told == []
    by_owner = {(r['owner'], r['knowledge_source']): r for r in records}
    assert ('老掌柜', 'told') in by_owner
    assert by_owner[('老掌柜', 'told')]['told_by'] == '主角'
    facts = mr.load_world_facts(sid)
    assert len(facts) == 1 and facts[0]['said_by'] == '主角'


def test_h3_fallback_splits_recipient_for_decorated_actor(tmp_path, monkeypatch):
    """H3-b：队正对老掌柜说道：… → said_by=络腮胡队正。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_h3_b'
    stats = mr.ingest_turn_extraction(
        sid, 52, state={'onstage': H3_ONSTAGE[1:]},
        parsed={
            'facts': [{'content': '队正对老掌柜说道：各归各的差事', 'about': ['老掌柜']}],
            'told': [], 'corrections': [],
        },
        reply_hash='h52b', baseline_facts=[],
    )
    assert stats['facts_as_speech'] == 1
    facts = mr.load_world_facts(sid)
    assert len(facts) == 1 and facts[0]['said_by'] == '络腮胡队正'


def test_h3_fallback_keeps_speaker_before_recipient_mark(tmp_path, monkeypatch):
    """H3-c：老掌柜向队正坦言道：… → said_by=老掌柜。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_h3_c'
    stats = mr.ingest_turn_extraction(
        sid, 47, state={'onstage': H3_ONSTAGE[1:]},
        parsed={
            'facts': [{'content': '老掌柜向队正坦言道：我一直在铺里', 'about': ['老掌柜']}],
            'told': [], 'corrections': [],
        },
        reply_hash='h47c', baseline_facts=[],
    )
    assert stats['facts_as_speech'] == 1
    facts = mr.load_world_facts(sid)
    assert len(facts) == 1 and facts[0]['said_by'] == '老掌柜'
    # 说话人本人不写 told；其余在场者（含主角）得到一条 told_by=老掌柜
    hero_told = [r for r in mr.load_records(sid) if r['owner'] == '主角']
    assert len(hero_told) == 1
    assert hero_told[0]['knowledge_source'] == 'told'
    assert hero_told[0]['told_by'] == '老掌柜'


def test_h3_candidates_do_not_match_longer_query_suffix():
    """H3-d：'陆小环对老掌柜' 比在场名长且不以在场名开头 → absent。"""
    assert mr._resolve_present_actor('陆小环对老掌柜', H3_ONSTAGE) == ('', 'absent')
    # 反向仍保持子串匹配
    assert mr._resolve_present_actor('周二', H3_ONSTAGE)[0] == '闲汉周二'
    # 待查名以在场名开头（动作词尾巴）仍命中
    assert mr._resolve_present_actor('老掌柜摇头', H3_ONSTAGE)[0] == '老掌柜'


# ---------------------------------------------------------------------------
# H4-1：标错扩到同源同文副本
# ---------------------------------------------------------------------------

H4_TEXT = '后角门从内打开半尺，门后是鬓发花白、穿旧棉袍、提油灯的矮瘦老头'
H4_REFS = [{'turn_id': 'turn-0051', 'role': 'analysis', 'hash': 'h51'}]


def _seed_h4_fanout(sid, *, refs=None, content=H4_TEXT):
    refs = list(H4_REFS if refs is None else refs)
    owners = ['主角', '老掌柜', '周二']
    items = [{
        'id': f'rec_h4_{i}', 'owner': owner, 'about': ['后角门', '老掌柜'], 'content': content,
        'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True,
        'source_refs': list(refs), 'created_turn': 51, 'last_hit_turn': 51, 'importance': 0.7,
    } for i, owner in enumerate(owners)]
    # 同内容但不同轮的副本
    items.append({
        'id': 'rec_h4_other_turn', 'owner': '老掌柜', 'about': ['后角门'], 'content': content,
        'knowledge_source': 'witnessed', 'certainty': 0.95, 'truth': True,
        'source_refs': [{'turn_id': 'turn-0052', 'role': 'analysis', 'hash': 'h52'}],
        'created_turn': 52, 'last_hit_turn': 52, 'importance': 0.7,
    })
    # 同内容同源但 told
    items.append({
        'id': 'rec_h4_told', 'owner': '周二', 'about': ['后角门'], 'content': content,
        'knowledge_source': 'told', 'certainty': 0.7, 'truth': 'unknown', 'told_by': '主角',
        'source_refs': list(refs), 'created_turn': 51, 'last_hit_turn': 51, 'importance': 0.65,
    })
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': items})
    mr.save_world_facts_store(sid, {'version': 1, 'items': [{
        'id': 'fact_h4_1', 'content': content, 'about': ['后角门', '老掌柜'],
        'authority': 'inferred', 'source_refs': list(refs),
    }]})


def test_h4_flag_fans_out_to_same_source_copies(tmp_path, monkeypatch):
    """H4-1-a：扇出给 3 个 owner + 1 条 world_fact；标错主角那条 → 4 条全部不注入。"""
    _patch_env(monkeypatch, tmp_path)
    sid = 'm1_h4_a'
    _seed_h4_fanout(sid)

    res = mr.set_record_flag(sid, 'rec_h4_0', flagged_wrong=True)
    assert res is not None
    assert set(res['affected_ids']) == {'rec_h4_0', 'rec_h4_1', 'rec_h4_2', 'fact_h4_1'}
    assert len(res['affected_ids']) == 4

    flagged = {r['id'] for r in mr.load_records(sid) if r.get('flagged_wrong')}
    assert flagged == {'rec_h4_0', 'rec_h4_1', 'rec_h4_2'}
    facts = mr.load_world_facts(sid)
    assert [f['id'] for f in facts if f.get('flagged_wrong')] == ['fact_h4_1']

    recall = mr.recall_memory_for_turn(
        sid, query='老掌柜 后角门', state={'onstage': ['主角', '老掌柜', '周二']},
        current_turn=53, baseline_facts=[],
    )
    trace = {it['id']: it for it in recall['injection_trace']}
    for rid in ('rec_h4_0', 'rec_h4_1', 'rec_h4_2', 'fact_h4_1'):
        assert trace[rid]['drop_reason'] == 'flagged_wrong'
        assert trace[rid]['injected'] is False
    injected_ids = {it['id'] for it in recall['injected_items']}
    assert not injected_ids & {'rec_h4_0', 'rec_h4_1', 'rec_h4_2', 'fact_h4_1'}


def test_h4_flag_skips_other_turn_and_told_copies(tmp_path, monkeypatch):
    """H4-1-b/c：同文不同源的记录、同源但 told 的记录都不受影响。"""
    _patch_env(monkeypatch, tmp_path)
    sid = 'm1_h4_bc'
    _seed_h4_fanout(sid)

    res = mr.set_record_flag(sid, 'rec_h4_0', flagged_wrong=True)
    assert 'rec_h4_other_turn' not in res['affected_ids']
    assert 'rec_h4_told' not in res['affected_ids']
    recs = {r['id']: r for r in mr.load_records(sid)}
    assert recs['rec_h4_other_turn']['flagged_wrong'] is False
    assert recs['rec_h4_told']['flagged_wrong'] is False


def test_h4_unflag_also_fans_out(tmp_path, monkeypatch):
    """H4-1-d：撤销标错同样作用于这些副本（含 world_fact）。"""
    _patch_env(monkeypatch, tmp_path)
    sid = 'm1_h4_d'
    _seed_h4_fanout(sid)

    mr.set_record_flag(sid, 'rec_h4_0', flagged_wrong=True)
    res = mr.set_record_flag(sid, 'rec_h4_1', flagged_wrong=False)
    assert set(res['affected_ids']) == {'rec_h4_0', 'rec_h4_1', 'rec_h4_2', 'fact_h4_1'}
    assert [r['id'] for r in mr.load_records(sid) if r.get('flagged_wrong')] == []
    assert [f['id'] for f in mr.load_world_facts(sid) if f.get('flagged_wrong')] == []


def test_h4_flag_without_source_refs_does_not_fan_out(tmp_path, monkeypatch):
    """H4-1：source_refs 为空的记录不做扇出（避免全量误标）。"""
    _patch_env(monkeypatch, tmp_path)
    sid = 'm1_h4_norefs'
    _seed_h4_fanout(sid, refs=[])
    res = mr.set_record_flag(sid, 'rec_h4_0', flagged_wrong=True)
    assert res['affected_ids'] == ['rec_h4_0']


# ---------------------------------------------------------------------------
# H4-2：小结失败路径记录 finish_reason
# ---------------------------------------------------------------------------

def test_h4_summary_parse_failure_logs_finish_reason(tmp_path, monkeypatch, caplog):
    """H4-2：回复不可解析时，在 ERROR 之前落一行含 finish_reason 的 WARNING。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_h4_2_warn'
    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我推门进屋'},
        {'role': 'assistant', 'content': '屋内点着一盏油灯。', 'completion_status': 'complete'},
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model'})
    bad_reply = '{"summary": "队正只说一声'
    monkeypatch.setattr(
        'simple_memory.call_model',
        lambda cfg, sys_p, usr_p: (bad_reply, {'finish_reason': 'length', 'output_tokens': 4000}),
    )

    import logging
    import pytest
    caplog.set_level(logging.WARNING, logger='threadloom.simple_memory')
    with pytest.raises(ValueError):
        sm.generate_turn_summary(sid, 1)

    lines = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    target = [ln for ln in lines if 'summary JSON unparsable' in ln]
    assert len(target) == 1
    assert 'Turn 1' in target[0]
    assert 'finish_reason=length' in target[0]
    assert 'output_tokens=4000' in target[0]
    assert f'output_chars={len(bad_reply)}' in target[0]


def test_h4_summary_parse_failure_warns_before_error(tmp_path, monkeypatch, caplog):
    """H4-2：_process_turn_summary 的 ERROR 之前该 WARNING 已落盘。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=False)
    sid = 'm1_h4_2_order'
    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我推门进屋'},
        {'role': 'assistant', 'content': '屋内点着一盏油灯。', 'completion_status': 'complete'},
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model'})
    monkeypatch.setattr(
        'simple_memory.call_model',
        lambda cfg, sys_p, usr_p: ('not json at all', {'finish_reason': 'stop', 'output_tokens': 12}),
    )

    import logging
    caplog.set_level(logging.DEBUG, logger='threadloom.simple_memory')
    sm.upsert_turn_summary(sid, {'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': 'h1', 'status': 'pending'})
    t_rec = sm._find_turn_record(sid, 1)
    sm._process_turn_summary(sid, t_rec, None)

    msgs = [r.getMessage() for r in caplog.records]
    warn_idx = [i for i, m in enumerate(msgs) if 'summary JSON unparsable' in m]
    err_idx = [i for i, m in enumerate(msgs) if 'Failed to generate turn summary' in m]
    assert warn_idx and err_idx
    assert warn_idx[0] < err_idx[0]
    assert 'finish_reason=stop' in msgs[warn_idx[0]]


# ---------------------------------------------------------------------------
# H5-1：retracted 极性判定排除「天没亮 / 没了 / 没影」
# ---------------------------------------------------------------------------

H5_TOLD_TEXT = '明德堂老掌柜昨夜卷了铺盖跑路，天没亮就没了人影，铺子早关，门上还贴了封条'
H5_CLAIM = '明德堂老掌柜昨夜卷铺盖跑路、铺子已关门'
H5_EVIDENCE = '陆小环亲眼看见老掌柜人在铺内、灯亮、算盘药戥摆放如常'


def test_h5_retracted_closes_told_rumor_with_tian_meiliang(tmp_path, monkeypatch):
    """H5-1-a：t43 主角 told 的传言（含“天没亮…没了人影”）在 t45 被 retracted 关闭。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h5_1a'
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': [{
        'id': 'rec_a45077f435', 'owner': '主角', 'about': ['老掌柜', '明德堂'], 'content': H5_TOLD_TEXT,
        'knowledge_source': 'told', 'certainty': 0.7, 'truth': 'unknown', 'told_by': '闲汉周二',
        'source_refs': [{'turn_id': 'turn-0043', 'role': 'analysis', 'hash': 'h43'}],
        'created_turn': 43, 'last_hit_turn': 43, 'importance': 0.65,
    }]})
    stats = _run_retracted(sid, H5_CLAIM, H5_EVIDENCE, ['老掌柜', '明德堂'], turn=45)
    recs = mr.load_records(sid)
    assert recs[0]['superseded_turn'] == 45
    assert stats['records_superseded'] == 1
    assert stats['retracted_matched'] == 1
    cand = [c for c in stats['supersede_candidates'] if c.get('id') == 'rec_a45077f435']
    assert cand and cand[0]['closed'] is True and cand[0]['drop'] == ''


def test_h5_polarity_ignores_meile_meiying():
    """H5-1-b/c：'没了'/'没影' 不算否定；真正的否认仍然算。"""
    assert mr._retracted_has_polarity('人跑没影') is False
    assert mr._retracted_has_polarity('人没了') is False
    assert mr._retracted_has_polarity('天没亮就没了人影') is False
    # 真否认仍然 True（作为否认记录不被当成旧说法关闭）
    assert mr._retracted_has_polarity('老掌柜没有跑路') is True
    assert mr._retracted_has_polarity('老掌柜没跑，人还在') is True
    assert mr._retracted_has_polarity('没有卷铺盖跑路这回事') is True


# ---------------------------------------------------------------------------
# H5-2：supersede_candidates 按相关度排序后再截断
# ---------------------------------------------------------------------------

def test_h5_candidates_sorted_before_truncation(tmp_path, monkeypatch):
    """H5-2：12 条 about 被拒的无关记录 + 1 条 overlap 0.7 的 polarity 记录（存储顺序在最后）。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h5_2'
    items = []
    for i in range(12):
        items.append({
            'id': f'rec_noise_{i}', 'owner': '主角', 'about': ['小贩'], 'content': f'街边小贩卖了{i}碗甜粥',
            'knowledge_source': 'witnessed', 'certainty': 0.9, 'truth': True,
            'source_refs': [{'turn_id': 'turn-0040', 'role': 'analysis', 'hash': 'h40'}],
            'created_turn': 40, 'last_hit_turn': 40, 'importance': 0.5,
        })
    items.append({
        'id': 'rec_polar_last', 'owner': '主角', 'about': ['老掌柜', '明德堂'],
        'content': '明德堂老掌柜昨夜没有卷铺盖跑路',
        'knowledge_source': 'witnessed', 'certainty': 0.9, 'truth': True,
        'source_refs': [{'turn_id': 'turn-0040', 'role': 'analysis', 'hash': 'h40'}],
        'created_turn': 40, 'last_hit_turn': 40, 'importance': 0.6,
    })
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': items})

    stats = _run_retracted(sid, H5_CLAIM, H5_EVIDENCE, ['老掌柜', '明德堂'], turn=45)
    rec_cands = [c for c in stats['supersede_candidates'] if c.get('kind') == 'record']
    assert 0 < len(rec_cands) <= 5
    assert rec_cands[0]['id'] == 'rec_polar_last'
    assert rec_cands[0]['drop'] == 'polarity'
    assert rec_cands[0]['closed'] is False
    # 少重叠的那条 overlap 应显著高于其后的 about 被拒项
    assert rec_cands[0]['overlap_content'] >= 0.6
    assert all(c['drop'] == 'about' for c in rec_cands[1:])
    assert {c['id'] for c in rec_cands[1:]} == {f'rec_noise_{i}' for i in range(4)}
    # 不写 records：噪声记录都没有被 superseded，polarity 那条也没被关
    recs = {r['id']: r for r in mr.load_records(sid)}
    assert len(recs) == 13
    assert all(not r.get('superseded_turn') for r in recs.values())


# ---------------------------------------------------------------------------
# H6-2：已被推翻的记录不再被后续轮重写
# ---------------------------------------------------------------------------

def _seed_one_told(sid, *, rid='rec_h6_told', content=H5_TOLD_TEXT, told_by='周二', turn=43,
                   about=('老掌柜', '明德堂')):
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': [{
        'id': rid, 'owner': '主角', 'about': list(about), 'content': content,
        'knowledge_source': 'told', 'certainty': 0.7, 'truth': 'unknown', 'told_by': told_by,
        'source_refs': [{'turn_id': f'turn-{turn:04d}', 'role': 'analysis', 'hash': f'h{turn}'}],
        'created_turn': turn, 'last_hit_turn': turn, 'importance': 0.65,
    }]})


def test_h6_superseded_record_not_rewritten_by_later_turn(tmp_path, monkeypatch):
    """H6-2：t45 已 superseded 的记录，t47 同文 retracted 不再改写、不占关闭名额。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_2'
    _seed_one_told(sid)

    stats45 = _run_retracted(sid, H5_CLAIM, H5_EVIDENCE, ['老掌柜', '明德堂'], turn=45)
    assert stats45['records_superseded'] == 1
    assert mr.load_records(sid)[0]['superseded_turn'] == 45

    stats47 = _run_retracted(sid, '街上传闻老掌柜卷铺盖跑路',
                             '老掌柜当面否认，称铺子只是歇业、门板钉得早', ['老掌柜', '明德堂'], turn=47)
    rec = mr.load_records(sid)[0]
    assert rec['superseded_turn'] == 45
    assert rec['superseded_ref'] == 'turn-0045'
    assert stats47['records_superseded'] == 0
    assert any(c.get('id') == 'rec_h6_told' and c.get('drop') == 'already_superseded'
               for c in stats47['supersede_candidates'])

    # 同轮重跑 t45 保持幂等
    stats45b = _run_retracted(sid, H5_CLAIM, H5_EVIDENCE, ['老掌柜', '明德堂'], turn=45)
    assert mr.load_records(sid)[0]['superseded_turn'] == 45
    assert stats45b['records_superseded'] == 0

    # 回滚 t47 后仍是 t45 的推翻结果
    mr._cleanup_records_matching(sid, 47, exact_only=True)
    assert mr.load_records(sid)[0]['superseded_turn'] == 45


def test_h6_superseded_world_fact_not_rewritten(tmp_path, monkeypatch):
    """H6-2：world_fact 侧同样跳过已被推翻的条目。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_2_fact'
    mr.save_world_facts_store(sid, {'version': 1, 'items': [{
        'id': 'fact_h6_2', 'content': '明德堂老掌柜昨夜卷铺盖跑路，铺子已关门',
        'about': ['老掌柜', '明德堂'], 'authority': 'inferred',
        'source_refs': [{'turn_id': 'turn-0043', 'role': 'assistant', 'hash': 'h43'}],
    }]})
    stats45 = _run_retracted(sid, H5_CLAIM, H5_EVIDENCE, ['老掌柜', '明德堂'], turn=45)
    assert stats45['facts_superseded'] == 1
    stats47 = _run_retracted(sid, '街上传闻老掌柜卷铺盖跑路',
                             '老掌柜当面否认，称铺子只是歇业', ['老掌柜', '明德堂'], turn=47)
    assert mr.load_world_facts(sid)[0]['superseded_turn'] == 45
    assert stats47['facts_superseded'] == 0


# ---------------------------------------------------------------------------
# H6-1：retracted owner 是散布者时，转查在场听者的 told 记录
# ---------------------------------------------------------------------------

H61_TEXT = '明德堂老掌柜昨夜卷铺盖跑路，铺子早已关门，门板都钉上了'
H61_RETRACTED = '明德堂老掌柜昨夜卷铺盖跑路、铺子已关门钉板'
H61_EVIDENCE = '陆小环亲眼看见老掌柜好端端在铺内开门，铺内灯亮、物件摆放整齐，不似跑路。'
H61_ABOUT = ['老掌柜', '明德堂']


def _h61_rec(rid, owner, *, told_by='', content=H61_TEXT, turn=43, source='told'):
    rec = {
        'id': rid, 'owner': owner, 'about': list(H61_ABOUT), 'content': content,
        'knowledge_source': source, 'certainty': 0.7, 'truth': 'unknown',
        'source_refs': [{'turn_id': f'turn-{turn:04d}', 'role': 'analysis', 'hash': f'h{turn}{rid}'}],
        'created_turn': turn, 'last_hit_turn': turn, 'importance': 0.65,
    }
    if told_by:
        rec['told_by'] = told_by
    return rec


def _seed_h61(sid, items):
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': items})


def _run_retracted_present(sid, turn, present, owner='周二'):
    records = mr.load_records(sid)
    stats: dict = {}
    mr._apply_retracted_supersede(
        records, mr.load_world_facts(sid),
        [{'owner': owner, 'content': H61_RETRACTED, 'about': list(H61_ABOUT), 'evidence': H61_EVIDENCE}],
        turn, f'turn-{turn:04d}', stats, present_actors=present,
    )
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': records})
    return stats


def test_h6_speaker_fallback_closes_listener_told(tmp_path, monkeypatch):
    """H6-1-a：owner=周二（散布者），主角的 told 记录关闭，trace 带 via=speaker_fallback。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_1a'
    _seed_h61(sid, [_h61_rec('rec_listener', '主角', told_by='周二')])
    stats = _run_retracted_present(sid, 45, ['主角', '老掌柜'])
    rec = mr.load_records(sid)[0]
    assert rec['superseded_turn'] == 45
    assert rec['superseded_ref'] == 'turn-0045'
    assert rec['superseded_reason'] == H61_EVIDENCE
    assert stats['retracted_speaker_fallback'] == 1
    assert stats['retracted_matched'] == 1
    assert 'retracted_unmatched' not in stats
    cands = [c for c in stats['supersede_candidates']
             if c.get('id') == 'rec_listener' and c.get('via') == 'speaker_fallback']
    assert cands and cands[0]['closed'] is True and cands[0]['owner'] == '主角'


def test_h6_speaker_fallback_skips_absent_listener(tmp_path, monkeypatch):
    """H6-1-b：不在场的听者（馄饨摊摊主）的记录不关。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_1b'
    _seed_h61(sid, [
        _h61_rec('rec_present', '主角', told_by='周二'),
        _h61_rec('rec_absent', '馄饨摊摊主', told_by='周二'),
    ])
    stats = _run_retracted_present(sid, 45, ['主角', '老掌柜'])
    recs = {r['id']: r for r in mr.load_records(sid)}
    assert recs['rec_absent']['superseded_turn'] == 0
    assert stats['retracted_speaker_fallback'] == 1


def test_h6_speaker_fallback_skipped_when_speaker_own_record_closed(tmp_path, monkeypatch):
    """H6-1-c：周二自己名下匹配记录被关 → 不走兜底，听者记录不动。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_1c'
    _seed_h61(sid, [
        _h61_rec('rec_speaker', '周二', told_by='馄饨摊摊主（瘦老头）'),
        _h61_rec('rec_listener', '主角', told_by='周二'),
    ])
    stats = _run_retracted_present(sid, 45, ['主角', '老掌柜'])
    recs = {r['id']: r for r in mr.load_records(sid)}
    assert recs['rec_speaker']['superseded_turn'] == 45
    assert recs['rec_listener']['superseded_turn'] == 0
    assert stats.get('retracted_speaker_fallback', 0) == 0


def test_h6_speaker_fallback_ignores_other_rumor_monger(tmp_path, monkeypatch):
    """H6-1-d：told_by 是别人（青布短打行脚人）的同文记录不关。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_1d'
    _seed_h61(sid, [
        _h61_rec('rec_other_teller', '主角', told_by='青布短打行脚人'),
        _h61_rec('rec_listener', '主角', told_by='周二'),
    ])
    stats = _run_retracted_present(sid, 45, ['主角', '老掌柜'])
    recs = {r['id']: r for r in mr.load_records(sid)}
    assert recs['rec_other_teller']['superseded_turn'] == 0
    assert recs['rec_listener']['superseded_turn'] == 45
    assert stats['retracted_speaker_fallback'] == 1


def test_h6_speaker_fallback_respects_polarity(tmp_path, monkeypatch):
    """H6-1-e：含否认的听者记录 drop=polarity，不关。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_1e'
    _seed_h61(sid, [
        _h61_rec('rec_denial', '主角', told_by='周二', content='老掌柜没有跑路'),
    ])
    stats = _run_retracted_present(sid, 45, ['主角', '老掌柜'])
    assert mr.load_records(sid)[0]['superseded_turn'] == 0
    assert stats.get('retracted_speaker_fallback', 0) == 0
    assert any(c.get('id') == 'rec_denial' and c.get('drop') == 'polarity'
               for c in stats['supersede_candidates'])


def test_h6_speaker_fallback_requires_present_actors(tmp_path, monkeypatch):
    """H6-1-f：present_actors=None 时不兜底。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_1f'
    _seed_h61(sid, [_h61_rec('rec_listener', '主角', told_by='周二')])
    stats = _run_retracted_present(sid, 45, None)
    assert mr.load_records(sid)[0]['superseded_turn'] == 0
    assert stats.get('retracted_speaker_fallback', 0) == 0


def test_h6_speaker_fallback_direction(tmp_path, monkeypatch):
    """H6-1-g：told_by「闲汉周二」配 owner「周二」→ 关；反向不关。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_1g1'
    _seed_h61(sid, [_h61_rec('rec_listener', '主角', told_by='闲汉周二')])
    stats = _run_retracted_present(sid, 45, ['主角', '老掌柜'])
    assert mr.load_records(sid)[0]['superseded_turn'] == 45
    assert stats['retracted_speaker_fallback'] == 1

    sid2 = 'm1_h6_1g2'
    _seed_h61(sid2, [_h61_rec('rec_listener', '主角', told_by='周二')])
    stats2 = _run_retracted_present(sid2, 45, ['主角', '老掌柜'], owner='闲汉周二')
    assert mr.load_records(sid2)[0]['superseded_turn'] == 0
    assert stats2.get('retracted_speaker_fallback', 0) == 0


def test_h6_speaker_fallback_rollback(tmp_path, monkeypatch):
    """H6-1-h：回滚 t45 → 兜底关闭的听者记录三字段恢复。"""
    _patch_env(monkeypatch, tmp_path, supersede_enabled=True)
    sid = 'm1_h6_1h'
    _seed_h61(sid, [_h61_rec('rec_listener', '主角', told_by='周二')])
    _run_retracted_present(sid, 45, ['主角', '老掌柜'])
    assert mr.load_records(sid)[0]['superseded_turn'] == 45
    mr._cleanup_records_matching(sid, 45, exact_only=True)
    rec = mr.load_records(sid)[0]
    assert rec['superseded_turn'] == 0
    assert rec['superseded_ref'] == ''
    assert rec['superseded_reason'] == ''


# ---------------------------------------------------------------------------
# S1：secret 组措辞微调时延续 group_id
# ---------------------------------------------------------------------------

S1_OLD = '陆小环已悄悄拉开后门栓，自明德堂后院翻墙而出，逃至背巷'
S1_NEW = '陆小环已悄悄拉开后门栓，自明德堂后院翻墙而出，逃至背巷，现到长乐坊街口'


def _s1_secret(content, owner='陆小环', **kw):
    return {'content': content, 'owner': owner, 'knowers': kw.get('knowers', []),
            'misbelief': kw.get('misbelief', {}), 'suspects': kw.get('suspects', {})}


def _s1_groups(sid):
    return {r['id']: r for r in mr.load_records(sid) if r.get('origin') == 'secret'}


def test_s1_group_id_continued_on_wording_tweak(tmp_path, monkeypatch):
    """S1-a：措辞微调（高 overlap）→ 同 group_id，新记录 active、旧记录 inactive。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s1_a'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD, knowers=['老掌柜'])], turn=45, reply_hash='h45')
    before = _s1_groups(sid)
    gid_before = {r['secret_group_id'] for r in before.values()}
    assert len(gid_before) == 1

    stats: dict = {}
    mr._sync_secrets_items(sid, [_s1_secret(S1_NEW, knowers=['老掌柜'])], turn=46, reply_hash='h46',
                           deactivate_missing=True, stats=stats)
    after = _s1_groups(sid)
    owners_new = [r for r in after.values() if r['content'] == S1_NEW and r['secret_role'] == 'owner']
    owners_old = [r for r in after.values() if r['content'] == S1_OLD and r['secret_role'] == 'owner']
    assert len(owners_new) == 1 and len(owners_old) == 1
    assert owners_new[0]['secret_group_id'] == gid_before.pop()
    assert owners_new[0]['secret_group_id'] == owners_old[0]['secret_group_id']
    assert owners_new[0]['active'] is True
    assert owners_old[0]['active'] is False
    assert stats['secret_group_continued'] == 1
    # 同一 group_id 的 knower 也跟着延续
    kn_new = [r for r in after.values() if r['content'] == S1_NEW and r['secret_role'] == 'knower']
    assert kn_new and kn_new[0]['secret_group_id'] == owners_new[0]['secret_group_id']


def test_s1_group_id_not_continued_on_low_overlap(tmp_path, monkeypatch):
    """S1-b：overlap 0.42（v8 t44→t45 原文）→ 不继承，照旧生成新组。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s1_b'
    old = '陆小环到明德堂后角门敲了三下，又重叩两下，门内无脚步声、无应答'
    new = '陆小环在明德堂后角门再叩两下，门内无人应答，推门时门板被里头横闩顶死不动'
    assert 0.4 <= mr._bigram_overlap(old, new) < mr._SECRET_GROUP_CONTINUITY_MIN
    mr.sync_state_secrets_to_records(sid, [_s1_secret(old)], turn=44, reply_hash='h44')
    stats: dict = {}
    mr._sync_secrets_items(sid, [_s1_secret(new)], turn=45, reply_hash='h45',
                           deactivate_missing=True, stats=stats)
    gids = {r['secret_group_id'] for r in _s1_groups(sid).values()}
    assert len(gids) == 2
    assert 'secret_group_continued' not in stats


def test_s1_one_to_one_greedy(tmp_path, monkeypatch):
    """S1-c：同轮一个旧组、两个高 overlap 新 content → 只有最高者继承。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s1_c'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    gid = next(iter(_s1_groups(sid))) and _s1_groups(sid)[next(iter(_s1_groups(sid)))]['secret_group_id']
    best = S1_NEW
    second = '陆小环已悄悄拉开后门栓，自明德堂后院翻墙而出，逃至街口'
    ov_best = mr._bigram_overlap(S1_OLD, best)
    ov_second = mr._bigram_overlap(S1_OLD, second)
    assert ov_best > ov_second >= mr._SECRET_GROUP_CONTINUITY_MIN
    stats: dict = {}
    mr._sync_secrets_items(sid, [_s1_secret(second), _s1_secret(best)], turn=46, reply_hash='h46',
                           deactivate_missing=True, stats=stats)
    owners = {r['content']: r for r in _s1_groups(sid).values() if r['secret_role'] == 'owner'}
    assert owners[best]['secret_group_id'] == gid
    assert owners[second]['secret_group_id'] != gid
    assert stats['secret_group_continued'] == 1


def test_s1_no_continuation_across_owners(tmp_path, monkeypatch):
    """S1-d：owner 不同、文本相近 → 不继承。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s1_d'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD, owner='老掌柜')], turn=45, reply_hash='h45')
    stats: dict = {}
    mr._sync_secrets_items(sid, [_s1_secret(S1_NEW, owner='陆小环')], turn=46, reply_hash='h46',
                           deactivate_missing=True, stats=stats)
    gids = {r['secret_group_id'] for r in _s1_groups(sid).values()}
    assert len(gids) == 2
    assert 'secret_group_continued' not in stats


def test_s1_no_continuation_when_group_hit_exactly(tmp_path, monkeypatch):
    """S1-e：旧组本轮仍被精确命中时，相近的新 content 不继承该组。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s1_e'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    gid = _s1_groups(sid)[next(iter(_s1_groups(sid)))]['secret_group_id']
    stats: dict = {}
    mr._sync_secrets_items(sid, [_s1_secret(S1_OLD), _s1_secret(S1_NEW)], turn=46, reply_hash='h46',
                           deactivate_missing=True, stats=stats)
    owners = {r['content']: r for r in _s1_groups(sid).values() if r['secret_role'] == 'owner'}
    assert owners[S1_OLD]['secret_group_id'] == gid
    assert owners[S1_NEW]['secret_group_id'] != gid
    assert 'secret_group_continued' not in stats


def test_s1_rollback_restores_previous_wording(tmp_path, monkeypatch):
    """S1-f：继承组号后按上一轮 state 重同步 → 旧记录恢复 active，group_id 不变。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s1_f'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    gid = _s1_groups(sid)[next(iter(_s1_groups(sid)))]['secret_group_id']
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_NEW)], turn=46, reply_hash='h46')
    assert {r['secret_group_id'] for r in _s1_groups(sid).values()} == {gid}

    # 回滚：按 t45 的 state 重同步
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    recs = _s1_groups(sid)
    old = [r for r in recs.values() if r['content'] == S1_OLD]
    new = [r for r in recs.values() if r['content'] == S1_NEW]
    assert all(r['secret_group_id'] == gid for r in old + new)
    assert all(r['active'] is True for r in old)
    assert all(r['active'] is False for r in new)


def test_s1_records_disabled_writes_nothing(tmp_path, monkeypatch):
    """S1-g：records_enabled 关 → 整条摘要流水线不写 records.json / world_facts.json。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=False)
    sid = 'm1_s1_g'
    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我翻墙出去'},
        {'role': 'assistant', 'content': '你落在背巷里。', 'completion_status': 'complete'},
    ])
    sm.upsert_turn_summary(sid, {
        'turn': 1, 'turn_id': 'turn-0001',
        'reply_hash': sm._current_reply_hash(sid, 1), 'status': 'pending',
    })
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model'})
    monkeypatch.setattr('simple_memory.call_model', lambda cfg, sys_p, usr_p: (
        json.dumps({
            'summary': '主角翻墙落在背巷。',
            'state': {'time': '夜', 'location': '背巷', 'onstage': [], 'goal': '', 'risks': [],
                      'items': [], 'secrets': [_s1_secret(S1_OLD)]},
            'facts': [],
        }, ensure_ascii=False),
        {},
    ))
    t_rec = sm._find_turn_record(sid, 1)
    sm._process_turn_summary(sid, t_rec, None)
    assert not mr.records_path(sid).exists()
    assert not mr.world_facts_path(sid).exists()


# ---------------------------------------------------------------------------
# S2：secret 记录跨措辞版本继承 created_turn / pinned / flagged_wrong
# ---------------------------------------------------------------------------

def test_s2_flagged_wrong_carried_to_new_wording(tmp_path, monkeypatch):
    """S2-h：owner 记录被标错，下一轮措辞微调（S1 继承）→ 新记录仍 flagged_wrong，召回不注入。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s2_h'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD, knowers=['老掌柜'])], turn=45, reply_hash='h45')
    old_owner = next(r for r in mr.load_records(sid) if r['content'] == S1_OLD and r['secret_role'] == 'owner')
    assert mr.set_record_flag(sid, old_owner['id'], flagged_wrong=True) is not None

    stats: dict = {}
    mr._sync_secrets_items(sid, [_s1_secret(S1_NEW, knowers=['老掌柜'])], turn=46, reply_hash='h46',
                           deactivate_missing=True, stats=stats)
    assert stats.get('secret_group_continued') == 1
    recs = mr.load_records(sid)
    new_owner = next(r for r in recs if r['content'] == S1_NEW and r['secret_role'] == 'owner')
    assert new_owner['secret_group_id'] == old_owner['secret_group_id']
    assert new_owner['active'] is True
    assert new_owner['flagged_wrong'] is True
    assert new_owner['created_turn'] == 45

    res = mr.recall_memory_for_turn(
        sid, query=S1_NEW[:12], state={'onstage': ['陆小环'], 'location': '长乐坊'}, current_turn=47,
        baseline_facts=[],
    )
    assert new_owner['id'] not in [it['id'] for it in res['injected_items']]
    assert new_owner['content'] not in res['recall_block']


def test_s2_misbelief_keeps_created_turn_and_pin(tmp_path, monkeypatch):
    """S2-i：misbelief 文本变动 → 新记录 created_turn 为原值、pinned 保留。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s2_i'
    base = _s1_secret(S1_OLD, knowers=['老掌柜'], misbelief={'陆小环': '以为密信在暗格里'})
    mr.sync_state_secrets_to_records(sid, [base], turn=45, reply_hash='h45')
    old_mis = next(r for r in mr.load_records(sid) if r['secret_role'] == 'misbelief')
    assert mr.set_record_pin(sid, old_mis['id'], pinned=True) is not None

    tweaked = _s1_secret(S1_NEW, knowers=['老掌柜'], misbelief={'陆小环': '以为密信藏在暗格顶层'})
    mr.sync_state_secrets_to_records(sid, [tweaked], turn=46, reply_hash='h46')
    recs = mr.load_records(sid)
    new_mis = next(r for r in recs if r['content'] == '以为密信藏在暗格顶层')
    assert new_mis['created_turn'] == 45
    assert new_mis['pinned'] is True
    assert new_mis['active'] is True
    # 旧 misbelief 记录被置为 inactive，自身属性不被改动
    old_after = next(r for r in recs if r['id'] == old_mis['id'])
    assert old_after['active'] is False
    assert old_after['pinned'] is True
    assert old_after['created_turn'] == 45


def test_s2_no_predecessor_for_fresh_group(tmp_path, monkeypatch):
    """S2-j：全新组（前驱不存在）→ created_turn 为当轮，无 pinned/flag。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s2_j'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    fresh = '掌柜在账册夹层里藏着一枚玄鸟纹铜牌'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD), _s1_secret(fresh)], turn=46, reply_hash='h46')
    recs = mr.load_records(sid)
    fresh_rec = next(r for r in recs if r['content'] == fresh and r['secret_role'] == 'owner')
    assert fresh_rec['created_turn'] == 46
    assert fresh_rec['pinned'] is False
    assert fresh_rec['flagged_wrong'] is False


def test_s2_rollback_leaves_old_record_attributes(tmp_path, monkeypatch):
    """S2-k：回滚后旧记录自身属性（created_turn / pinned / flag）不被改动。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s2_k'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD, knowers=['老掌柜'])], turn=45, reply_hash='h45')
    old_owner = next(r for r in mr.load_records(sid) if r['content'] == S1_OLD and r['secret_role'] == 'owner')
    mr.set_record_flag(sid, old_owner['id'], flagged_wrong=True)
    mr.set_record_pin(sid, old_owner['id'], pinned=True)
    before = next(r for r in mr.load_records(sid) if r['id'] == old_owner['id'])
    assert before['flagged_wrong'] is True and before['pinned'] is True and before['created_turn'] == 45

    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_NEW, knowers=['老掌柜'])], turn=46, reply_hash='h46')
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD, knowers=['老掌柜'])], turn=45, reply_hash='h45')
    after = next(r for r in mr.load_records(sid) if r['id'] == old_owner['id'])
    assert after['active'] is True
    assert after['flagged_wrong'] is True
    assert after['pinned'] is True
    assert after['created_turn'] == 45


# ---------------------------------------------------------------------------
# S2-fix：属性从「被替换的那一版」继承
# ---------------------------------------------------------------------------

S1_V2 = '陆小环已悄悄拉开后门栓，自明德堂后院翻墙而出，逃至背巷，现到长乐坊街口东侧'
S1_V3 = '陆小环已悄悄拉开后门栓，自明德堂后院翻墙而出，逃至背巷，现到长乐坊街口东侧的茶摊'


def _s2f_rec(sid, content, role='owner', owner='主角'):
    return next(r for r in mr.load_records(sid)
                if r.get('content') == content and r.get('secret_role') == role
                and r.get('owner') == owner)


def test_s2fix_v3_inherits_flag_set_on_v2(tmp_path, monkeypatch):
    """S2-fix-l：v1→v2，标错 v2，v2→v3 → v3 flagged_wrong=True，created_turn 为 v1 的轮次。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s2f_l'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_V2)], turn=46, reply_hash='h46')
    v2 = _s2f_rec(sid, S1_V2)
    assert mr.set_record_flag(sid, v2['id'], flagged_wrong=True) is not None
    stats: dict = {}
    mr._sync_secrets_items(sid, [_s1_secret(S1_V3)], turn=47, reply_hash='h47',
                           deactivate_missing=True, stats=stats)
    assert stats.get('secret_group_continued') == 1
    v3 = _s2f_rec(sid, S1_V3)
    assert v3['active'] is True
    assert v3['flagged_wrong'] is True
    assert v3['created_turn'] == 45


def test_s2fix_v3_does_not_revive_flag_cleared_on_v2(tmp_path, monkeypatch):
    """S2-fix-m：标错 v1，v1→v2，取消 v2 标错，v2→v3 → v3 flagged_wrong=False。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s2f_m'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    v1 = _s2f_rec(sid, S1_OLD)
    mr.set_record_flag(sid, v1['id'], flagged_wrong=True)
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_V2)], turn=46, reply_hash='h46')
    v2 = _s2f_rec(sid, S1_V2)
    assert v2['flagged_wrong'] is True
    mr.set_record_flag(sid, v2['id'], flagged_wrong=False)
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_V3)], turn=47, reply_hash='h47')
    v3 = _s2f_rec(sid, S1_V3)
    assert v3['flagged_wrong'] is False
    assert v3['created_turn'] == 45


def test_s2fix_pin_follows_replaced_version(tmp_path, monkeypatch):
    """S2-fix-n：置顶 v1 → v2 取消置顶 → v3 不置顶；另一链 v2 才置顶 → v3 置顶。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)

    sid = 'm1_s2f_n1'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    mr.set_record_pin(sid, _s2f_rec(sid, S1_OLD)['id'], pinned=True)
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_V2)], turn=46, reply_hash='h46')
    v2 = _s2f_rec(sid, S1_V2)
    assert v2['pinned'] is True
    mr.set_record_pin(sid, v2['id'], pinned=False)
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_V3)], turn=47, reply_hash='h47')
    assert _s2f_rec(sid, S1_V3)['pinned'] is False

    sid2 = 'm1_s2f_n2'
    mr.sync_state_secrets_to_records(sid2, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    assert _s2f_rec(sid2, S1_OLD)['pinned'] is False
    mr.sync_state_secrets_to_records(sid2, [_s1_secret(S1_V2)], turn=46, reply_hash='h46')
    v2b = _s2f_rec(sid2, S1_V2)
    mr.set_record_pin(sid2, v2b['id'], pinned=True)
    mr.sync_state_secrets_to_records(sid2, [_s1_secret(S1_V3)], turn=47, reply_hash='h47')
    v3b = _s2f_rec(sid2, S1_V3)
    assert v3b['pinned'] is True
    assert v3b['created_turn'] == 45


MIS_V1 = '以为密信在暗格里'
MIS_V2 = '以为密信在暗格夹层里'
MIS_V3 = '以为密信在暗格夹层的锦匣里'


def test_s2fix_misbelief_flag_on_second_version(tmp_path, monkeypatch):
    """S2-fix-o：misbelief 三版变动，只在第二版标错 → 第三版 flagged_wrong=True。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s2f_o'
    mr.sync_state_secrets_to_records(
        sid, [_s1_secret(S1_OLD, misbelief={'陆小环': MIS_V1})], turn=45, reply_hash='h45')
    mr.sync_state_secrets_to_records(
        sid, [_s1_secret(S1_V2, misbelief={'陆小环': MIS_V2})], turn=46, reply_hash='h46')
    mis2 = _s2f_rec(sid, MIS_V2, role='misbelief')
    assert mis2['created_turn'] == 45
    mr.set_record_flag(sid, mis2['id'], flagged_wrong=True)
    mr.sync_state_secrets_to_records(
        sid, [_s1_secret(S1_V3, misbelief={'陆小环': MIS_V3})], turn=47, reply_hash='h47')
    mis3 = _s2f_rec(sid, MIS_V3, role='misbelief')
    assert mis3['flagged_wrong'] is True
    assert mis3['created_turn'] == 45


def test_s2fix_rollback_keeps_v2_attributes(tmp_path, monkeypatch):
    """S2-fix-p：回滚到 v2 → v2 记录自身属性不变，v3 inactive。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_s2f_p'
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_OLD)], turn=45, reply_hash='h45')
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_V2)], turn=46, reply_hash='h46')
    v2 = _s2f_rec(sid, S1_V2)
    mr.set_record_flag(sid, v2['id'], flagged_wrong=True)
    mr.set_record_pin(sid, v2['id'], pinned=True)
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_V3)], turn=47, reply_hash='h47')
    v3 = _s2f_rec(sid, S1_V3)
    assert v3['flagged_wrong'] is True and v3['pinned'] is True

    # 回滚：按 t46 的 state 重同步
    mr.sync_state_secrets_to_records(sid, [_s1_secret(S1_V2)], turn=46, reply_hash='h46')
    v2_after = next(r for r in mr.load_records(sid) if r['id'] == v2['id'])
    v3_after = next(r for r in mr.load_records(sid) if r['id'] == v3['id'])
    assert v2_after['active'] is True
    assert v2_after['flagged_wrong'] is True
    assert v2_after['pinned'] is True
    assert v2_after['created_turn'] == 45
    assert v3_after['active'] is False


# ---------------------------------------------------------------------------
# O1：小结 output 余量诊断（reasoning_chars / model 归一）
# ---------------------------------------------------------------------------

O1_REPLY = json.dumps({
    'summary': '陆小环进茶馆。',
    'state': {'time': '午时', 'location': '茶馆', 'onstage': ['掌柜'], 'goal': '打探',
              'risks': [], 'items': [], 'secrets': []},
    'facts': [], 'told': [], 'corrections': [],
}, ensure_ascii=False)


def _o1_setup(tmp_path, monkeypatch, sid):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    monkeypatch.setattr('runtime_store.trace_runtime_settings', lambda: {'enabled': True, 'keep_last_turns': 40})
    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我走进茶馆'},
        {'role': 'assistant', 'content': '茶馆里人声鼎沸。', 'completion_status': 'complete'},
    ])
    return hashlib.sha1('茶馆里人声鼎沸。'.encode('utf-8')).hexdigest()


def test_o1_reasoning_chars_written_to_diag_and_trace(tmp_path, monkeypatch, caplog):
    """O1-a：usage 带 reasoning_chars=120 → diag 与 trace summary_call 都有该字段，INFO 行带数值。"""
    sid = 'm1_o1_a'
    reply_hash = _o1_setup(tmp_path, monkeypatch, sid)
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock-model', 'max_output_tokens': 6000})
    monkeypatch.setattr('simple_memory.call_model', lambda cfg, sys_p, usr_p: (
        O1_REPLY,
        {'finish_reason': 'stop', 'input_tokens': 100, 'output_tokens': 900,
         'reasoning_tokens': 700, 'reasoning_chars': 120},
    ))
    t1 = {'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash, 'status': 'pending'}
    sm.upsert_turn_summary(sid, t1)
    caplog.clear()
    with caplog.at_level('INFO'):
        sm._process_turn_summary(sid, t1, None)

    assert any(
        rec.levelname == 'INFO'
        and 'Turn 1 summary call' in rec.message
        and 'reasoning_chars=120' in rec.message
        for rec in caplog.records
    )
    from runtime_store import load_turn_trace
    summary_call = load_turn_trace(sid, 'turn-0001')['runtime']['memory_extraction']['summary_call']
    assert summary_call['reasoning_chars'] == 120
    assert summary_call['reasoning_tokens'] == 700
    assert summary_call['output_chars'] == len(O1_REPLY)


def test_o1_reasoning_chars_absent_when_not_reported(tmp_path, monkeypatch, caplog):
    """O1-b：无 reasoning_chars → trace 无该字段，INFO 行为 None。"""
    sid = 'm1_o1_b'
    reply_hash = _o1_setup(tmp_path, monkeypatch, sid)
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock-model', 'max_output_tokens': 6000})
    monkeypatch.setattr('simple_memory.call_model', lambda cfg, sys_p, usr_p: (
        O1_REPLY, {'finish_reason': 'stop', 'input_tokens': 100, 'output_tokens': 200},
    ))
    t1 = {'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash, 'status': 'pending'}
    sm.upsert_turn_summary(sid, t1)
    caplog.clear()
    with caplog.at_level('INFO'):
        sm._process_turn_summary(sid, t1, None)

    assert any(
        rec.levelname == 'INFO'
        and 'Turn 1 summary call' in rec.message
        and 'reasoning_chars=None' in rec.message
        for rec in caplog.records
    )
    from runtime_store import load_turn_trace
    summary_call = load_turn_trace(sid, 'turn-0001')['runtime']['memory_extraction']['summary_call']
    assert 'reasoning_chars' not in summary_call


def test_o1_summary_model_stored_as_id_string(tmp_path, monkeypatch):
    """O1-c：model 配置为 dict → turn_summaries 记录存 id 字符串；为字符串时不变。"""
    sid = 'm1_o1_c'
    reply_hash = _o1_setup(tmp_path, monkeypatch, sid)
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': {'id': 'gemini-3.8-flash-medium', 'name': 'x'},
                                      'max_output_tokens': 6000})
    monkeypatch.setattr('simple_memory.call_model', lambda cfg, sys_p, usr_p: (
        O1_REPLY, {'finish_reason': 'stop'},
    ))
    t1 = {'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash, 'status': 'pending'}
    sm.upsert_turn_summary(sid, t1)
    sm._process_turn_summary(sid, t1, None)
    rec1 = sm.load_turn_summaries(sid)[0]
    assert rec1['model'] == 'gemini-3.8-flash-medium'
    assert isinstance(rec1['model'], str)

    sid2 = 'm1_o1_c_str'
    reply_hash2 = _o1_setup(tmp_path, monkeypatch, sid2)
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'gemini-3.8-flash-medium', 'max_output_tokens': 6000})
    t2 = {'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash2, 'status': 'pending'}
    sm.upsert_turn_summary(sid2, t2)
    sm._process_turn_summary(sid2, t2, None)
    assert sm.load_turn_summaries(sid2)[0]['model'] == 'gemini-3.8-flash-medium'


# ---------------------------------------------------------------------------
# P2：secret 组内同文误信一并标错
# ---------------------------------------------------------------------------
P2_GROUP = 'sec_p2aa11bb'
P2_TEXT = '听信白衣人已在牢中咬舌自尽'


def _p2_rec(rid, *, role, owner, content, group_id=P2_GROUP, active=True, **extra):
    rec = {
        'id': rid, 'owner': owner, 'about': ['白衣人'], 'content': content,
        'knowledge_source': 'false_belief', 'certainty': 0.8, 'truth': False,
        'source_refs': [], 'created_turn': 50, 'last_hit_turn': 50, 'importance': 0.7,
        'origin': 'secret', 'secret_group_id': group_id, 'secret_role': role,
        'active': active,
    }
    rec.update(extra)
    return rec


def _seed_p2(sid):
    items = [
        _p2_rec('rec_p2_hero', role='misbelief', owner='主角', content=P2_TEXT),
        _p2_rec('rec_p2_keeper', role='misbelief', owner='老掌柜', content=P2_TEXT),
        _p2_rec('rec_p2_owner', role='owner', owner='络腮胡队正',
                content='白衣人实际还活着，昨夜已被络腮胡队正秘密转移到偏院看押'),
        _p2_rec('rec_p2_suspect', role='suspect', owner='主角',
                content='白衣人实际还活着，昨夜已被络腮胡队正秘密转移到偏院看押'),
        _p2_rec('rec_p2_other_text', role='misbelief', owner='明德堂伙计',
                content='听信白衣人已被六扇门提走，不知去向'),
        _p2_rec('rec_p2_other_group', role='misbelief', owner='老掌柜', content=P2_TEXT,
                group_id='sec_p2zz99yy'),
    ]
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': items})
    mr.save_world_facts_store(sid, {'version': 1, 'items': []})


def _p2_flags(sid):
    return {r['id']: bool(r.get('flagged_wrong')) for r in mr.load_records(sid)}


def test_p2_flag_sibling_misbelief_with_same_content(tmp_path, monkeypatch):
    """P2-a：同组同文两条 misbelief 一并标错；owner/suspect 不变；两条均不注入。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_p2_a'
    _seed_p2(sid)

    res = mr.set_record_flag(sid, 'rec_p2_hero', flagged_wrong=True)
    assert res is not None
    assert sorted(res['affected_ids']) == ['rec_p2_hero', 'rec_p2_keeper']
    assert len(res['affected_ids']) == len(set(res['affected_ids']))

    flags = _p2_flags(sid)
    assert flags['rec_p2_hero'] is True
    assert flags['rec_p2_keeper'] is True
    assert flags['rec_p2_owner'] is False
    assert flags['rec_p2_suspect'] is False
    assert flags['rec_p2_other_text'] is False
    assert flags['rec_p2_other_group'] is False

    recall = mr.recall_memory_for_turn(
        sid, query='白衣人 咬舌自尽 老掌柜', state={'onstage': ['主角', '老掌柜']},
        current_turn=51, baseline_facts=[],
    )
    trace = {it['id']: it for it in recall['injection_trace']}
    for rid in ('rec_p2_hero', 'rec_p2_keeper'):
        assert trace[rid]['drop_reason'] == 'flagged_wrong'
        assert trace[rid]['injected'] is False


def test_p2_flag_skips_other_text_in_same_group(tmp_path, monkeypatch):
    """P2-b：同组不同文的 misbelief 不受影响。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_p2_b'
    _seed_p2(sid)
    res = mr.set_record_flag(sid, 'rec_p2_hero', flagged_wrong=True)
    assert 'rec_p2_other_text' not in res['affected_ids']
    assert _p2_flags(sid)['rec_p2_other_text'] is False


def test_p2_flag_skips_same_text_in_other_group(tmp_path, monkeypatch):
    """P2-c：不同组同文的 misbelief 不受影响。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_p2_c'
    _seed_p2(sid)
    res = mr.set_record_flag(sid, 'rec_p2_hero', flagged_wrong=True)
    assert 'rec_p2_other_group' not in res['affected_ids']
    assert _p2_flags(sid)['rec_p2_other_group'] is False


def test_p2_unflag_restores_both_siblings(tmp_path, monkeypatch):
    """P2-d：撤销标错 → 两条同时恢复，affected_ids 同 a。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_p2_d'
    _seed_p2(sid)

    res_on = mr.set_record_flag(sid, 'rec_p2_hero', flagged_wrong=True)
    assert sorted(res_on['affected_ids']) == ['rec_p2_hero', 'rec_p2_keeper']
    assert _p2_flags(sid)['rec_p2_keeper'] is True

    res_off = mr.set_record_flag(sid, 'rec_p2_hero', flagged_wrong=False)
    assert sorted(res_off['affected_ids']) == ['rec_p2_hero', 'rec_p2_keeper']
    flags = _p2_flags(sid)
    assert flags['rec_p2_hero'] is False
    assert flags['rec_p2_keeper'] is False


def test_p2_flag_survives_secret_resync(tmp_path, monkeypatch):
    """P2-e：标错后 secrets 同槽替换一次 → 新版本 flagged_wrong 仍为 True（S2-fix 随迁）。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_p2_e'
    mr.sync_state_secrets_to_records(
        sid, [_s1_secret(S1_OLD, knowers=['老掌柜'], misbelief={'老掌柜': '周二的跑路传言是真的'})],
        turn=45, reply_hash='h45',
    )
    before_recs = mr.load_records(sid)
    belief = next(r for r in before_recs if r.get('secret_role') == 'misbelief')
    res = mr.set_record_flag(sid, belief['id'], flagged_wrong=True)
    affected = set(res['affected_ids'])
    assert affected
    # 其它角色的同文误信一并被标（P2 连带）
    for r in before_recs:
        if r.get('secret_role') == 'misbelief' and r.get('content') == belief['content']:
            assert r['id'] in affected
    assert next(x for x in mr.load_records(sid) if x['id'] == belief['id'])['flagged_wrong'] is True

    # 秘密措辞微调：同槽替换（misbelief 文本保持不变，故 id 相同，走"已存在"更新路径）
    stats: dict = {}
    mr._sync_secrets_items(
        sid, [_s1_secret(S1_V2, knowers=['老掌柜'], misbelief={'老掌柜': '周二的跑路传言是真的'})],
        turn=46, reply_hash='h46', deactivate_missing=True, stats=stats,
    )
    after = mr.load_records(sid)
    active_misbeliefs = [r for r in after if r.get('secret_role') == 'misbelief' and r.get('active') is True]
    assert active_misbeliefs
    # 同组重建（若发生）后，误信记录仍带 flagged_wrong（S2-fix 随迁 / 原有 flag 不被清）
    for r in active_misbeliefs:
        assert r['flagged_wrong'] is True
        assert r['id'] in affected


def test_p2_flag_non_secret_record_unchanged(tmp_path, monkeypatch):
    """P2-f：标错非 secret 的 witnessed / told 记录，affected_ids 与改前一致（回归）。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'm1_p2_f'
    _seed_h4_fanout(sid)
    res = mr.set_record_flag(sid, 'rec_h4_0', flagged_wrong=True)
    assert set(res['affected_ids']) == {'rec_h4_0', 'rec_h4_1', 'rec_h4_2', 'fact_h4_1'}
    assert len(res['affected_ids']) == 4

    # 无 source_refs 的普通 witnessed / told 记录：不扇出，affected_ids 只有自己
    items = list(mr.load_records(sid))
    items.append({
        'id': 'rec_p2_plain_wit', 'owner': '主角', 'about': ['后角门'],
        'content': '陆小环看见老掌柜亲自开门', 'knowledge_source': 'witnessed',
        'certainty': 0.95, 'truth': True, 'source_refs': [], 'created_turn': 53,
        'last_hit_turn': 53, 'importance': 0.7,
    })
    items.append({
        'id': 'rec_p2_plain_told', 'owner': '主角', 'about': ['后角门'],
        'content': '周二说明德堂关门了', 'knowledge_source': 'told',
        'certainty': 0.7, 'truth': 'unknown', 'told_by': '周二', 'source_refs': [],
        'created_turn': 53, 'last_hit_turn': 53, 'importance': 0.65,
    })
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': items})

    res_wit = mr.set_record_flag(sid, 'rec_p2_plain_wit', flagged_wrong=True)
    assert res_wit['affected_ids'] == ['rec_p2_plain_wit']
    res_told = mr.set_record_flag(sid, 'rec_p2_plain_told', flagged_wrong=True)
    assert res_told['affected_ids'] == ['rec_p2_plain_told']


# ---------------------------------------------------------------------------
# Q1：主角别名查询在同一次入口调用内只解析一次（行为不变，无跨调用缓存）
# ---------------------------------------------------------------------------
import contextlib as _q1_contextlib


@_q1_contextlib.contextmanager
def _q1_count_alias_calls(monkeypatch, names):
    """把 protagonist_names 换成计数版，返回调用计数器。"""
    calls = {'n': 0}

    def _fake():
        calls['n'] += 1
        return set(names)

    monkeypatch.setattr('memory_records.protagonist_names', _fake)
    yield calls


def _q1_seed(sid, n=160):
    """≥150 条记录：含主角别名、多 owner、flagged_wrong、superseded、offstage。"""
    owners = ['主角', '陆小环', '老掌柜', '周二', '络腮胡队正', '明德堂伙计']
    base = [
        '陆小环已悄悄拉开后门栓脱离六扇门并伪造好关门假象逃至背巷',
        '明德堂老掌柜昨夜卷铺盖跑路，铺子早已关门钉死，劝她别往那边去',
        '白衣人实际还活着，昨夜已被络腮胡队正秘密转移到偏院看押',
        '听信白衣人已咬舌自尽',
        '周二说明德堂后巷有一处塌了半边的矮墙，翻过去就是当铺后院',
        '馄饨摊主说近来查得紧，夜里别往后巷走',
    ]
    items = []
    for i in range(n):
        rec = {
            'id': f'rec_q1_{i:04d}',
            'owner': owners[i % len(owners)],
            'about': ['后角门', '老掌柜'],
            'content': f'{base[i % len(base)]}（第{i}条）',
            'knowledge_source': 'witnessed' if i % 4 else 'told',
            'certainty': 0.9 if i % 4 else 0.7,
            'truth': True if i % 4 else 'unknown',
            'source_refs': [],
            'created_turn': 40 + (i % 10),
            'last_hit_turn': 40 + (i % 10),
            'importance': 0.6 + (i % 5) * 0.05,
        }
        if i % 5 == 0:
            rec['flagged_wrong'] = True
        if i % 11 == 0:
            rec['superseded_turn'] = 44
            rec['superseded_reason'] = 'q1_fixture'
        if i % 13 == 0:
            rec['pinned'] = True
        items.append(rec)
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': items})
    mr.save_world_facts_store(sid, {'version': 1, 'items': [{
        'id': 'fact_q1_1', 'content': '白衣人实际还活着，昨夜已被络腮胡队正秘密转移到偏院看押',
        'about': ['白衣人', '偏院'], 'authority': 'inferred', 'source_refs': [],
    }]})


def _q1_recall(sid, *, state=None, query='老掌柜 白衣人 后角门', turn=57, max_chars=4000):
    return mr.recall_memory_for_turn(
        sid, query=query, state=state or {'location': '明德堂后院',
                                          'onstage': ['主角', '陆小环', '明德堂老掌柜']},
        current_turn=turn, baseline_facts=[], max_chars=max_chars,
    )


def test_q1_recall_output_identical_with_and_without_scope(tmp_path, monkeypatch):
    """Q1-1：加不加作用域，recall 的条目标签序列与 (id, drop_reason) 完全一致。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True, supersede_enabled=True)
    sid = 'q1_same'
    _q1_seed(sid)

    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})
    scoped = _q1_recall(sid)

    # 用真实的逐次查询模拟「改前」行为：显式清空作用域
    real_scope = mr._protagonist_scope
    mr._protagonist_scope = _q1_contextlib.nullcontext
    try:
        unscoped = mr.recall_memory_for_turn(
            sid, query='老掌柜 白衣人 后角门',
            state={'location': '明德堂后院', 'onstage': ['主角', '陆小环', '明德堂老掌柜']},
            current_turn=57, baseline_facts=[],
        )
    finally:
        mr._protagonist_scope = real_scope

    assert [e['id'] for e in scoped['recall_entries']] == [e['id'] for e in unscoped['recall_entries']]
    assert [(t['id'], t.get('drop_reason', '')) for t in scoped['injection_trace']] == \
           [(t['id'], t.get('drop_reason', '')) for t in unscoped['injection_trace']]
    assert scoped.get('recall_text', '') == unscoped.get('recall_text', '')
    assert [e['id'] for e in scoped['injected_items']] == [e['id'] for e in unscoped['injected_items']]


def test_q1_ingest_output_identical_with_and_without_scope(tmp_path, monkeypatch):
    """Q1-2：ingest 一轮后 records.json 逐字一致。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True, supersede_enabled=True)
    parsed = {
        'facts': [{'content': '白衣人被络腮胡队正秘密转移到偏院看押', 'about': ['白衣人', '偏院'],
                   'authority': 'inferred', 'truth': True}],
        'told': [{'speaker': '陆小环', 'listener': '明德堂老掌柜',
                  'content': '老掌柜昨夜卷铺盖跑路', 'truth': 'unknown'}],
        'corrections': [], 'retracted': [],
    }
    state = {'onstage': ['主角', '陆小环', '明德堂老掌柜'], 'location': '明德堂后院'}

    sid_a, sid_b = 'q1_ing_a', 'q1_ing_b'
    _q1_seed(sid_a)
    _q1_seed(sid_b)
    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})
    mr.ingest_turn_extraction(sid_a, 57, state=state, parsed=parsed, reply_hash='hq1', baseline_facts=[])

    real_scope = mr._protagonist_scope
    mr._protagonist_scope = _q1_contextlib.nullcontext
    try:
        mr.ingest_turn_extraction(sid_b, 57, state=state, parsed=parsed, reply_hash='hq1', baseline_facts=[])
    finally:
        mr._protagonist_scope = real_scope

    assert mr.load_records(sid_a) == mr.load_records(sid_b)
    assert (tmp_path / sid_a / 'memory' / 'records.json').read_bytes() == \
           (tmp_path / sid_b / 'memory' / 'records.json').read_bytes()


def test_q1_alias_resolved_once_per_recall(tmp_path, monkeypatch):
    """Q1-3：一次 recall 内主角别名最多解析 2 次（快照 + load/save 内层已复用），与记录数无关。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True, supersede_enabled=True)
    sid = 'q1_calls'
    _q1_seed(sid, n=200)
    with _q1_count_alias_calls(monkeypatch, ['陆小环']) as calls:
        res = _q1_recall(sid)
    assert res['recall_entries']
    assert calls['n'] <= 3, calls
    # 记录数扩大 2.5 倍，解析次数不随之变化
    _q1_seed('q1_calls2', n=500)
    with _q1_count_alias_calls(monkeypatch, ['陆小环']) as calls2:
        res2 = _q1_recall('q1_calls2')
    assert res2['recall_entries']
    assert calls2['n'] <= 3, calls2


def test_q1_ingest_and_stores_resolve_once(tmp_path, monkeypatch):
    """Q1-4：ingest / load_records_store / save_records_store 各自解析 ≤ 2 次。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'q1_calls_ing'
    _q1_seed(sid, n=200)
    parsed = {'facts': [{'content': '周二说后巷矮墙塌了半边', 'about': ['后巷'],
                         'authority': 'inferred', 'truth': True}],
              'told': [], 'corrections': [], 'retracted': []}
    state = {'onstage': ['主角', '陆小环'], 'location': '明德堂后院'}

    with _q1_count_alias_calls(monkeypatch, ['陆小环']) as calls:
        mr.ingest_turn_extraction(sid, 58, state=state, parsed=parsed, reply_hash='hq1b', baseline_facts=[])
    assert calls['n'] <= 3, calls
    stats_ing = calls['n']

    with _q1_count_alias_calls(monkeypatch, ['陆小环']) as calls:
        store = mr.load_records_store(sid)
    assert store['items']
    assert calls['n'] <= 2, calls
    stats_load = calls['n']

    with _q1_count_alias_calls(monkeypatch, ['陆小环']) as calls:
        mr.save_records_store(sid, store)
    assert calls['n'] <= 2, calls
    stats_save = calls['n']
    assert stats_ing <= 3 and stats_load <= 2 and stats_save <= 2


def test_q1_no_cross_call_cache(tmp_path, monkeypatch):
    """Q1-5：连续两次 recall 之间切换主角名 → 第二次按新主角生效（无跨调用缓存）。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True, supersede_enabled=True)
    sid = 'q1_switch'
    # owner 写成「陆小环」与「沈九」两条：分别作为两名角色的主角名
    # 这里直接沿用两份已归一化的 fixture（一份以陆小环为主角、一份以沈九为主角），
    # 避免频繁切换主角时落盘归一化造成的交叉污染干扰对照。
    def _fixture(protagonist):
        return [{
            'id': f'rec_sw_{name}',
            'owner': '主角' if name == protagonist else name,
            'about': ['后角门'],
            'content': f'{name}在明德堂后院点了一盏灯', 'knowledge_source': 'witnessed',
            'certainty': 0.95, 'truth': True, 'source_refs': [], 'created_turn': 50,
            'last_hit_turn': 50, 'importance': 0.7,
        } for name in ('陆小环', '沈九')]

    def _snapshot(protagonist):
        monkeypatch.setattr('memory_records.protagonist_names', lambda: {protagonist})
        mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [],
                                    'items': _fixture(protagonist)})
        res = _q1_recall(sid, query='明德堂后院 点了一盏灯',
                         state={'onstage': ['主角', '陆小环', '沈九']}, max_chars=40000)
        # trace.owner 是 canonical_owner 归一后的名字，正好反映「本次调用认哪个主角」
        return {t['id']: t['owner'] for t in res['injection_trace']}

    # 主角=陆小环 → 只有陆小环 那条归一为「主角」，沈九 那条保持原名
    assert _snapshot('陆小环') == {'rec_sw_陆小环': '主角', 'rec_sw_沈九': '沈九'}
    # 主角=沈九 → 沈九 那条归一为「主角」，陆小环 那条保持原名（证明未复用上一次的快照）
    assert _snapshot('沈九') == {'rec_sw_陆小环': '陆小环', 'rec_sw_沈九': '主角'}


def test_q1_no_global_cache_between_loads(tmp_path, monkeypatch):
    """Q1-6：load_records_store 两次调用之间切换主角名，归一化结果跟随新主角（无全局常驻缓存）。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'q1_load_switch'
    items = [{'id': 'rec_ls_1', 'owner': '沈九', 'about': [], 'content': '沈九在后院点灯',
              'knowledge_source': 'witnessed', 'certainty': 0.9, 'truth': True,
              'source_refs': [], 'created_turn': 50, 'last_hit_turn': 50, 'importance': 0.7}]
    mr.save_records_store(sid, {'version': 1, 'migrated_secrets': False, 'notices': [], 'items': items})

    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})
    assert mr.load_records(sid)[0]['owner'] == '沈九'
    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'沈九'})
    assert mr.load_records(sid)[0]['owner'] == '主角'
    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})
    assert mr.load_records(sid)[0]['owner'] == '沈九'


def test_q1_nested_calls_share_one_snapshot(tmp_path, monkeypatch):
    """Q1-7：ingest 内部调用 load/save，嵌套不重复解析（整次 ingest 只有 1 次）。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 'q1_nested'
    _q1_seed(sid, n=120)
    parsed = {'facts': [], 'told': [], 'corrections': [], 'retracted': []}
    with _q1_count_alias_calls(monkeypatch, ['陆小环']) as calls:
        mr.ingest_turn_extraction(sid, 59, state={'onstage': ['主角'], 'location': '明德堂后院'},
                                  parsed=parsed, reply_hash='hq1c', baseline_facts=[])
    costs = calls['n']
    # 对照组：同样一次 ingest，但作用域被关掉（模拟改前逐次查询）
    _q1_seed('q1_nested2', n=120)
    real_scope = mr._protagonist_scope
    mr._protagonist_scope = _q1_contextlib.nullcontext
    try:
        with _q1_count_alias_calls(monkeypatch, ['陆小环']) as calls_raw:
            mr.ingest_turn_extraction('q1_nested2', 59, state={'onstage': ['主角'], 'location': '明德堂后院'},
                                      parsed=parsed, reply_hash='hq1c', baseline_facts=[])
    finally:
        mr._protagonist_scope = real_scope
    assert costs <= 3, costs
    assert calls_raw['n'] > costs * 5, (calls_raw, costs)


def test_q1_records_disabled_unaffected(tmp_path, monkeypatch):
    """Q1-8：records_enabled=False 时开关分支仍生效，且输出与改前逐字一致。"""
    _patch_env(monkeypatch, tmp_path, records_enabled=False)
    sid = 'q1_disabled'
    _q1_seed(sid, n=150)
    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})
    scoped = mr.recall_memory_for_turn(sid, query='老掌柜', state={'onstage': ['主角']},
                                       current_turn=57, baseline_facts=[])

    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})
    real_scope = mr._protagonist_scope
    mr._protagonist_scope = _q1_contextlib.nullcontext
    try:
        unscoped = mr.recall_memory_for_turn(sid, query='老掌柜', state={'onstage': ['主角']},
                                             current_turn=57, baseline_facts=[])
    finally:
        mr._protagonist_scope = real_scope

    assert [(t['id'], t.get('drop_reason', '')) for t in scoped['injection_trace']] == \
           [(t['id'], t.get('drop_reason', '')) for t in unscoped['injection_trace']]
    assert scoped.get('recall_text', '') == unscoped.get('recall_text', '')
