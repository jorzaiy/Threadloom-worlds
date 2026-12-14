#!/usr/bin/env python3
"""R1 验收：大/超级总结不再继承 summarizer 的 json_object 约束；逐轮小结仍为 json_object。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm


def _patch_session(monkeypatch, tmp_path, sid):
    monkeypatch.setattr('simple_memory.resolve_session_dir',
                        lambda s, create=False: tmp_path / s)


def _seed_turns(sid, n=10, text='第%d轮：陆小环在后院点灯。'):
    sm.save_turn_summaries(sid, [
        {'turn': t, 'turn_id': f'turn-{t:04d}', 'summary': text % t, 'status': 'ok',
         'reply_hash': f'h{t}', 'model': 'mock', 'state_after': {'time': '夜', 'location': '后院'}}
        for t in range(1, n + 1)
    ])


def _big_capturing(markdown='## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n## 设定\n无'):
    """返回 (call_model 替身, 捕获列表)。"""
    seen = []

    def _fake(cfg, sys_p, usr_p):
        seen.append(dict(cfg))
        return markdown, {'model': 'mock', 'input_tokens': 1, 'output_tokens': 2, 'finish_reason': 'stop'}

    return _fake, seen


def test_r1a_big_summary_has_no_response_format(tmp_path, monkeypatch):
    """R1-1：大总结请求里 response_format 为 None（等价于不发送）。"""
    _patch_session(monkeypatch, tmp_path, 'r1a_big')
    _seed_turns('r1a_big')
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
                                      'response_format': {'type': 'json_object'}, 'temperature': 0.3})
    fake, seen = _big_capturing()
    monkeypatch.setattr('simple_memory.call_model', fake)

    res = sm.generate_big_summary('r1a_big', 1, big_every=10)
    assert res['status'] == 'ok'
    assert len(seen) == 1, seen  # 无 ★ 重试
    assert seen[0].get('response_format') is None
    assert seen[0]['max_output_tokens'] == 8000
    assert seen[0]['stream'] is False


def test_r1a_super_summary_has_no_response_format(tmp_path, monkeypatch):
    """R1-2：超级总结请求里 response_format 为 None。"""
    _patch_session(monkeypatch, tmp_path, 'r1a_super')
    sm.save_big_summaries('r1a_super', [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': f'## 剧情\nB{i}\n\n## 人物档案\n★ 陆小环：主角。', 'edited': False, 'stale': False}
        for i in range(1, 6)
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
                                      'response_format': {'type': 'json_object'}, 'temperature': 0.3})
    fake, seen = _big_capturing()
    monkeypatch.setattr('simple_memory.call_model', fake)

    res = sm.generate_super_summary('r1a_super', 1, big_every=10, super_every=5)
    assert res['status'] == 'ok'
    assert len(seen) == 1, seen
    assert seen[0].get('response_format') is None


def test_r1a_star_retry_also_has_no_response_format(tmp_path, monkeypatch):
    """R1-3：★ 补回重试那次调用同样不带 response_format。"""
    _patch_session(monkeypatch, tmp_path, 'r1a_retry')
    _seed_turns('r1a_retry')
    sm.save_big_summaries('r1a_retry', [{
        'index': 0, 'turn_start': -9, 'turn_end': 0, 'status': 'ok',
        'content': '## 人物档案\n★ 陆小环：主角。\n\n## 剧情\n前情。',
        'edited': False, 'stale': False,
    }])
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
                                      'response_format': {'type': 'json_object'}, 'temperature': 0.3})
    seen = []

    def _fake(cfg, sys_p, usr_p):
        seen.append(dict(cfg))
        # 第一次故意漏掉 ★ 陆小环，触发重试
        if len(seen) == 1:
            return '## 剧情\n新。\n\n## 人物档案\n小二：跑堂。\n\n## 未解线索\n无\n\n## 设定\n无', {'model': 'mock'}
        return '## 剧情\n新。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n## 设定\n无', {'model': 'mock'}

    monkeypatch.setattr('simple_memory.call_model', _fake)
    res = sm.generate_big_summary('r1a_retry', 1, big_every=10)
    assert len(seen) == 2, '应发生一次 ★ 重试'
    for i, cfg in enumerate(seen):
        assert cfg.get('response_format') is None, f'第{i + 1}次调用仍带 response_format'
    assert res['status'] == 'ok'
    assert '★ 陆小环' in res['content']


def test_r1a_turn_summary_keeps_json_object(tmp_path, monkeypatch):
    """R1-4：逐轮小结请求仍为 {'type': 'json_object'}。"""
    _patch_session(monkeypatch, tmp_path, 'r1a_turn')
    monkeypatch.setattr('simple_memory.load_history_turn_pair', lambda sid, turn: {
        'user': {'content': '我点亮了灯'},
        'assistant': {'content': '陆小环点亮了灯。'},
    })
    monkeypatch.setattr('simple_memory.load_turn_summaries', lambda sid: [])
    monkeypatch.setattr('simple_memory.load_simple_state', lambda sid: {'time': '夜', 'location': '后院'})
    monkeypatch.setattr('simple_memory.load_big_summaries', lambda sid: [])
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
                                      'response_format': {'type': 'json_object'}, 'temperature': 0.3})
    seen = []

    def _fake(cfg, sys_p, usr_p):
        seen.append(dict(cfg))
        return json.dumps({'summary': '陆小环点亮了灯。', 'state': {'time': '夜', 'location': '后院'}}), {'model': 'mock'}

    monkeypatch.setattr('simple_memory.call_model', _fake)
    monkeypatch.setattr('simple_memory.upsert_turn_summary', lambda sid, rec: None)
    monkeypatch.setattr('simple_memory.ingest_turn_extraction', lambda *a, **k: {})
    monkeypatch.setattr('simple_memory._record_memory_extraction_trace', lambda *a, **k: None)
    res = sm.generate_turn_summary('r1a_turn', 1)
    assert res.get('summary') == '陆小环点亮了灯。'
    assert len(seen) == 1
    assert seen[0]['response_format'] == {'type': 'json_object'}


def test_r1a_model_client_omits_response_format_when_none(tmp_path, monkeypatch):
    """R1-5：model_client 在 response_format 为 None / 缺省时不向 payload 写该字段。"""
    import model_client as mc
    payloads = []

    def _fake_post(url, payload, headers, **kw):
        payloads.append(json.loads(json.dumps(payload)))
        return {'choices': [{'message': {'content': 'ok'}, 'finish_reason': 'stop'}],
                'usage': {'prompt_tokens': 1, 'completion_tokens': 1}}

    monkeypatch.setattr(mc, '_post_json', _fake_post)
    base = {'model': {'id': 'mock'}, 'temperature': 0.3, 'max_output_tokens': 100, 'stream': False,
            'provider': {'baseUrl': 'https://example.test/v1', 'apiKey': 'k',
                         'api': 'openai-completions'}}

    mc.call_model({**base, 'response_format': None}, 's', 'u')
    mc.call_model(dict(base), 's', 'u')
    mc.call_model({**base, 'response_format': {'type': 'json_object'}}, 's', 'u')

    assert 'response_format' not in payloads[0]
    assert 'response_format' not in payloads[1]
    assert payloads[2]['response_format'] == {'type': 'json_object'}
