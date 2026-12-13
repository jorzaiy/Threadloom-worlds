#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

import model_client


def _base_config(**overrides):
    config = {
        'provider': {'baseUrl': 'https://example.test/v1', 'apiKey': ''},
        'model': {'id': 'test-model'},
        'temperature': 0.1,
        'max_output_tokens': 20,
        'stream': False,
    }
    config.update(overrides)
    return config


def test_call_model_passes_response_format(monkeypatch):
    captured = {}

    def fake_post_json(url, payload, headers):
        captured['payload'] = payload
        return {
            'choices': [{'message': {'content': '{"ok": true}'}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 1, 'completion_tokens': 2},
        }

    monkeypatch.setattr(model_client, '_post_json', fake_post_json)

    reply, usage = model_client.call_model(
        _base_config(response_format={'type': 'json_object'}),
        'system',
        'user',
    )

    assert reply == '{"ok": true}'
    assert usage['finish_reason'] == 'stop'
    assert captured['payload']['response_format'] == {'type': 'json_object'}


def test_extract_chat_content_uses_reasoning_content_when_content_empty():
    data = {
        'choices': [
            {
                'message': {
                    'content': '',
                    'reasoning_content': '{"carryover_signals": []}',
                }
            }
        ]
    }

    assert model_client._extract_chat_content(data) == '{"carryover_signals": []}'


def _fake_response(monkeypatch, message, usage=None):
    def fake_post_json(url, payload, headers):
        return {
            'choices': [{'message': message, 'finish_reason': 'stop'}],
            'usage': usage or {'prompt_tokens': 10, 'completion_tokens': 20},
        }

    monkeypatch.setattr(model_client, '_post_json', fake_post_json)


def test_o1_reasoning_chars_recorded(monkeypatch):
    """O1-a：message.reasoning_content 非空 → usage.reasoning_chars 为其长度。"""
    reasoning = '想' * 120
    _fake_response(monkeypatch, {'content': '{"ok": true}', 'reasoning_content': reasoning})
    reply, usage = model_client.call_model(_base_config(), 'system', 'user')
    assert reply == '{"ok": true}'
    assert usage['reasoning_chars'] == 120


def test_o1_reasoning_chars_absent_without_reasoning(monkeypatch):
    """O1-b：无 reasoning_content → 不写该字段。"""
    _fake_response(monkeypatch, {'content': '{"ok": true}'})
    _reply, usage = model_client.call_model(_base_config(), 'system', 'user')
    assert 'reasoning_chars' not in usage


def test_o1_reasoning_chars_absent_when_empty_string(monkeypatch):
    """O1-b'：reasoning_content 为空字符串 → 同样不写。"""
    _fake_response(monkeypatch, {'content': '{"ok": true}', 'reasoning_content': ''})
    _reply, usage = model_client.call_model(_base_config(), 'system', 'user')
    assert 'reasoning_chars' not in usage


def test_o1_empty_content_reasoning_fallback_unchanged(monkeypatch):
    """O1-d：content 为空、只有 reasoning_content → 回退行为不变，且记录字符数。"""
    _fake_response(monkeypatch, {'content': '', 'reasoning_content': '{"carryover_signals": []}'})
    reply, usage = model_client.call_model(_base_config(), 'system', 'user')
    assert reply == '{"carryover_signals": []}'
    assert usage['reasoning_chars'] == len('{"carryover_signals": []}')


def test_o1fix_stream_success_does_not_raise(monkeypatch):
    """O1-fix-a：流式成功路径（不回退）不抛 UnboundLocalError，且不写 reasoning_chars。"""
    def fake_stream(url, payload, headers):
        return 'hello world reply', {'prompt_tokens': 5, 'completion_tokens': 3}, 'stop'

    monkeypatch.setattr(model_client, '_post_stream_chat', fake_stream)
    reply, usage = model_client.call_model(_base_config(stream=True), 'system', 'user')
    assert reply == 'hello world reply'
    assert usage['input_tokens'] == 5
    assert usage['output_tokens'] == 3
    assert usage['finish_reason'] == 'stop'
    assert 'reasoning_chars' not in usage


def test_o1fix_stream_fallback_records_reasoning_chars(monkeypatch):
    """O1-fix-b：流式回退到非流式时不抛错。

    实际行为：回退分支会覆盖 message/choice，因此非流式响应里的
    message.reasoning_content 会被记录成 reasoning_chars。
    """
    def fake_stream(url, payload, headers):
        return '短', None, None

    monkeypatch.setattr(model_client, '_post_stream_chat', fake_stream)
    _fake_response(monkeypatch, {'content': '{"ok": true}', 'reasoning_content': '想' * 42})
    reply, usage = model_client.call_model(_base_config(stream=True), 'system', 'user')
    assert reply == '{"ok": true}'
    assert usage['finish_reason'] == 'stop'
    assert usage['reasoning_chars'] == 42
