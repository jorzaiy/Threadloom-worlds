#!/usr/bin/env python3
"""P-2（port from prod 537c8f7）：大/超级总结记录的 model 字段存字符串。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

FIVE = ('## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n'
        '## 设定\n无\n\n## 秘密与知情\n无')


def _patch_session(monkeypatch, tmp_path, sid):
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda s, create=False: tmp_path / s)


def _seed_turns(sid, n=10):
    sm.save_turn_summaries(sid, [
        {'turn': t, 'turn_id': f'turn-{t:04d}', 'summary': f'第{t}轮：陆小环在后院点灯。', 'status': 'ok',
         'reply_hash': f'h{t}', 'model': 'mock', 'state_after': {'time': '夜', 'location': '后院'}}
        for t in range(1, n + 1)
    ])


def _seed_bigs(sid, n=5):
    sm.save_big_summaries(sid, [{
        'index': 0, 'turn_start': -9, 'turn_end': 0, 'status': 'ok',
        'content': '## 人物档案\n★ 陆小环：主角。\n\n## 剧情\n前情。', 'edited': False, 'stale': False,
    }] + [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': FIVE, 'edited': False, 'stale': False}
        for i in range(1, n + 1)
    ])


def _patch(monkeypatch, model_value, records=False):
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda r: {'model': model_value, 'max_output_tokens': 4000, 'stream': False})
    monkeypatch.setattr('simple_memory.call_model', lambda c, s, u: (FIVE, {}))
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: records)


def _gen(target, sid):
    if target == 'big':
        return sm.generate_big_summary(sid, 1, big_every=10)
    return sm.generate_super_summary(sid, 1, big_every=10, super_every=5)


# P2-1/P2-2：model 为 dict -> 存 id 字符串
@pytest.mark.parametrize('target', ['big', 'super'])
def test_p2_dict_model_stored_as_id(target, tmp_path, monkeypatch):
    sid = f'p2_dict_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid); _seed_bigs(sid)
    _patch(monkeypatch, {'id': 'deepseek-ai/DeepSeek-V4.1-Flash-1017', 'name': 'ignored'})
    rec = _gen(target, sid)
    assert rec['model'] == 'deepseek-ai/DeepSeek-V4.1-Flash-1017'
    assert isinstance(rec['model'], str)


# P2-3/P2-4：model 为字符串 -> 原样
@pytest.mark.parametrize('target', ['big', 'super'])
def test_p2_str_model_kept_verbatim(target, tmp_path, monkeypatch):
    sid = f'p2_str_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid); _seed_bigs(sid)
    _patch(monkeypatch, 'claude-opus-4.6')
    rec = _gen(target, sid)
    assert rec['model'] == 'claude-opus-4.6'


# P2-5：dict 缺 id 时按 name / model 回退
@pytest.mark.parametrize('value,expected', [
    ({'name': 'from-name'}, 'from-name'),
    ({'model': 'from-model'}, 'from-model'),
    ({}, ''),
    (None, ''),
    ('', ''),
])
def test_p2_extract_model_name_fallbacks(value, expected):
    assert sm._extract_model_name(value) == expected


# P2-6：turn summary 的 model 字段行为不变（仍是 O1 的 model_label 逻辑）
def test_p2_turn_summary_model_unchanged(tmp_path, monkeypatch):
    sid = 'p2_turn'
    _patch_session(monkeypatch, tmp_path, sid)
    sm.save_turn_summaries(sid, [])
    pair = {'turn_index': 1, 'turn_id': 'turn-0001',
            'user': {'role': 'user', 'content': '陆小环点灯。'},
            'assistant': {'role': 'assistant', 'content': '灯火亮起。'}}
    monkeypatch.setattr('simple_memory.load_history_turn_pair', lambda s, t: pair)
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda r: {'model': {'id': 'turn-model-id', 'name': 'x'}, 'max_output_tokens': 4000})
    monkeypatch.setattr('simple_memory.call_model',
                        lambda c, s, u: ('{"summary": "点灯", "state": {}}', {}))
    rec = sm.generate_turn_summary(sid, 1)
    assert rec['model'] == 'turn-model-id'
