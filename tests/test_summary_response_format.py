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


# ---------------------------------------------------------------------------
# R1-b：大/超级总结 HTTP 失败时记录状态码与 body 前 500 字（只加日志）
# ---------------------------------------------------------------------------
from urllib.error import HTTPError  # noqa: E402


def _http_error(status=400, body=b'{"error": {"message": "response_format unsupported"}}'):
    import io
    return HTTPError('https://example.test/v1/chat/completions', status, 'Bad Request', {}, io.BytesIO(body))


def test_r1b_big_summary_logs_status_and_body(tmp_path, monkeypatch, caplog):
    """R1-6：大总结 400 → 日志含状态码与 body 前 500 字，异常仍照原样抛出。"""
    _patch_session(monkeypatch, tmp_path, 'r1b_big')
    _seed_turns('r1b_big')
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
                                      'response_format': {'type': 'json_object'}, 'temperature': 0.3})
    body = b'{"type":"invalid_request_error","message":"' + b'x' * 800 + b'"}'

    def _fake(cfg, sys_p, usr_p):
        raise _http_error(400, body)

    monkeypatch.setattr('simple_memory.call_model', _fake)
    with caplog.at_level('WARNING', logger='simple_memory'):
        try:
            sm.generate_big_summary('r1b_big', 1, big_every=10)
            raised = None
        except HTTPError as err:
            raised = err
    assert raised is not None and raised.code == 400
    joined = '\n'.join(r.getMessage() for r in caplog.records)
    assert 'http_status=400' in joined
    assert 'Big summary B1 call failed' in joined
    expected_body = body.decode('utf-8')[:500]
    assert expected_body in joined
    assert body.decode('utf-8')[:501] not in joined  # 确实截断到 500 字


def test_r1b_super_summary_logs_status_and_body(tmp_path, monkeypatch, caplog):
    """R1-7：超级总结 500 → 日志含状态码与 body。"""
    _patch_session(monkeypatch, tmp_path, 'r1b_super')
    sm.save_big_summaries('r1b_super', [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': f'## 剧情\nB{i}', 'edited': False, 'stale': False} for i in range(1, 6)
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
                                      'response_format': {'type': 'json_object'}, 'temperature': 0.3})
    monkeypatch.setattr('simple_memory.call_model',
                        lambda c, s, u: (_ for _ in ()).throw(_http_error(500, b'upstream exploded')))
    with caplog.at_level('WARNING', logger='simple_memory'):
        try:
            sm.generate_super_summary('r1b_super', 1, big_every=10, super_every=5)
            raised = None
        except HTTPError as err:
            raised = err
    assert raised is not None and raised.code == 500
    joined = '\n'.join(r.getMessage() for r in caplog.records)
    assert 'http_status=500' in joined
    assert 'Super summary S1 call failed' in joined
    assert 'upstream exploded' in joined


def test_r1b_unreadable_body_does_not_raise(tmp_path, monkeypatch, caplog):
    """R1-8：body 不可读（read 抛异常）→ 只记 <body unreadable>，不得因此再抛。"""
    _patch_session(monkeypatch, tmp_path, 'r1b_bad')
    _seed_turns('r1b_bad')
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
                                      'response_format': {'type': 'json_object'}, 'temperature': 0.3})

    class _BadBody:
        def read(self, *a, **k):
            raise OSError('stream already closed')

        def close(self):
            return None

    err = HTTPError('https://example.test/v1/chat/completions', 502, 'Bad Gateway', {}, _BadBody())
    monkeypatch.setattr('simple_memory.call_model', lambda c, s, u: (_ for _ in ()).throw(err))
    with caplog.at_level('WARNING', logger='simple_memory'):
        try:
            sm.generate_big_summary('r1b_bad', 1, big_every=10)
            raised = None
        except HTTPError as caught:
            raised = caught
    assert raised is err  # 抛的是原来的 HTTPError，不是 body 读取异常
    joined = '\n'.join(r.getMessage() for r in caplog.records)
    assert 'http_status=502' in joined
    assert '<body unreadable>' in joined


def test_r1b_failure_behavior_unchanged(tmp_path, monkeypatch):
    """R1-9：失败行为与改前一致 —— 大总结主调用失败照原样抛出，★ 重试失败被吞掉并补回 ★。"""
    _patch_session(monkeypatch, tmp_path, 'r1b_beh')
    _seed_turns('r1b_beh')
    sm.save_big_summaries('r1b_beh', [{
        'index': 0, 'turn_start': -9, 'turn_end': 0, 'status': 'ok',
        'content': '## 人物档案\n★ 陆小环：主角。\n\n## 剧情\n前情。', 'edited': False, 'stale': False,
    }])
    monkeypatch.setattr('simple_memory.resolve_provider_model',
                        lambda role: {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
                                      'response_format': {'type': 'json_object'}, 'temperature': 0.3})
    calls = {'n': 0}

    def _fake(cfg, sys_p, usr_p):
        calls['n'] += 1
        if calls['n'] == 1:
            return '## 剧情\n新。\n\n## 人物档案\n小二：跑堂。\n\n## 未解线索\n无\n\n## 设定\n无', {'model': 'mock'}
        raise _http_error(400, b'retry failed')

    monkeypatch.setattr('simple_memory.call_model', _fake)
    res = sm.generate_big_summary('r1b_beh', 1, big_every=10)
    assert calls['n'] == 2
    # 重试失败被吞，仍走 verify_and_restore_stars 补回 ★
    assert res['status'] == 'ok'
    assert '★ 陆小环' in res['content']
    assert '陆小环' in res['restored_stars']
