#!/usr/bin/env python3
"""T3 验收：super/big 提示词轮次写法 + 超级总结长度上限日志 + 超级总结交界补大总结。

全部 mock call_model，不发真实请求。
"""
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

FIVE_SECTIONS = (
    '## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n'
    '## 未解线索\n无\n\n## 设定\n无\n\n## 秘密与知情\n无'
)


def _patch_session(monkeypatch, tmp_path, sid):
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda s, create=False: tmp_path / s)


def _seed_turns(sid, n=10):
    sm.save_turn_summaries(sid, [
        {'turn': t, 'turn_id': f'turn-{t:04d}', 'summary': f'第{t}轮：陆小环在后院点灯。', 'status': 'ok',
         'reply_hash': f'h{t}', 'model': 'mock', 'state_after': {'time': '夜', 'location': '后院'}}
        for t in range(1, n + 1)
    ])


def _big(index, turn_start, turn_end, star=False):
    profile = '★ 陆小环：主角。' if star else '陆小环：主角。'
    return {
        'index': index,
        'turn_start': turn_start,
        'turn_end': turn_end,
        'status': 'ok',
        'content': f'## 剧情\nB{index}的剧情。\n\n## 人物档案\n{profile}\n\n## 未解线索\n无\n\n## 设定\n无\n\n## 秘密与知情\n无',
        'edited': False,
        'stale': False,
    }


def _seed_bigs(sid, n=15, every=10):
    sm.save_big_summaries(sid, [
        _big(i, (i - 1) * every + 1, i * every) for i in range(1, n + 1)
    ])


def _super(index, turn_start, turn_end, big_range):
    return {
        'index': index,
        'turn_start': turn_start,
        'turn_end': turn_end,
        'big_range': big_range,
        'status': 'ok',
        'content': '## 剧情\n超长剧情。\n\n## 人物档案\n陆小环：主角。\n\n## 未解线索\n无\n\n## 设定\n无\n\n## 秘密与知情\n无',
        'edited': False,
        'stale': False,
    }


def _role_cfg():
    return {'model': 'mock', 'max_output_tokens': 4000, 'stream': False}


def _patch_model(monkeypatch, replies, records=True):
    seq = list(replies)
    calls = []

    def _fake(cfg, sys_p, usr_p):
        calls.append(usr_p)
        return seq.pop(0) if len(seq) > 1 else seq[0]

    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    monkeypatch.setattr('simple_memory.call_model', _fake)
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: records)
    return calls


# ---------------------------------------------------------------------------
# ① 有 super（1–150）、B1–B15：只补 B15
# ---------------------------------------------------------------------------
def test_t3_gap_after_super_includes_covered_last_big(tmp_path, monkeypatch):
    sid = 't3_gap_b15'
    _patch_session(monkeypatch, tmp_path, sid)
    sm.save_super_summaries(sid, [_super(1, 1, 150, [1, 15])])
    _seed_bigs(sid, n=15)

    ctx = sm.build_memory_context(sid)

    block = ctx['big_summary_block']
    assert '### 大总结 B15 (第141-150轮)' in block
    for i in range(1, 15):
        assert f'### 大总结 B{i} (' not in block
        assert f'B{i}的剧情。' not in block
    assert [it['index'] for it in ctx['big_summary_items']] == [15]


# ---------------------------------------------------------------------------
# ② 再加入 B16：只含 B16，不含 B15
# ---------------------------------------------------------------------------
def test_t3_gap_after_super_newer_big_replaces_covered(tmp_path, monkeypatch):
    sid = 't3_gap_b16'
    _patch_session(monkeypatch, tmp_path, sid)
    sm.save_super_summaries(sid, [_super(1, 1, 150, [1, 15])])
    _seed_bigs(sid, n=16)

    ctx = sm.build_memory_context(sid)

    block = ctx['big_summary_block']
    assert '### 大总结 B16 (第151-160轮)' in block
    assert '### 大总结 B15' not in block
    assert 'B15的剧情。' not in block
    assert [it['index'] for it in ctx['big_summary_items']] == [16]


# ---------------------------------------------------------------------------
# ③ 没有超级总结时行为与现状相同（全部大总结照旧）
# ---------------------------------------------------------------------------
def test_t3_no_super_keeps_all_bigs(tmp_path, monkeypatch):
    sid = 't3_no_super'
    _patch_session(monkeypatch, tmp_path, sid)
    sm.save_super_summaries(sid, [])
    _seed_bigs(sid, n=16)

    ctx = sm.build_memory_context(sid)

    block = ctx['big_summary_block']
    for i in range(1, 17):
        assert f'### 大总结 B{i} (第{(i - 1) * 10 + 1}-{i * 10}轮)' in block
    assert [it['index'] for it in ctx['big_summary_items']] == list(range(1, 17))
    assert ctx['last_super_turn_end'] == 0
    assert ctx['last_big_turn_end'] == 160


# ---------------------------------------------------------------------------
# ④ generate_super_summary 的 user_prompt 里每份大总结标题都带 (第a-b轮)
# ---------------------------------------------------------------------------
def test_t3_super_user_prompt_big_titles_have_turn_spans(tmp_path, monkeypatch):
    sid = 't3_super_prompt'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid, n=15)
    calls = _patch_model(monkeypatch, [(FIVE_SECTIONS, {})])

    sm.generate_super_summary(sid, 1, big_every=10, super_every=15)

    assert len(calls) == 1
    user_prompt = calls[0]
    for i in range(1, 16):
        a = (i - 1) * 10 + 1
        b = i * 10
        assert f'### 大总结 B{i} (第{a}-{b}轮)' in user_prompt


# ---------------------------------------------------------------------------
# ⑤ 超级总结 content > 6500 时打 WARNING，内容不被截断
# ---------------------------------------------------------------------------
def test_t3_super_over_length_cap_warns_without_truncation(tmp_path, monkeypatch, caplog):
    sid = 't3_over_cap'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid, n=5)
    long_reply = (
        '## 剧情\n' + ('甲' * 7000) + '\n\n## 人物档案\n陆小环：主角。\n\n'
        '## 未解线索\n无\n\n## 设定\n无\n\n## 秘密与知情\n无'
    )
    assert len(long_reply) > 6500
    _patch_model(monkeypatch, [(long_reply, {})])

    caplog.set_level(logging.WARNING, logger='simple_memory')
    rec = sm.generate_super_summary(sid, 1, big_every=10, super_every=5)

    assert rec['status'] == 'ok'
    assert rec['content'] == long_reply.strip()
    assert len(rec['content']) == len(long_reply)
    msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(re.match(r'^Super summary S1 over length cap: chars=\d+', m) for m in msgs), msgs


def test_t3_super_under_length_cap_no_warning(tmp_path, monkeypatch, caplog):
    sid = 't3_under_cap'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid, n=5)
    _patch_model(monkeypatch, [(FIVE_SECTIONS, {})])

    caplog.set_level(logging.WARNING, logger='simple_memory')
    sm.generate_super_summary(sid, 1, big_every=10, super_every=5)

    msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert not any('over length cap' in m for m in msgs), msgs


# ---------------------------------------------------------------------------
# ⑥ 两份提示词里不再出现「100 轮」「500 轮」「5 份大总结」
# ---------------------------------------------------------------------------
def test_t3_prompts_have_no_legacy_fixed_spans():
    for name in ('super-summary.md', 'big-summary.md'):
        text = (ROOT / 'prompts' / 'memory' / name).read_text(encoding='utf-8')
        assert '100 轮' not in text, name
        assert '500 轮' not in text, name
        assert '5 份大总结' not in text, name


# ---------------------------------------------------------------------------
# ⑦ index=3, big_every=10：user_prompt 含轮次对照表 B1/B10/B15，不含 B16
# ---------------------------------------------------------------------------
def test_t3_super_user_prompt_big_span_table(tmp_path, monkeypatch):
    sid = 't3_span_table'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid, n=15)
    calls = _patch_model(monkeypatch, [(FIVE_SECTIONS, {})])

    sm.generate_super_summary(sid, 3, big_every=10, super_every=5)

    assert len(calls) == 1
    user_prompt = calls[0]
    assert 'B1=第1-10轮' in user_prompt
    assert 'B10=第91-100轮' in user_prompt
    assert 'B15=第141-150轮' in user_prompt
    assert 'B16=' not in user_prompt


# ---------------------------------------------------------------------------
# ⑧ 模板里的 {big_span_table} 已被替换，user_prompt 不含字面占位符
# ---------------------------------------------------------------------------
def test_t3_super_user_prompt_span_table_placeholder_filled(tmp_path, monkeypatch):
    sid = 't3_span_placeholder'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    _seed_bigs(sid, n=15)
    calls = _patch_model(monkeypatch, [(FIVE_SECTIONS, {})])

    sm.generate_super_summary(sid, 3, big_every=10, super_every=5)

    assert len(calls) == 1
    assert '{big_span_table}' not in calls[0]
