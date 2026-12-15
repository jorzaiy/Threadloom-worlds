#!/usr/bin/env python3
"""R5 验收：大/超级总结的 system_prompt 与 prompts/memory/*.md 的五段保持一致。

背景：v15 试用里 super1 三次都把第五段写成「### 秘密与知情」（三级标题），
被 R4 的 _SECTION_HEADING_RE（只认 '## '）判缺段并落盘 incomplete。
根因之一是代码里硬编码的 system_prompt 只列了四个二级标题。

本文件只断言 system_prompt 文本，不改行为；全部 mock call_model，不发真实请求。
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

SECTIONS = sm.BIG_SUPER_REQUIRED_SECTIONS
FIVE_SECTIONS = '## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n## 设定\n无\n\n## 秘密与知情\n无'
FOUR_SECTIONS = '## 剧情\n甲。\n\n## 人物档案\n小二：跑堂。\n\n## 未解线索\n无\n\n## 设定\n无'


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


def _role_cfg():
    return {'model': 'mock', 'max_output_tokens': 4000, 'stream': False,
            'response_format': {'type': 'json_object'}, 'temperature': 0.3}


def _fake_call_model(sink, reply=FIVE_SECTIONS):
    """sink 收 (system_prompt, user_prompt) 二元组。"""
    def _fake(cfg, sys_p, usr_p):
        sink.append((sys_p, usr_p))
        return reply, {'model': 'mock', 'input_tokens': 1, 'output_tokens': 2, 'finish_reason': 'stop'}
    return _fake


def _run(target, tmp_path, monkeypatch, sink_reply=FIVE_SECTIONS, big_seed_cache=None):
    sid = f'r5_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
    if big_seed_cache is not None:
        sm.save_big_summaries(sid, big_seed_cache)
    else:
        _seed_bigs(sid)
    monkeypatch.delenv('THREADLOOM_MODEL_TIMEOUT', raising=False)
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: _role_cfg())
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)
    sink = []
    monkeypatch.setattr('simple_memory.call_model', _fake_call_model(sink, sink_reply))
    if target == 'big':
        sm.generate_big_summary(sid, 1, big_every=10)
    else:
        sm.generate_super_summary(sid, 1, big_every=10, super_every=5)
    return sink


# ---------------------------------------------------------------------------
# R5-1 / R5-2：两句 system_prompt 各自的文本要求
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target,greeting', [('big', '长期记忆整合助手'), ('super', '超级记忆提炼专家')])
def test_r5_system_prompt_lists_five_sections(tmp_path, monkeypatch, target, greeting):
    sink = _run(target, tmp_path, monkeypatch)
    assert len(sink) == 1
    sys_p = sink[0][0]

    assert greeting in sys_p
    assert '五个二级标题' in sys_p, f'{target} system_prompt 未写「五个二级标题」: {sys_p}'
    assert '四个二级标题' not in sys_p, f'{target} system_prompt 仍残留「四个二级标题」: {sys_p}'
    assert '## 秘密与知情' in sys_p


# ---------------------------------------------------------------------------
# R5-3 / R5-4：BIG_SUPER_REQUIRED_SECTIONS 里每个名字都以「'## 名字'」形式出现
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
def test_r5_every_required_section_quoted_in_prompt(tmp_path, monkeypatch, target):
    sink = _run(target, tmp_path, monkeypatch)
    sys_p = sink[-1][0]
    for name in SECTIONS:
        assert f"'## {name}'" in sys_p, f'{target} system_prompt 缺少 {name!r} 的引号形式'
    # 顺序也要与常量一致，避免只改了列表却打乱顺序
    positions = [sys_p.index(f"'## {name}'") for name in SECTIONS]
    assert positions == sorted(positions), f'{target} system_prompt 段名顺序与 BIG_SUPER_REQUIRED_SECTIONS 不一致'


# ---------------------------------------------------------------------------
# R5-5：常量与两句 prompt 互相咬合（以后再追加段时，漏改 prompt 会红）
# ---------------------------------------------------------------------------
def test_r5_constant_still_five_sections():
    assert SECTIONS == ('剧情', '人物档案', '未解线索', '设定', '秘密与知情')


@pytest.mark.parametrize('target', ['big', 'super'])
def test_r5_prompt_covers_whole_constant(tmp_path, monkeypatch, target):
    sink = _run(target, tmp_path, monkeypatch)
    sys_p = sink[-1][0]
    covered = [name for name in SECTIONS if f"'## {name}'" in sys_p]
    assert covered == list(SECTIONS), f'{target} system_prompt 未覆盖全部必备段: 缺 {set(SECTIONS) - set(covered)}'


# ---------------------------------------------------------------------------
# R5-6 / R5-7：★ retry 那次调用复用同一 system_prompt
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('target', ['big', 'super'])
def test_r5_star_retry_uses_same_system_prompt(tmp_path, monkeypatch, target):
    sid = f'r5_retry_{target}'
    _patch_session(monkeypatch, tmp_path, sid)
    _seed_turns(sid)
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
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)
    sink = []

    def _fake(cfg, sys_p, usr_p):
        sink.append((sys_p, usr_p))
        if len(sink) == 1:  # 首次故意漏 ★，触发重试
            return FOUR_SECTIONS, {'model': 'mock'}
        return FIVE_SECTIONS, {'model': 'mock'}

    monkeypatch.setattr('simple_memory.call_model', _fake)
    if target == 'big':
        res = sm.generate_big_summary(sid, 1, big_every=10)
    else:
        res = sm.generate_super_summary(sid, 1, big_every=10, super_every=5)

    assert len(sink) == 2, '应发生一次 ★ 重试'
    assert sink[0][0] == sink[1][0], f'{target} ★ retry 的 system_prompt 与首次调用的不一致'
    for name in SECTIONS:
        assert f"'## {name}'" in sink[1][0]
    assert '五个二级标题' in sink[1][0]
    # 重试只改 user_prompt（追加 ★ 提示），system_prompt 逐字不变
    assert sink[1][1] != sink[0][1]
    assert res['status'] == 'ok'


# ---------------------------------------------------------------------------
# R5-8：R5 只改这两句，没有偷偷动 R4 的段校验常量或重试上限
# ---------------------------------------------------------------------------
def test_r5_leaves_r4_machinery_alone():
    assert sm.INCOMPLETE_MAX_ATTEMPTS == 3
    assert sm.BIG_SUPER_REQUIRED_SECTIONS == ('剧情', '人物档案', '未解线索', '设定', '秘密与知情')
    # _SECTION_HEADING_RE 仍只认二级标题（R5 明确不改它）：三级标题解出来的名字是 '# 秘密与知情'，不是 '秘密与知情'
    for line in ('## 秘密与知情', '  ## 秘密与知情', '## 秘密与知情  '):
        m = sm._SECTION_HEADING_RE.match(line)
        assert m and m.group(1) == '秘密与知情', f'{line!r} 应被识别为二级标题'
    # 三级/四级标题吃不到「秘密与知情」这个名字（v15 真实踩到的形态）
    assert sm._SECTION_HEADING_RE.match('### 秘密与知情').group(1) == '# 秘密与知情'
    assert sm._SECTION_HEADING_RE.match('#### 秘密与知情').group(1) == '## 秘密与知情'
    assert sm._SECTION_HEADING_RE.match('# 秘密与知情') is None
    assert sm._SECTION_HEADING_RE.match('正文 ## 秘密与知情') is None
    # 三级标题仍判缺段，R4 行为不变
    assert sm._missing_summary_sections('## 剧情\n甲。\n\n### 秘密与知情\n无') == ['人物档案', '未解线索', '设定', '秘密与知情']
