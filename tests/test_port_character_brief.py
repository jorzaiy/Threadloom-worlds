#!/usr/bin/env python3
"""P-5（port from prod 537c8f7）：主角概要改由 _build_character_core_brief 生成。"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

SID = 'p5_brief'


def _fake_character(monkeypatch, character=None, profile=None, raise_character=False):
    monkeypatch.setattr('player_profile.load_effective_player_profile', lambda: dict(profile or {}))
    monkeypatch.setattr('paths.resolve_layered_source', lambda p: Path('/tmp/fake-character-data.json'))

    def _read(path):
        if raise_character:
            raise OSError('character-data 缺失')
        return dict(character or {})

    monkeypatch.setattr('paths.read_json_file', _read)


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------
def test_p5_brief_full_profile_and_world(monkeypatch):
    _fake_character(monkeypatch,
                    character={'name': '碎影江湖', 'coreDescription': {'summary': '  刀光与酒旗的江湖  '}},
                    profile={'name': '陆小环', 'gender': '女', 'status': '镖师', 'origin': '青州'})
    out = sm._build_character_core_brief(SID)
    lines = out.splitlines()
    assert lines[0] == '- 设定世界：碎影江湖（刀光与酒旗的江湖）'
    assert lines[1] == '- 主角基准档案：姓名【陆小环】，性别【女】，身份【镖师】，出身【青州】。'
    assert lines[2].startswith('- 【极其重要】严禁脱离原文凭空捏造')


def test_p5_brief_without_world_puts_profile_first(monkeypatch):
    _fake_character(monkeypatch, character={}, profile={'name': '陆小环'})
    lines = sm._build_character_core_brief(SID).splitlines()
    assert lines[0] == '- 主角基准档案：姓名【陆小环】。'
    assert len(lines) == 2


def test_p5_brief_default_protagonist_name(monkeypatch):
    _fake_character(monkeypatch, character={}, profile={})
    assert '- 主角基准档案：姓名【主角】。' in sm._build_character_core_brief(SID)


def test_p5_brief_core_description_string_truncated(monkeypatch):
    _fake_character(monkeypatch,
                    character={'name': '血蚀纪', 'description': '长' * 300 + '\r\n尾巴'},
                    profile={'name': '甲'})
    out = sm._build_character_core_brief(SID)
    assert '- 设定世界：血蚀纪（' in out
    desc = out.split('（', 1)[1].split('）', 1)[0]
    assert len(desc) == 140
    assert '\r' not in desc and '\n' not in desc


def test_p5_brief_expands_crlf_before_truncate(monkeypatch):
    """prod 语义：截断前只把 \\r 换成空格，\\n 会保留（照抄）。"""
    _fake_character(monkeypatch, character={'name': 'X', 'description': 'a\rb'}, profile={'name': '甲'})
    assert '（a b）' in sm._build_character_core_brief(SID)


def test_p5_brief_falls_back_on_error(monkeypatch):
    _fake_character(monkeypatch, raise_character=True)
    out = sm._build_character_core_brief(SID)
    assert out == '请维持主角身份与世界观设定一致（character-data 缺失）'


def test_p5_brief_falls_back_when_profile_raises(monkeypatch):
    monkeypatch.setattr('player_profile.load_effective_player_profile',
                        lambda: (_ for _ in ()).throw(RuntimeError('档案损坏')))
    out = sm._build_character_core_brief(SID)
    assert out.startswith('请维持主角身份与世界观设定一致（')
    assert '档案损坏' in out


# ---------------------------------------------------------------------------
# generate_turn_summary 集成
# ---------------------------------------------------------------------------
def _run_turn(tmp_path, monkeypatch):
    monkeypatch.setattr('simple_memory.resolve_session_dir', lambda sid, create=False: tmp_path / sid)
    pair = {'turn_index': 1, 'turn_id': 'turn-0001',
            'user': {'role': 'user', 'content': '我推门进屋'},
            'assistant': {'role': 'assistant', 'content': '屋内点着一盏油灯。'}}
    monkeypatch.setattr('simple_memory.load_history_turn_pair', lambda s, t: pair)
    monkeypatch.setattr('simple_memory.is_records_enabled', lambda: False)
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda r: {'model': 'mock'})
    captured = []
    monkeypatch.setattr('simple_memory.call_model',
                        lambda c, s, u: (captured.append(u), (json.dumps(
                            {'summary': '进屋', 'state': {}}, ensure_ascii=False), {}))[1])
    sm.save_turn_summaries(SID, [])
    sm.generate_turn_summary(SID, 1)
    return captured[0]


def test_p5_turn_prompt_uses_brief(tmp_path, monkeypatch):
    _fake_character(monkeypatch, character={'name': '碎影江湖'}, profile={'name': '陆小环'})
    prompt = _run_turn(tmp_path, monkeypatch)
    assert '- 设定世界：碎影江湖' in prompt
    assert '主角基准档案：姓名【陆小环】' in prompt
    assert '请维持主角身份与世界观设定一致' not in prompt


def test_p5_turn_prompt_fallback_line_on_error(tmp_path, monkeypatch):
    _fake_character(monkeypatch, raise_character=True)
    prompt = _run_turn(tmp_path, monkeypatch)
    assert '请维持主角身份与世界观设定一致（character-data 缺失）' in prompt


def test_p5_turn_prompt_other_fields_unchanged(tmp_path, monkeypatch):
    _fake_character(monkeypatch, character={}, profile={'name': '陆小环'})
    prompt = _run_turn(tmp_path, monkeypatch)
    assert '暂无前序小结' in prompt
    assert '暂无大总结档案' in prompt
    assert '我推门进屋' in prompt and '屋内点着一盏油灯。' in prompt
