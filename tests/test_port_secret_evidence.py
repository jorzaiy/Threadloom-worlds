#!/usr/bin/env python3
"""P-4（port from prod 537c8f7）：秘密 evidence 接地校验。"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

SID = 'p4_secret'


def _setup(tmp_path, monkeypatch, *, user='打探消息', reply, secrets, prev_secrets=None):
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda sid, create=False: tmp_path / sid)
    pair = {'turn_index': 2, 'turn_id': 'turn-0002',
            'user': {'role': 'user', 'content': user},
            'assistant': {'role': 'assistant', 'content': reply}}
    monkeypatch.setattr('simple_memory.load_history_turn_pair', lambda _s, _t: pair)
    if prev_secrets:
        sm.save_turn_summaries(SID, [{'turn': 1, 'turn_id': 'turn-0001', 'status': 'ok', 'reply_hash': 'h1',
                                      'summary': '前情', 'model': 'mock',
                                      'state_after': {'secrets': prev_secrets}}])
    else:
        sm.save_turn_summaries(SID, [])
    resp = {'summary': '本轮小结', 'state': {'time': '夜', 'location': '茶馆', 'secrets': secrets}}
    monkeypatch.setattr('simple_memory.call_model',
                        lambda c, s, u: (json.dumps(resp, ensure_ascii=False), {}))
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: {'model': 'mock'})
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)


def _sec(content, **extra):
    d = {'content': content, 'owner': '陆小环', 'knowers': ['陆小环']}
    d.update(extra)
    return d


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('evidence,user_text,reply_text,expected', [
    ('东厢有间密室', '探查', '东厢有间密室，门锁着。', True),
    ('东厢有间密室', '探查', '东厢有间密室，门锁着。', True),
    ('密室在东厢', '密室在东厢', '', True),
    ('西厢有间密室', '探查', '东厢有间密室，门锁着。', False),
    ('', '探查', '东厢有间密室。', False),
    (None, '探查', '东厢有间密室。', False),
    ('密', '探查', '东厢有间密室。', False),      # 归一后不足 2 字
    ('密 室 在 东 厢', '探查', '密室在东厢。', True),  # 空白与标点被归一
    ('密室，在东厢。', '探查', '密室在东厢!', True),
])
def test_p4_verify_evidence_helper(evidence, user_text, reply_text, expected):
    assert sm._verify_evidence_in_text(evidence, user_text, reply_text) is expected


# ---------------------------------------------------------------------------
# 生成流程
# ---------------------------------------------------------------------------
def test_p4_new_secret_with_valid_evidence_kept(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, reply='东厢有间密室，门锁着。',
           secrets=[_sec('密室在东厢', evidence='东厢有间密室')])
    out = sm.generate_turn_summary(SID, 2)
    assert [s['content'] for s in out['state_after']['secrets']] == ['密室在东厢']


def test_p4_new_secret_without_evidence_loose_matches(tmp_path, monkeypatch):
    """无 evidence 时用 4 字连续片段宽松匹配。"""
    _setup(tmp_path, monkeypatch, reply='东厢有间密室，门锁着。',
           secrets=[_sec('东厢有间密室')])
    out = sm.generate_turn_summary(SID, 2)
    assert [s['content'] for s in out['state_after']['secrets']] == ['东厢有间密室']


def test_p4_new_secret_ungrounded_discarded(tmp_path, monkeypatch, caplog):
    _setup(tmp_path, monkeypatch, reply='东厢有间密室，门锁着。',
           secrets=[_sec('密室在西厢', evidence='西厢有间密室')])
    with caplog.at_level('WARNING', logger='simple_memory'):
        out = sm.generate_turn_summary(SID, 2)
    assert out['state_after']['secrets'] == []
    msgs = [r.getMessage() for r in caplog.records if 'Discarded ungrounded secret' in r.getMessage()]
    assert len(msgs) == 1
    assert '密室在西厢' in msgs[0] and '西厢有间密室' in msgs[0]


def test_p4_new_secret_without_evidence_and_no_overlap_discarded(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, reply='东厢有间密室，门锁着。',
           secrets=[_sec('完全无关的另一件事')])
    out = sm.generate_turn_summary(SID, 2)
    assert out['state_after']['secrets'] == []


def test_p4_existing_secret_not_rechecked(tmp_path, monkeypatch, caplog):
    """上一轮 state.secrets 里已有的内容不校验。"""
    prev = [_sec('密室在西厢')]
    _setup(tmp_path, monkeypatch, reply='东厢有间密室，门锁着。',
           secrets=[_sec('密室在西厢'), _sec('密室在东厢', evidence='东厢有间密室')],
           prev_secrets=prev)
    with caplog.at_level('WARNING', logger='simple_memory'):
        out = sm.generate_turn_summary(SID, 2)
    contents = [s['content'] for s in out['state_after']['secrets']]
    assert contents == ['密室在西厢', '密室在东厢']
    assert not [r for r in caplog.records if 'Discarded ungrounded secret' in r.getMessage()]


def test_p4_limit_8_and_overflow_unchanged(tmp_path, monkeypatch):
    """接地通过后，8 条上限与归档逻辑不变。"""
    reply = '，'.join(f'秘密第{i}号' for i in range(1, 13))
    _setup(tmp_path, monkeypatch, reply=reply,
           secrets=[_sec(f'秘密第{i}号', evidence=f'秘密第{i}号') for i in range(1, 13)])
    out = sm.generate_turn_summary(SID, 2)
    assert len(out['state_after']['secrets']) == 8
    assert out['state_after']['secrets'][0]['content'] == '秘密第5号'
    for i in range(1, 5):
        assert f'【知情】（归档）秘密第{i}号' in out['summary']


def test_p4_discard_happens_before_limit(tmp_path, monkeypatch):
    """先丢弃无依据的，再按 8 条截断。"""
    reply = '，'.join(f'真秘密第{i}号' for i in range(1, 11))
    secrets = [_sec(f'假秘密第{i}号') for i in range(1, 6)]
    secrets += [_sec(f'真秘密第{i}号', evidence=f'真秘密第{i}号') for i in range(1, 11)]
    _setup(tmp_path, monkeypatch, reply=reply, secrets=secrets)
    out = sm.generate_turn_summary(SID, 2)
    contents = [s['content'] for s in out['state_after']['secrets']]
    assert contents == [f'真秘密第{i}号' for i in range(3, 11)]
    assert len(contents) == 8


def test_p4_other_fields_preserved(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, reply='东厢有间密室，门锁着。',
           secrets=[{'content': '密室在东厢', 'evidence': '东厢有间密室', 'owner': '陆小环',
                     'knowers': ['陆小环', '王二'], 'misbelief': {'王二': '在正房'},
                     'suspects': {'王二': 0.4}}])
    out = sm.generate_turn_summary(SID, 2)
    sec = out['state_after']['secrets'][0]
    assert sec == {'content': '密室在东厢', 'owner': '陆小环', 'knowers': ['陆小环', '王二'],
                   'misbelief': {'王二': '在正房'}, 'suspects': {'王二': 0.4}}
    assert 'evidence' not in sec
