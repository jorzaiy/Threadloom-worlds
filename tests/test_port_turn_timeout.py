#!/usr/bin/env python3
"""P-6（port from prod 537c8f7，改用具名常量）：逐轮小结读超时下限 120 秒。"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm
import model_client

SID = 'p6_timeout'


def _patch(monkeypatch, tmp_path, *, role_timeout=None, env_value=None, model_name='m'):
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda sid, create=False: tmp_path / sid)
    pair = {'turn_index': 1, 'turn_id': 'turn-0001',
            'user': {'role': 'user', 'content': '推门'},
            'assistant': {'role': 'assistant', 'content': '灯亮。'}}
    monkeypatch.setattr('simple_memory.load_history_turn_pair', lambda s, t: pair)
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)
    cfg = {'model': model_name, 'max_output_tokens': 4000}
    if role_timeout is not None:
        cfg['timeout_seconds'] = role_timeout
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: dict(cfg))
    if env_value is None:
        monkeypatch.delenv('THREADLOOM_MODEL_TIMEOUT', raising=False)
    else:
        monkeypatch.setenv('THREADLOOM_MODEL_TIMEOUT', env_value)
    seen = {}

    def _fake(c, s, u):
        seen['timeout_seconds'] = c.get('timeout_seconds')
        return json.dumps({'summary': 'ok', 'state': {}}, ensure_ascii=False), {}

    monkeypatch.setattr('simple_memory.call_model', _fake)
    sm.save_turn_summaries(SID, [])
    sm.generate_turn_summary(SID, 1)
    return seen


def test_p6_constant_value():
    assert sm.TURN_SUMMARY_MIN_TIMEOUT_SECONDS == 120


def test_p6_default_env_raised_to_120(tmp_path, monkeypatch):
    """默认 45 秒 -> 120 秒。"""
    seen = _patch(monkeypatch, tmp_path)
    assert seen['timeout_seconds'] == 120


def test_p6_env_above_120_kept(tmp_path, monkeypatch):
    seen = _patch(monkeypatch, tmp_path, env_value='300')
    assert seen['timeout_seconds'] == 300


def test_p6_env_below_120_raised(tmp_path, monkeypatch):
    seen = _patch(monkeypatch, tmp_path, env_value='10')
    assert seen['timeout_seconds'] == 120


def test_p6_role_timeout_above_120_kept(tmp_path, monkeypatch):
    seen = _patch(monkeypatch, tmp_path, role_timeout=240)
    assert seen['timeout_seconds'] == 240


def test_p6_role_timeout_below_120_raised(tmp_path, monkeypatch):
    seen = _patch(monkeypatch, tmp_path, role_timeout=30)
    assert seen['timeout_seconds'] == 120


def test_p6_exactly_120_stays(tmp_path, monkeypatch):
    seen = _patch(monkeypatch, tmp_path, role_timeout=120)
    assert seen['timeout_seconds'] == 120


def test_p6_does_not_touch_env(tmp_path, monkeypatch):
    """不使用 prod 的 os.environ 改写，环境变量跑前跑后一致。"""
    _patch(monkeypatch, tmp_path, env_value='55')
    import os
    assert os.environ.get('THREADLOOM_MODEL_TIMEOUT') == '55'


def test_p6_big_super_keep_180(tmp_path, monkeypatch):
    """大/超级总结仍是 180 秒下限，未被 120 影响。"""
    assert sm.BIG_SUPER_SUMMARY_MIN_TIMEOUT_SECONDS == 180

    sid = 'p6_bs'
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda s, create=False: tmp_path / s)
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda r: {'model': 'm', 'max_output_tokens': 4000})
    monkeypatch.delenv('THREADLOOM_MODEL_TIMEOUT', raising=False)
    sm.save_turn_summaries(sid, [
        {'turn': t, 'turn_id': f'turn-{t:04d}', 'summary': f'第{t}轮。', 'status': 'ok',
         'reply_hash': f'h{t}', 'model': 'm', 'state_after': {}}
        for t in range(1, 11)
    ])
    five = ('## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n'
            '## 设定\n无\n\n## 秘密与知情\n无')
    seen = []
    monkeypatch.setattr('simple_memory.call_model',
                        lambda c, s, u: (seen.append(c.get('timeout_seconds')), (five, {}))[1])
    sm.save_big_summaries(sid, [])
    sm.generate_big_summary(sid, 1, big_every=10)
    assert seen == [180]
