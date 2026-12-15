#!/usr/bin/env python3
"""R3-a 验收：大/超级总结调用后补记 finish_reason 与 token 用量（纯诊断）。

全部 mock call_model，不发真实请求。
"""
import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

MARKDOWN = '## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n## 设定\n无\n\n## 秘密与知情\n无'
RETRY_MARKDOWN = '## 剧情\n新。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n## 设定\n无\n\n## 秘密与知情\n无'
FULL_USAGE = {'finish_reason': 'length', 'input_tokens': 100, 'output_tokens': 8000,
              'reasoning_tokens': 6500, 'reasoning_chars': 12000}

LINE_RE = (r'^(Big summary B\d+|Super summary S\d+)( ★ retry)? call: '
           r'finish_reason=(\S+) max_output_tokens=(\d+) input_tokens=(\d+) '
           r'output_tokens=(\d+) reasoning_tokens=(\S+) output_chars=(\d+) reasoning_chars=(\S+)$')


def _patch_session(monkeypatch, tmp_path, sid):
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda s, create=False: tmp_path / s)


def _seed_turns(sid, n=10):
    sm.save_turn_summaries(sid, [
        {'turn': t, 'turn_id': f'turn-{t:04d}', 'summary': f'第{t}轮：陆小环在后院点灯。', 'status': 'ok',
         'reply_hash': f'h{t}', 'model': 'mock', 'state_after': {'time': '夜', 'location': '后院'}}
        for t in range(1, n + 1)
    ])


def _seed_bigs(sid, n=5):
    """含 index 0 的前序大总结（★ 参照），index 1..n 供超级总结合并。"""
    sm.save_big_summaries(sid, [{
        'index': 0, 'turn_start': -9, 'turn_end': 0, 'status': 'ok',
        'content': '## 人物档案\n★ 陆小环：主角。\n\n## 剧情\n前情。', 'edited': False, 'stale': False,
    }] + [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': f'## 剧情\nB{i}\n\n## 人物档案\n★ 陆小环：主角。', 'edited': False, 'stale': False}
        for i in range(1, n + 1)
    ])


def _role_cfg():
    return {'model': 'mock', 'max_output_tokens': 4000, 'stream': False, 'temperature': 0.3}


def _patch_model(monkeypatch, replies):
    """replies: [(text, usage)] 依次返回；用完后重复最后一个。"""
    seq = list(replies)
    calls = []

    def _fake(cfg, sys_p, usr_p):
        calls.append({'cfg': dict(cfg), 'system': sys_p, 'user': usr_p})
        return seq.pop(0) if len(seq) > 1 else seq[0]

    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    monkeypatch.setattr('simple_memory.call_model', _fake)
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: True)
    return calls


def _usage_lines(caplog):
    import re
    out = []
    for rec in caplog.records:
        m = re.match(LINE_RE, rec.getMessage())
        if m:
            out.append(m)
    return out


def _gen(target, sid):
    if target == 'big':
        return sm.generate_big_summary(sid, 1, big_every=10)
    return sm.generate_super_summary(sid, 1, big_every=10, super_every=5)


# ---------------------------------------------------------------------------
# U1 / U2：恰好一行，字段值正确，output_chars = 原始回复长度
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target,label', [('big', 'Big summary B1'), ('super', 'Super summary S1')])
def test_u1_u2_single_call_logged(tmp_path, monkeypatch, caplog, target, label):
    sid = f'u_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid)
    _patch_model(monkeypatch, [(MARKDOWN, dict(FULL_USAGE))])

    caplog.set_level(logging.INFO, logger='simple_memory')
    res = _gen(target, sid)

    rows = _usage_lines(caplog)
    assert len(rows) == 1, [r.getMessage() for r in caplog.records]
    m = rows[0]
    assert m.group(1) == label
    assert m.group(2) is None
    assert m.group(3) == 'length'
    assert int(m.group(4)) == 8000          # max_output_tokens（本项不取值逻辑，仅记录）
    assert int(m.group(5)) == 100
    assert int(m.group(6)) == 8000
    assert m.group(7) == '6500'
    assert int(m.group(8)) == len(MARKDOWN)  # 原始回复长度（strip 之前）
    assert m.group(9) == '12000'
    assert res['status'] == 'ok'


# ---------------------------------------------------------------------------
# U3：★ 重试时两行，各自带各自 usage
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target,label', [('big', 'Big summary B1'), ('super', 'Super summary S1')])
def test_u3_star_retry_logs_both_calls(tmp_path, monkeypatch, caplog, target, label):
    sid = f'u3_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid)
    # 首次故意漏 ★ 触发重试
    first = ('## 剧情\n新。\n\n## 人物档案\n小二：跑堂。\n\n## 未解线索\n无\n\n## 设定\n无',
             {'finish_reason': 'stop', 'input_tokens': 11, 'output_tokens': 22,
              'reasoning_tokens': None, 'reasoning_chars': None})
    _patch_model(monkeypatch, [first, (RETRY_MARKDOWN, dict(FULL_USAGE))])

    caplog.set_level(logging.INFO, logger='simple_memory')
    res = _gen(target, sid)

    rows = _usage_lines(caplog)
    assert len(rows) == 2, [r.getMessage() for r in caplog.records]
    assert rows[0].group(1) == label and rows[0].group(2) is None
    assert rows[0].group(3) == 'stop'
    assert int(rows[0].group(5)) == 11 and int(rows[0].group(6)) == 22
    assert rows[0].group(7) == 'None' and rows[0].group(9) == 'None'
    assert int(rows[0].group(8)) == len(first[0])
    assert rows[1].group(1) == label and rows[1].group(2) == ' ★ retry'
    assert rows[1].group(3) == 'length'
    assert int(rows[1].group(5)) == 100 and int(rows[1].group(6)) == 8000
    assert rows[1].group(7) == '6500' and int(rows[1].group(9)) == 12000
    assert int(rows[1].group(8)) == len(RETRY_MARKDOWN)
    assert res['status'] == 'ok' and '★ 陆小环' in res['content']


# ---------------------------------------------------------------------------
# U4：usage 缺失/畸形不抛错，数值 0、其余 None
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
@pytest.mark.parametrize('usage', [{}, None, {'input_tokens': 5}])
def test_u4_malformed_usage_is_safe(tmp_path, monkeypatch, caplog, target, usage):
    sid = f'u4_{target}_{type(usage).__name__}_{len(usage) if isinstance(usage, dict) else 0}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid)
    _patch_model(monkeypatch, [(MARKDOWN, usage)])

    caplog.set_level(logging.INFO, logger='simple_memory')
    res = _gen(target, sid)  # 不抛错

    rows = _usage_lines(caplog)
    assert len(rows) == 1
    m = rows[0]
    assert m.group(3) == 'None'       # finish_reason
    assert int(m.group(5)) == (5 if isinstance(usage, dict) and usage else 0)  # input_tokens
    assert int(m.group(6)) == 0       # output_tokens
    assert m.group(7) == 'None'       # reasoning_tokens
    assert int(m.group(8)) == len(MARKDOWN)
    assert m.group(9) == 'None'       # reasoning_chars
    assert res['status'] == 'ok'


# ---------------------------------------------------------------------------
# U5：返回值除 updated_at 外与"无本项改动"一致（行为不变）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
def test_u5_return_value_unchanged(tmp_path, monkeypatch, caplog, target):
    sid = f'u5_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid)
    _patch_model(monkeypatch, [(MARKDOWN, dict(FULL_USAGE))])

    caplog.set_level(logging.INFO, logger='simple_memory')
    res = _gen(target, sid)
    res.pop('updated_at')

    common = {'status': 'ok', 'content': MARKDOWN, 'edited': False, 'stale': False,
              'restored_stars': [], 'error': '', 'model': 'mock'}
    if target == 'big':
        expect = {'index': 1, 'turn_start': 1, 'turn_end': 10, **common}
    else:
        expect = {'index': 1, 'turn_start': 1, 'turn_end': 50, 'big_range': [1, 5], **common}
    assert res == expect, res


# ---------------------------------------------------------------------------
# U6：records_enabled 关时不写这两类日志，返回值不变
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
def test_u6_no_log_when_records_disabled(tmp_path, monkeypatch, caplog, target):
    sid = f'u6_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid)
    _patch_model(monkeypatch, [(MARKDOWN, dict(FULL_USAGE))])
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)

    caplog.set_level(logging.INFO, logger='simple_memory')
    res = _gen(target, sid)

    assert _usage_lines(caplog) == [], [r.getMessage() for r in caplog.records]
    assert not [r for r in caplog.records if 'summary' in r.getMessage().lower()
                and 'call:' in r.getMessage()]
    assert res['status'] == 'ok' and res['content'] == MARKDOWN
    assert res['restored_stars'] == [] and res['error'] == ''


# ---------------------------------------------------------------------------
# U7：逐轮小结日志行格式与内容不变
# ---------------------------------------------------------------------------
def test_u7_turn_summary_log_unchanged(tmp_path, monkeypatch, caplog):
    import json
    sid = 'u7_turn'
    _patch_session(monkeypatch, tmp_path, sid)
    monkeypatch.setattr('simple_memory.load_history_turn_pair', lambda s, t: {
        'user': {'content': '我点亮了灯'}, 'assistant': {'content': '陆小环点亮了灯。'},
    })
    monkeypatch.setattr('simple_memory.load_turn_summaries', lambda s: [])
    monkeypatch.setattr('simple_memory.load_simple_state', lambda s: {'time': '夜', 'location': '后院'})
    monkeypatch.setattr('simple_memory.load_big_summaries', lambda s: [])
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: True)
    monkeypatch.setattr('simple_memory.upsert_turn_summary', lambda s, r: None)
    monkeypatch.setattr('simple_memory.ingest_turn_extraction', lambda *a, **k: {})
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    usage = {'finish_reason': 'stop', 'input_tokens': 300, 'output_tokens': 400,
             'reasoning_tokens': 500, 'reasoning_chars': 900}
    reply = json.dumps({'summary': '陆小环点亮了灯。', 'state': {'time': '夜', 'location': '后院'}})
    monkeypatch.setattr('simple_memory.call_model', lambda c, s, u: (reply, dict(usage)))

    caplog.set_level(logging.INFO, logger='simple_memory')
    sm.generate_turn_summary(sid, 1)
    # 逐轮小结不产生本项新增的 Big/Super 行
    assert _usage_lines(caplog) == [], [r.getMessage() for r in caplog.records]

    # 逐轮小结自身的诊断行格式未变（入口 _record_memory_extraction_trace）
    caplog.clear()
    sm._record_memory_extraction_trace(sid, 7, {
        'max_output_tokens': 8000, 'finish_reason': 'stop', 'output_chars': 12,
        'input_tokens': 300, 'output_tokens': 400,
        'reasoning_tokens': 500, 'reasoning_chars': 900,
    }, None)
    msgs = [r.getMessage() for r in caplog.records if 'summary call:' in r.getMessage()]
    assert len(msgs) == 1, [r.getMessage() for r in caplog.records]
    assert msgs[0] == ('Turn 7 summary call: finish_reason=stop max_output_tokens=8000 '
                       'input_tokens=300 output_tokens=400 reasoning_tokens=500 '
                       'output_chars=12 reasoning_chars=900')
