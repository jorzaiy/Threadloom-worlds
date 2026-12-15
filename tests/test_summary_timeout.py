#!/usr/bin/env python3
"""R2 验收：大/超级总结读超时只抬不降（下限 180 秒），逐轮小结不受影响。

全部 mock call_model / _post_json，不发真实请求。
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

MIN = 180
MARKDOWN = '## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n## 设定\n无'


def _patch_session(monkeypatch, tmp_path, sid):
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda s, create=False: tmp_path / s)


def _seed_turns(sid, n=10):
    sm.save_turn_summaries(sid, [
        {'turn': t, 'turn_id': f'turn-{t:04d}', 'summary': f'第{t}轮：陆小环在后院点灯。', 'status': 'ok',
         'reply_hash': f'h{t}', 'model': 'mock', 'state_after': {'time': '夜', 'location': '后院'}}
        for t in range(1, n + 1)
    ])


def _seed_bigs(sid, n=5):
    sm.save_big_summaries(sid, [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': f'## 剧情\nB{i}\n\n## 人物档案\n★ 陆小环：主角。', 'edited': False, 'stale': False}
        for i in range(1, n + 1)
    ])


def _role_cfg(**over):
    cfg = {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
           'response_format': {'type': 'json_object'}, 'temperature': 0.3}
    cfg.update(over)
    return cfg


class _Captured(list):
    def last(self):
        return self[-1]


def _fake_call_model(sink, reply=MARKDOWN):
    def _fake(cfg, sys_p, usr_p):
        sink.append(dict(cfg))
        return reply, {'model': 'mock', 'input_tokens': 1, 'output_tokens': 2, 'finish_reason': 'stop'}
    return _fake


# ---------------------------------------------------------------------------
# R2-1 ~ R2-3：big summary 的超时取值
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('role_timeout,expected', [
    (None, MIN),      # 角色未配 + env 未设 -> 180
    (30, MIN),        # 角色配 30 -> 抬到 180
    (300, 300),       # 角色配 300 -> 保持 300（只抬不降）
])
def test_r2_big_summary_timeout(tmp_path, monkeypatch, role_timeout, expected):
    _patch_session(monkeypatch, tmp_path, 'r2_big')
    _seed_turns('r2_big')
    monkeypatch.delenv('THREADLOOM_MODEL_TIMEOUT', raising=False)
    role = _role_cfg()
    if role_timeout is not None:
        role['timeout_seconds'] = role_timeout
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: dict(role))
    sink = _Captured()
    monkeypatch.setattr('simple_memory.call_model', _fake_call_model(sink))

    res = sm.generate_big_summary('r2_big', 1, big_every=10)
    assert res['status'] == 'ok'
    assert len(sink) == 1
    assert sink.last()['timeout_seconds'] == expected
    assert sink.last()['response_format'] is None  # R1 不回退


# ---------------------------------------------------------------------------
# R2-4 ~ R2-5：super summary 的超时取值
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('role_timeout,expected', [
    (None, MIN),
    (30, MIN),
    (300, 300),
])
def test_r2_super_summary_timeout(tmp_path, monkeypatch, role_timeout, expected):
    _patch_session(monkeypatch, tmp_path, 'r2_super')
    _seed_bigs('r2_super')
    monkeypatch.delenv('THREADLOOM_MODEL_TIMEOUT', raising=False)
    role = _role_cfg()
    if role_timeout is not None:
        role['timeout_seconds'] = role_timeout
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: dict(role))
    sink = _Captured()
    monkeypatch.setattr('simple_memory.call_model', _fake_call_model(sink))

    res = sm.generate_super_summary('r2_super', 1, big_every=10, super_every=5)
    assert res['status'] == 'ok'
    assert len(sink) == 1
    assert sink.last()['timeout_seconds'] == expected
    assert sink.last()['response_format'] is None


# ---------------------------------------------------------------------------
# R2-6：角色未配 + THREADLOOM_MODEL_TIMEOUT=400 -> 400
# ---------------------------------------------------------------------------
def test_r2_env_timeout_is_respected(tmp_path, monkeypatch):
    _patch_session(monkeypatch, tmp_path, 'r2_env')
    _seed_turns('r2_env')
    monkeypatch.setenv('THREADLOOM_MODEL_TIMEOUT', '400')
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    sink = _Captured()
    monkeypatch.setattr('simple_memory.call_model', _fake_call_model(sink))

    sm.generate_big_summary('r2_env', 1, big_every=10)
    assert sink.last()['timeout_seconds'] == 400

    sink.clear()
    _seed_bigs('r2_env')
    sm.generate_super_summary('r2_env', 1, big_every=10, super_every=5)
    assert sink.last()['timeout_seconds'] == 400


# ---------------------------------------------------------------------------
# R2-7：★ 重试那次调用同样带同一超时
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
def test_r2_star_retry_shares_timeout(tmp_path, monkeypatch, target):
    sid = f'r2_retry_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid)
    # 大总结的 ★ 参照取 index-1，故补一条 index 0 让首次回复能触发重试
    sm.save_big_summaries(sid, [{
        'index': 0, 'turn_start': -9, 'turn_end': 0, 'status': 'ok',
        'content': '## 人物档案\n★ 陆小环：主角。\n\n## 剧情\n前情。', 'edited': False, 'stale': False,
    }] + [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': f'## 剧情\nB{i}\n\n## 人物档案\n★ 陆小环：主角。', 'edited': False, 'stale': False}
        for i in range(1, 6)
    ])
    monkeypatch.delenv('THREADLOOM_MODEL_TIMEOUT', raising=False)
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    sink = []

    def _fake(cfg, sys_p, usr_p):
        sink.append(dict(cfg))
        if len(sink) == 1:  # 首次故意漏 ★，触发重试
            return '## 剧情\n新。\n\n## 人物档案\n小二：跑堂。\n\n## 未解线索\n无\n\n## 设定\n无', {'model': 'mock'}
        return MARKDOWN, {'model': 'mock'}

    monkeypatch.setattr('simple_memory.call_model', _fake)
    if target == 'big':
        res = sm.generate_big_summary(sid, 1, big_every=10)
    else:
        res = sm.generate_super_summary(sid, 1, big_every=10, super_every=5)

    assert len(sink) == 2, '应发生一次 ★ 重试'
    for i, cfg in enumerate(sink):
        assert cfg['timeout_seconds'] == MIN, f'第{i + 1}次调用 timeout_seconds 不等于 {MIN}'
        assert cfg['response_format'] is None
    assert res['status'] == 'ok'
    assert '★ 陆小环' in res['content']


# ---------------------------------------------------------------------------
# R2-8：R2 不改逐轮小结的超时语义（P-6 移植后逐轮小结写的是 120 秒下限）
# ---------------------------------------------------------------------------
def test_r2_turn_summary_cfg_untouched(tmp_path, monkeypatch):
    _patch_session(monkeypatch, tmp_path, 'r2_turn')
    monkeypatch.setattr('simple_memory.load_history_turn_pair', lambda sid, turn: {
        'user': {'content': '我点亮了灯'}, 'assistant': {'content': '陆小环点亮了灯。'},
    })
    monkeypatch.setattr('simple_memory.load_turn_summaries', lambda sid: [])
    monkeypatch.setattr('simple_memory.load_simple_state', lambda sid: {'time': '夜', 'location': '后院'})
    monkeypatch.setattr('simple_memory.load_big_summaries', lambda sid: [])
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)
    monkeypatch.setattr('simple_memory.upsert_turn_summary', lambda sid, rec: None)
    monkeypatch.setattr('simple_memory.ingest_turn_extraction', lambda *a, **k: {})
    monkeypatch.setattr('simple_memory._record_memory_extraction_trace', lambda *a, **k: None)
    # 角色配置里没有 timeout_seconds
    role = _role_cfg()
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: dict(role))
    sink = []

    def _fake(cfg, sys_p, usr_p):
        sink.append(dict(cfg))
        return json.dumps({'summary': '陆小环点亮了灯。', 'state': {'time': '夜', 'location': '后院'}}), {'model': 'mock'}

    monkeypatch.setattr('simple_memory.call_model', _fake)
    sm.generate_turn_summary('r2_turn', 1)

    assert len(sink) == 1
    # P-6 起逐轮小结写入 120 秒下限（与 R2 的 180 秒大/超级总结下限无关）
    assert sink[0]['timeout_seconds'] == sm.TURN_SUMMARY_MIN_TIMEOUT_SECONDS == 120
    assert sink[0]['response_format'] == {'type': 'json_object'}
    # 与 resolve_provider_model 原样一致
    assert sink[0]['max_output_tokens'] == role['max_output_tokens']


# ---------------------------------------------------------------------------
# R2-9：model_client 把 timeout_seconds 透传给非流式 _post_json(timeout=...)
# ---------------------------------------------------------------------------
def test_r2_model_client_passes_timeout_to_post_json(monkeypatch):
    import model_client as mc
    seen = []

    def _fake_post(url, payload, headers, **kw):
        seen.append(kw.get('timeout'))
        return {'choices': [{'message': {'content': 'ok'}, 'finish_reason': 'stop'}],
                'usage': {'prompt_tokens': 1, 'completion_tokens': 1}}

    monkeypatch.setattr(mc, '_post_json', _fake_post)
    base = {'model': {'id': 'mock'}, 'temperature': 0.3, 'max_output_tokens': 100, 'stream': False,
            'response_format': None,
            'provider': {'baseUrl': 'https://example.test/v1', 'apiKey': 'k', 'api': 'openai-completions'}}

    mc.call_model({**base, 'timeout_seconds': 180}, 's', 'u')
    mc.call_model(dict(base), 's', 'u')

    assert seen[0] == 180
    assert seen[1] is None  # 未配时不传 timeout
