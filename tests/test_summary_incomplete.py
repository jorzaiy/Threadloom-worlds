#!/usr/bin/env python3
"""R4-b 验收：大/超级总结缺段判失败 + 每份最多 3 次尝试。

全部 mock call_model / is_records_enabled，不联网。
"""
import hashlib
import logging
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

FIVE = ('## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n'
        '## 设定\n无\n\n## 秘密与知情\n无')
FIVE_RETRY = ('## 剧情\n乙。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n'
              '## 设定\n无\n\n## 秘密与知情\n无')
TWO = '## 剧情\n补叙。\n\n## 人物档案\n★ 陆小环：主角。'
USAGE = {'finish_reason': 'stop', 'input_tokens': 10, 'output_tokens': 20,
         'reasoning_tokens': 0, 'reasoning_chars': None}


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
    seq = list(replies)
    calls = []

    def _fake(cfg, sys_p, usr_p):
        calls.append({'user': usr_p})
        return seq.pop(0) if len(seq) > 1 else seq[0]

    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    monkeypatch.setattr('simple_memory.call_model', _fake)
    return calls


def _gen(target, sid):
    if target == 'big':
        return sm.generate_big_summary(sid, 1, big_every=10)
    return sm.generate_super_summary(sid, 1, big_every=10, super_every=5)


def _setup(target, tmp_path, monkeypatch, replies, records=True):
    sid = f'r4b_{target}_{records}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid)
    calls = _patch_model(monkeypatch, replies)
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: records)
    return sid, calls


# ---------------------------------------------------------------------------
# B1/B5：五段齐全 -> ok，不抛，一次调用
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
def test_b1_b5_five_sections_ok(target, tmp_path, monkeypatch, caplog):
    sid, calls = _setup(target, tmp_path, monkeypatch, [(FIVE, dict(USAGE))])
    caplog.set_level(logging.INFO, logger='simple_memory')
    rec = _gen(target, sid)
    assert rec['status'] == 'ok'
    assert 'missing_sections' not in rec
    assert len(calls) == 1
    assert not [r for r in caplog.records if 'incomplete' in r.getMessage()]


# ---------------------------------------------------------------------------
# B2：缺段 + records 开 -> 抛 SummaryIncompleteError，record.status='incomplete'
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target,label', [('big', 'Big summary B1'), ('super', 'Super summary S1')])
def test_b2_incomplete_raises(target, label, tmp_path, monkeypatch, caplog):
    sid, calls = _setup(target, tmp_path, monkeypatch, [(TWO, dict(USAGE))])
    caplog.set_level(logging.INFO, logger='simple_memory')
    with pytest.raises(sm.SummaryIncompleteError) as ei:
        _gen(target, sid)
    err = ei.value
    assert err.label == label
    assert err.missing == ['未解线索', '设定', '秘密与知情']
    assert err.record['status'] == 'incomplete'
    assert err.record['missing_sections'] == ['未解线索', '设定', '秘密与知情']
    assert err.record['content'] == TWO
    assert len(calls) == 1
    warn = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warn == [f'{label} incomplete: missing_sections={err.missing} output_chars={len(TWO)}']


# ---------------------------------------------------------------------------
# B3：同输入 + records 关 -> status ok、不抛、无 WARNING（与 b9b02ca 一致）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
def test_b3_records_disabled_behavior_unchanged(target, tmp_path, monkeypatch, caplog):
    sid, calls = _setup(target, tmp_path, monkeypatch, [(TWO, dict(USAGE))], records=False)
    caplog.set_level(logging.INFO, logger='simple_memory')
    rec = _gen(target, sid)
    assert rec['status'] == 'ok'
    assert 'missing_sections' not in rec
    assert rec['content'] == TWO
    assert len(calls) == 1
    assert not [r for r in caplog.records if 'incomplete' in r.getMessage()]


# ---------------------------------------------------------------------------
# B4：★ 重试路径
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
def test_b4_star_retry_then_complete_ok(target, tmp_path, monkeypatch):
    # 首版既缺 ★ 又缺段；重试版五段齐全
    first = '## 剧情\n旧。\n\n## 人物档案\n小二：跑堂。'
    sid, calls = _setup(target, tmp_path, monkeypatch, [(first, dict(USAGE)), (FIVE_RETRY, dict(USAGE))])
    rec = _gen(target, sid)
    assert rec['status'] == 'ok'
    assert '★ 陆小环' in rec['content']
    assert len(calls) == 2


@pytest.mark.parametrize('target', ['big', 'super'])
def test_b4_star_retry_still_incomplete_raises(target, tmp_path, monkeypatch):
    first = '## 剧情\n旧。\n\n## 人物档案\n小二：跑堂。'
    sid, calls = _setup(target, tmp_path, monkeypatch, [(first, dict(USAGE)), (TWO, dict(USAGE))])
    with pytest.raises(sm.SummaryIncompleteError) as ei:
        _gen(target, sid)
    assert ei.value.missing == ['未解线索', '设定', '秘密与知情']
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# 调度层：直接驱动 _run_session_memory_job 的第 2/3 步
# ---------------------------------------------------------------------------
SID_JOB = 'r4b_job'


def _job_env(tmp_path, monkeypatch, *, records=True, big_replies=None, super_replies=None,
             seed_bigs=0):
    """构造一个已满 10 轮小结的会话，让 job 第 2 步必触发（seed_bigs 可预置大总结）。"""
    _patch_session(monkeypatch, tmp_path, SID_JOB)
    sm.save_turn_summaries(SID_JOB, [])
    sm.save_big_summaries(SID_JOB, [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': f'## 剧情\nB{i}\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n'
                    '## 设定\n无\n\n## 秘密与知情\n无',
         'edited': False, 'stale': False}
        for i in range(1, seed_bigs + 1)
    ])
    sm.save_super_summaries(SID_JOB, [])
    _seed_turns(SID_JOB)
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: records)
    monkeypatch.setattr('simple_memory._memory_thresholds', lambda: (10, 5))
    monkeypatch.setattr('simple_memory.session_lock', lambda sid: __import__('contextlib').nullcontext())
    monkeypatch.setattr('simple_memory.active_user_context', lambda uid: __import__('contextlib').nullcontext())
    monkeypatch.setattr('simple_memory.set_active_character_override', lambda cid: None)
    monkeypatch.setattr('simple_memory.reset_active_character_override', lambda tok: None)

    seq = {'big': list(big_replies or []), 'super': list(super_replies or [])}

    def _fake(cfg, sys_p, usr_p):
        # 用 system_prompt 区分大/超级总结
        kind = 'super' if '超级' in sys_p else 'big'
        pool = seq[kind]
        item = pool.pop(0) if len(pool) > 1 else (pool[0] if pool else FIVE)
        return item[0], dict(item[1])

    monkeypatch.setattr('simple_memory.call_model', _fake)
    return seq


def _run_job():
    sm._run_session_memory_job(SID_JOB, 'u', 'c')


def test_b6_scheduler_accepts_incomplete_on_third_attempt(tmp_path, monkeypatch, caplog):
    _job_env(tmp_path, monkeypatch, big_replies=[(TWO, dict(USAGE))])
    caplog.set_level(logging.INFO, logger='simple_memory')
    key = (SID_JOB, 'big', 1)

    _run_job()
    assert sm.load_big_summaries(SID_JOB) == []
    assert sm._INCOMPLETE_ATTEMPTS.get(key) == 1

    _run_job()
    assert sm.load_big_summaries(SID_JOB) == []
    assert sm._INCOMPLETE_ATTEMPTS.get(key) == 2

    _run_job()
    bigs = sm.load_big_summaries(SID_JOB)
    assert len(bigs) == 1
    assert bigs[0]['status'] == 'incomplete'
    assert bigs[0]['missing_sections'] == ['未解线索', '设定', '秘密与知情']
    assert key not in sm._INCOMPLETE_ATTEMPTS

    accepted = [r.getMessage() for r in caplog.records if 'accepted after' in r.getMessage()]
    assert accepted == [
        "Big summary B1 accepted after 3 incomplete attempts: "
        "missing_sections=['未解线索', '设定', '秘密与知情']"
    ]


def test_b7_scheduler_success_clears_counter(tmp_path, monkeypatch):
    _job_env(tmp_path, monkeypatch, big_replies=[(TWO, dict(USAGE)), (FIVE, dict(USAGE))])
    key = (SID_JOB, 'big', 1)

    _run_job()
    assert sm.load_big_summaries(SID_JOB) == []
    assert sm._INCOMPLETE_ATTEMPTS.get(key) == 1

    _run_job()
    bigs = sm.load_big_summaries(SID_JOB)
    assert len(bigs) == 1 and bigs[0]['status'] == 'ok'
    assert 'missing_sections' not in bigs[0]
    assert key not in sm._INCOMPLETE_ATTEMPTS


def test_b8_scheduler_super_incomplete_third_attempt(tmp_path, monkeypatch, caplog):
    # 预置 5 份大总结，使超级总结 S1（需 big>=5）在第 3 步立即触发
    _job_env(tmp_path, monkeypatch, seed_bigs=5, big_replies=[(FIVE, dict(USAGE))],
             super_replies=[(TWO, dict(USAGE))])
    caplog.set_level(logging.INFO, logger='simple_memory')
    key = (SID_JOB, 'super', 1)

    _run_job()
    assert len(sm.load_big_summaries(SID_JOB)) == 5
    assert sm.load_super_summaries(SID_JOB) == []
    assert sm._INCOMPLETE_ATTEMPTS.get(key) == 1

    _run_job()  # 大总结已够，只有超级总结继续重试
    assert sm.load_super_summaries(SID_JOB) == []
    assert sm._INCOMPLETE_ATTEMPTS.get(key) == 2

    _run_job()
    supers = sm.load_super_summaries(SID_JOB)
    assert len(supers) == 1 and supers[0]['status'] == 'incomplete'
    assert supers[0]['missing_sections'] == ['未解线索', '设定', '秘密与知情']
    assert key not in sm._INCOMPLETE_ATTEMPTS
    assert any('Super summary S1 accepted after 3 incomplete attempts' in r.getMessage()
               for r in caplog.records)


def test_b9_regenerate_incomplete_is_failed_no_counter(tmp_path, monkeypatch):
    """第 4 步 regenerate 缺段：走既有 except Exception，status=failed 且保留旧内容。"""
    _job_env(tmp_path, monkeypatch, big_replies=[(TWO, dict(USAGE))])
    sm.save_turn_summaries(SID_JOB, [])
    sm.save_big_summaries(SID_JOB, [
        {'index': 1, 'turn_start': 1, 'turn_end': 10, 'status': 'ok',
         'content': '## 剧情\n旧内容\n\n## 人物档案\n★ 陆小环：主角。', 'edited': False, 'stale': False},
    ])
    sm.save_super_summaries(SID_JOB, [])
    # 轮次仍够但只够一份大总结，避免第 2 步再触发（已存在 1 份时 next=2 需 20 轮）
    monkeypatch.setattr('simple_memory._REGEN_JOBS', {SID_JOB: [{'type': 'big_summary', 'target_id': 1}]})

    _run_job()

    bigs = sm.load_big_summaries(SID_JOB)
    assert len(bigs) == 1
    assert bigs[0]['status'] == 'failed'
    assert bigs[0]['content'] == '## 剧情\n旧内容\n\n## 人物档案\n★ 陆小环：主角。'
    assert 'incomplete' in bigs[0]['error']
    assert sm._INCOMPLETE_ATTEMPTS == {}


def test_b10_records_disabled_no_counter(tmp_path, monkeypatch, caplog):
    _job_env(tmp_path, monkeypatch, records=False, big_replies=[(TWO, dict(USAGE))])
    caplog.set_level(logging.INFO, logger='simple_memory')

    _run_job()
    bigs = sm.load_big_summaries(SID_JOB)
    assert len(bigs) == 1 and bigs[0]['status'] == 'ok'   # 与 b9b02ca 一致：直接写入
    assert sm._INCOMPLETE_ATTEMPTS == {}
    assert not [r for r in caplog.records if 'incomplete' in r.getMessage()]
