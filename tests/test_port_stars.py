#!/usr/bin/env python3
"""P-3（port from prod 537c8f7）：剥离未授权 ★。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

SEC = ('\n\n## 未解线索\n无\n\n## 设定\n无\n\n## 秘密与知情\n无')


def _md(profile):
    return '## 剧情\n甲。\n\n## 人物档案\n' + profile + SEC


def _patch_session(monkeypatch, tmp_path, sid):
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda s, create=False: tmp_path / s)


def _seed_turns(sid, n=10):
    sm.save_turn_summaries(sid, [
        {'turn': t, 'turn_id': f'turn-{t:04d}', 'summary': f'第{t}轮：陆小环在后院点灯。', 'status': 'ok',
         'reply_hash': f'h{t}', 'model': 'mock', 'state_after': {'time': '夜', 'location': '后院'}}
        for t in range(1, n + 1)
    ])


def _role_cfg():
    return {'model': 'mock', 'max_output_tokens': 4000, 'stream': False}


def _patch_model(monkeypatch, replies, records=True):
    seq = list(replies)
    calls = []

    def _fake(cfg, s, u):
        calls.append(u)
        return seq.pop(0) if len(seq) > 1 else seq[0]

    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    monkeypatch.setattr('simple_memory.call_model', _fake)
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: records)
    return calls


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------
def test_p3_strip_helper_removes_unauthorized():
    prev = _md('★ 陆小环：主角。\n王二：跑堂。')
    new = _md('★ 陆小环：主角。\n★ 王二：跑堂。\n★ 新来的：刀客。')
    out = sm.strip_unauthorized_stars(new, prev)
    assert '★ 陆小环' in out
    assert '★ 王二' not in out and '王二：跑堂。' in out
    assert '★ 新来的' not in out and '新来的：刀客。' in out


def test_p3_strip_helper_keeps_authorized():
    prev = _md('★ 陆小环：主角。\n★ 王二：跑堂。')
    new = _md('★ 陆小环：主角。\n★ 王二：跑堂。')
    assert sm.strip_unauthorized_stars(new, prev) == new


def test_p3_strip_helper_no_prev_strips_all():
    assert '★' not in sm.strip_unauthorized_stars(_md('★ 陆小环：主角。'), '')
    assert '★' not in sm.strip_unauthorized_stars(_md('★ 陆小环：主角。'), '暂无上一份大总结')
    assert '★' not in sm.strip_unauthorized_stars(_md('★ 陆小环：主角。'), '暂无上一份超级总结')


def test_p3_strip_helper_preserves_bullet_prefix():
    prev = _md('★ 陆小环：主角。')
    out = sm.strip_unauthorized_stars('- ★ 王二：跑堂。', prev)
    assert out == '- 王二：跑堂。'


# ---------------------------------------------------------------------------
# big
# ---------------------------------------------------------------------------
def test_p3_big_strips_unauthorized_against_prev(tmp_path, monkeypatch):
    sid = 'p3_big'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    sm.save_big_summaries(sid, [{'index': 0, 'turn_start': -9, 'turn_end': 0, 'status': 'ok',
                                 'content': _md('★ 陆小环：主角。'), 'edited': False, 'stale': False}])
    # 模型给王二擅自加了 ★
    _patch_model(monkeypatch, [(_md('★ 陆小环：主角。\n★ 王二：跑堂。'), {})])
    rec = sm.generate_big_summary(sid, 1, big_every=10)
    assert '★ 陆小环' in rec['content']
    assert '★ 王二' not in rec['content']
    assert '王二：跑堂。' in rec['content']


def test_p3_big_keeps_authorized_star(tmp_path, monkeypatch):
    sid = 'p3_big_keep'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    sm.save_big_summaries(sid, [{'index': 0, 'turn_start': -9, 'turn_end': 0, 'status': 'ok',
                                 'content': _md('★ 陆小环：主角。\n★ 王二：跑堂。'),
                                 'edited': False, 'stale': False}])
    _patch_model(monkeypatch, [(_md('★ 陆小环：主角。\n★ 王二：跑堂。'), {})])
    rec = sm.generate_big_summary(sid, 1, big_every=10)
    assert '★ 王二' in rec['content']


def test_p3_big1_without_prev_strips_all_stars(tmp_path, monkeypatch):
    sid = 'p3_big1'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    sm.save_big_summaries(sid, [])
    _patch_model(monkeypatch, [(_md('★ 陆小环：主角。\n★ 王二：跑堂。'), {})])
    rec = sm.generate_big_summary(sid, 1, big_every=10)
    assert '★' not in rec['content']
    assert '陆小环：主角。' in rec['content']


def test_p3_big_retry_also_stripped(tmp_path, monkeypatch):
    """重试回复也剥离；且缺 ★ 的补回逻辑（verify_and_restore_stars）照常工作。"""
    sid = 'p3_big_retry'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    sm.save_big_summaries(sid, [{'index': 0, 'turn_start': -9, 'turn_end': 0, 'status': 'ok',
                                 'content': _md('★ 陆小环：主角。'), 'edited': False, 'stale': False}])
    first = _md('王二：跑堂。')          # 缺 ★ 陆小环 -> 触发重试
    retry = _md('★ 陆小环：主角。\n★ 王二：跑堂。')  # 补上 ★ 陆小环，但擅自给王二加 ★
    calls = _patch_model(monkeypatch, [(first, {}), (retry, {})])
    rec = sm.generate_big_summary(sid, 1, big_every=10)
    assert len(calls) == 2
    assert '★ 陆小环' in rec['content']
    assert '★ 王二' not in rec['content']


def test_p3_big_r4_sections_unaffected(tmp_path, monkeypatch):
    """剥离不影响 R4 缺段判定。"""
    sid = 'p3_big_r4'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    sm.save_big_summaries(sid, [])
    two = '## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。'
    _patch_model(monkeypatch, [(two, {})])
    with pytest.raises(sm.SummaryIncompleteError) as ei:
        sm.generate_big_summary(sid, 1, big_every=10)
    assert ei.value.missing == ['未解线索', '设定', '秘密与知情']
    # 剥离发生在校验之前，record.content 里已无 ★
    assert '★' not in ei.value.record['content']


# ---------------------------------------------------------------------------
# super
# ---------------------------------------------------------------------------
def _seed_bigs_for_super(sid, star_page='★ 陆小环：主角。'):
    sm.save_big_summaries(sid, [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': _md(star_page), 'edited': False, 'stale': False}
        for i in range(1, 6)
    ])


def test_p3_super_first_uses_bigs_text_as_reference(tmp_path, monkeypatch):
    sid = 'p3_super_first'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs_for_super(sid)
    _patch_model(monkeypatch, [(_md('★ 陆小环：主角。\n★ 王二：跑堂。'), {})])
    rec = sm.generate_super_summary(sid, 1, big_every=10, super_every=5)
    assert '★ 陆小环' in rec['content']
    assert '★ 王二' not in rec['content']


def test_p3_super_later_uses_prev_super_as_reference(tmp_path, monkeypatch):
    sid = 'p3_super_next'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid, n=20)
    _seed_bigs_for_super(sid)
    sm.save_big_summaries(sid, sm.load_big_summaries(sid) + [
        {'index': i, 'turn_start': (i - 1) * 10 + 1, 'turn_end': i * 10, 'status': 'ok',
         'content': _md('★ 陆小环：主角。'), 'edited': False, 'stale': False}
        for i in range(6, 11)
    ])
    sm.save_super_summaries(sid, [{'index': 1, 'turn_start': 1, 'turn_end': 50, 'big_range': [1, 5],
                                   'status': 'ok', 'content': _md('★ 陆小环：主角。'),
                                   'edited': False, 'stale': False}])
    _patch_model(monkeypatch, [(_md('★ 陆小环：主角。\n★ 王二：跑堂。'), {})])
    rec = sm.generate_super_summary(sid, 2, big_every=10, super_every=5)
    assert '★ 陆小环' in rec['content']
    assert '★ 王二' not in rec['content']


def test_p3_records_disabled_still_strips(tmp_path, monkeypatch):
    """剥离与 records 开关无关（★ 只由用户手动添加）。"""
    sid = 'p3_off'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    sm.save_big_summaries(sid, [])
    _patch_model(monkeypatch, [(_md('★ 陆小环：主角。'), {})], records=False)
    rec = sm.generate_big_summary(sid, 1, big_every=10)
    assert '★' not in rec['content']
