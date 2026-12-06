#!/usr/bin/env python3
"""P0 回归测试：V3 state.json 键名映射（onstage/risks/goal -> onstage_npcs/immediate_risks/immediate_goal）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import json
from context_builder import build_runtime_context
from arbiter_runtime import build_candidate_events
from runtime_store import load_state
from simple_memory import save_simple_state


def _patch_session_dir(monkeypatch, tmp_path):
    def _fake_resolve(sid, create=False):
        d = tmp_path / sid
        if create:
            d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr('runtime_store.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('simple_memory.resolve_session_dir', _fake_resolve)


def test_build_runtime_context_reads_v3_state_keys_for_arbiter(tmp_path, monkeypatch):
    session_id = 'p0_v3_state_session'
    _patch_session_dir(monkeypatch, tmp_path)

    # 写入 V3 格式的 memory/state.json（仅含 onstage / risks / goal）
    save_simple_state(session_id, {
        'time': '戌时',
        'location': '青石镇药铺',
        'onstage': ['林大夫', '小六子'],
        'risks': ['药铺外有可疑观察者盯梢，存在暴露风险'],
        'goal': '打探井水异常',
    })

    user_text = '悄悄潜行躲在门外偷听，看看是谁在盯梢'
    runtime_ctx = build_runtime_context(session_id, user_text)
    scene_facts = runtime_ctx['scene_facts']

    assert scene_facts['onstage_npcs'] == ['林大夫', '小六子']
    assert scene_facts['immediate_risks'] == ['药铺外有可疑观察者盯梢，存在暴露风险']
    assert scene_facts['immediate_goal'] == ['打探井水异常']

    events = build_candidate_events(user_text, scene_facts)
    assert events
    assert events[0]['actors']['target'] == ['林大夫', '小六子']
    assert events[0]['state_slice']['known_risks'] == ['药铺外有可疑观察者盯梢，存在暴露风险']


def test_load_state_prefers_new_keys_and_falls_back_to_old_keys(tmp_path, monkeypatch):
    session_id = 'p0_fallback_session'
    _patch_session_dir(monkeypatch, tmp_path)

    mem_dir = tmp_path / session_id / 'memory'
    mem_dir.mkdir(parents=True, exist_ok=True)

    # 1. 仅旧键兜底
    (mem_dir / 'state.json').write_text(json.dumps({
        'onstage_npcs': ['旧人物'],
        'immediate_risks': ['旧风险'],
        'immediate_goal': '旧目标',
    }, ensure_ascii=False), encoding='utf-8')
    loaded_old = load_state(session_id)
    assert loaded_old['onstage'] == ['旧人物']
    assert loaded_old['onstage_npcs'] == ['旧人物']
    assert loaded_old['risks'] == ['旧风险']
    assert loaded_old['immediate_risks'] == ['旧风险']
    assert loaded_old['goal'] == '旧目标'
    assert loaded_old['immediate_goal'] == '旧目标'

    # 2. 新旧并存时，新键优先
    (mem_dir / 'state.json').write_text(json.dumps({
        'onstage': ['新人物'],
        'onstage_npcs': ['旧人物'],
        'risks': ['新风险'],
        'immediate_risks': ['旧风险'],
        'goal': '新目标',
        'immediate_goal': '旧目标',
    }, ensure_ascii=False), encoding='utf-8')
    loaded_both = load_state(session_id)
    assert loaded_both['onstage'] == ['新人物']
    assert loaded_both['onstage_npcs'] == ['新人物']
    assert loaded_both['risks'] == ['新风险']
    assert loaded_both['immediate_risks'] == ['新风险']
    assert loaded_both['goal'] == '新目标'
    assert loaded_both['immediate_goal'] == '新目标'


def test_save_state_strips_alias_keys_and_preserves_legacy_onstage_npcs_write(tmp_path, monkeypatch):
    session_id = 'p0_legacy_write_session'
    _patch_session_dir(monkeypatch, tmp_path)
    from runtime_store import save_state

    # 1. 旧代码直接写 onstage_npcs / immediate_risks / immediate_goal
    save_state(session_id, {
        'onstage_npcs': ['张三'],
        'immediate_risks': ['门外有埋伏'],
        'immediate_goal': '逃离客栈',
    })
    raw_disk = json.loads((tmp_path / session_id / 'memory' / 'state.json').read_text(encoding='utf-8'))
    assert 'onstage_npcs' not in raw_disk
    assert 'immediate_risks' not in raw_disk
    assert 'immediate_goal' not in raw_disk
    assert raw_disk['onstage'] == ['张三']

    loaded = load_state(session_id)
    assert loaded['onstage'] == ['张三']
    assert loaded['onstage_npcs'] == ['张三']

    # 2. 旧代码先 load_state 再改写 onstage_npcs 后 save_state，load_state 仍能读到新值
    loaded['onstage_npcs'] = ['李四']
    save_state(session_id, loaded)
    reloaded = load_state(session_id)
    assert reloaded['onstage'] == ['李四']
    assert reloaded['onstage_npcs'] == ['李四']
