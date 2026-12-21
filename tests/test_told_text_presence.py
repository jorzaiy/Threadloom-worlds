#!/usr/bin/env python3
"""T1 单元测试：told / said_by 的在场校验增加「本轮正文出现」兜底。"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import memory_records as mr
import simple_memory as sm


def _patch_env(monkeypatch, tmp_path, *, records_enabled=True, conflict_downgrade=False, supersede_enabled=False):
    def _fake_resolve(sid, create=False):
        d = tmp_path / sid
        if create:
            d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr('memory_records.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('simple_memory.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('runtime_store.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr(
        'memory_records.load_runtime_config',
        lambda: {'memory': {
            'records_enabled': records_enabled,
            'conflict_downgrade': conflict_downgrade,
            'supersede_enabled': supersede_enabled,
        }},
    )
    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})


# ---------------------------------------------------------------------------
# 1. 复现 t95：onstage=[]，told 为赵彪→孙成，正文含两人
# ---------------------------------------------------------------------------
def test_t1_t95_repro_text_fallback_writes_told(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 't1_text_t95'
    narrator_reply = (
        '赵彪粗哑的嗓音自天井泥地上传来，伴着靴底踩碎石灰块的脆响。\n'
        '年轻燕刀卫孙成的脚步声在回廊下兜了一圈。\n'
    )
    stats = mr.ingest_turn_extraction(
        sid, 95, state={'onstage': []},
        parsed={
            'facts': [],
            'told': [{
                'speaker': '赵彪', 'listener': '孙成',
                'content': '赵彪命孙成带两人守前半夜', 'about': [],
                'speaker_believes': True,
            }],
            'corrections': [],
        },
        reply_hash='h95', baseline_facts=[],
        narrator_reply=narrator_reply,
    )
    assert stats['told_rejected_offstage'] == 0
    assert stats['actor_name_text_matched'] == 2
    assert stats['told_written'] == 1
    records = mr.load_records(sid)
    told = [r for r in records if r['knowledge_source'] == 'told']
    assert len(told) == 1
    assert told[0]['owner'] == '孙成'
    assert told[0]['told_by'] == '赵彪'
    assert told[0]['truth'] == 'unknown'


# ---------------------------------------------------------------------------
# 2. 名字不在正文里：照旧拒收
# ---------------------------------------------------------------------------
def test_t1_name_absent_from_text_still_rejected(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 't1_text_missing_name'
    stats = mr.ingest_turn_extraction(
        sid, 95, state={'onstage': []},
        parsed={
            'facts': [],
            'told': [{
                'speaker': '赵彪', 'listener': '孙成',
                'content': '赵彪命孙成带两人守前半夜', 'about': [],
                'speaker_believes': True,
            }],
            'corrections': [],
        },
        reply_hash='h95b', baseline_facts=[],
        narrator_reply='赵彪哑着嗓子吩咐了两句，天井那头应了一声。',
    )
    assert stats['told_rejected_offstage'] == 1
    assert stats['told_written'] == 0
    assert [r for r in mr.load_records(sid) if r['knowledge_source'] == 'told'] == []


# ---------------------------------------------------------------------------
# 3. narrator_reply='' 与不传该参数逐项相同
# ---------------------------------------------------------------------------
def test_t1_empty_narrator_reply_matches_default(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    parsed = {
        'facts': [{'content': '天井里有动静', 'about': ['天井']}],
        'told': [{
            'speaker': '赵彪', 'listener': '孙成',
            'content': '赵彪命孙成带两人守前半夜', 'about': [],
            'speaker_believes': True,
        }],
        'corrections': [],
    }
    sid_default = 't1_empty_default'
    stats_default = mr.ingest_turn_extraction(
        sid_default, 95, state={'onstage': ['陆小环']},
        parsed=json.loads(json.dumps(parsed, ensure_ascii=False)),
        reply_hash='h95c', baseline_facts=[],
    )
    records_default = mr.load_records(sid_default)
    facts_default = mr.load_world_facts(sid_default)

    sid_empty = 't1_empty_explicit'
    stats_empty = mr.ingest_turn_extraction(
        sid_empty, 95, state={'onstage': ['陆小环']},
        parsed=json.loads(json.dumps(parsed, ensure_ascii=False)),
        reply_hash='h95c', baseline_facts=[],
        narrator_reply='',
    )
    records_empty = mr.load_records(sid_empty)
    facts_empty = mr.load_world_facts(sid_empty)

    assert stats_empty == stats_default
    assert stats_empty['actor_name_text_matched'] == 0
    assert records_empty == records_default
    assert facts_empty == facts_default


# ---------------------------------------------------------------------------
# 4. said_by 走正文兜底：不再写成 witnessed / truth=True
# ---------------------------------------------------------------------------
def test_t1_said_by_text_fallback_goes_told_path(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 't1_said_by_text'
    stats = mr.ingest_turn_extraction(
        sid, 85, state={'onstage': []},
        parsed={
            'facts': [{
                'content': '万宝商会两辆蒙青布大车拐过往府城方向去',
                'about': ['万宝商会'],
                'said_by': '青衣小厮',
            }],
            'told': [], 'corrections': [],
        },
        reply_hash='h85', baseline_facts=[],
        narrator_reply='门前迎客的青衣小厮手脚麻利地接过缰绳，笑着应承。',
    )
    assert stats['actor_name_text_matched'] == 1
    assert stats['facts_as_speech'] == 1
    records = mr.load_records(sid)
    assert records, '应有落盘记录'
    assert all(r['knowledge_source'] == 'told' for r in records)
    assert all(r['owner'] == '主角' for r in records)
    assert all(r['told_by'] == '青衣小厮' for r in records)
    assert all(r['truth'] == 'unknown' for r in records)
    assert [r for r in records if r['knowledge_source'] == 'witnessed'] == []


# ---------------------------------------------------------------------------
# 5. witnessed 分发范围不扩大
# ---------------------------------------------------------------------------
def test_t1_witnessed_scope_not_expanded_by_text(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 't1_witnessed_scope'
    stats = mr.ingest_turn_extraction(
        sid, 96, state={'onstage': ['陆小环']},
        parsed={
            'facts': [{'content': '天井里有动静', 'about': ['天井']}],
            'told': [], 'corrections': [],
        },
        reply_hash='h96', baseline_facts=[],
        narrator_reply='赵彪的声音听着有些疲惫，孙成干脆地应了一声。',
    )
    assert stats['actor_name_text_matched'] == 0
    records = mr.load_records(sid)
    witnessed = [r for r in records if r['knowledge_source'] == 'witnessed']
    assert {r['owner'] for r in witnessed} == {'主角'}
    assert [r for r in records if r['owner'] in ('赵彪', '孙成')] == []


# ---------------------------------------------------------------------------
# 6. 单字名不兜底
# ---------------------------------------------------------------------------
def test_t1_single_char_name_not_text_matched(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 't1_single_char'
    stats = mr.ingest_turn_extraction(
        sid, 10, state={'onstage': []},
        parsed={
            'facts': [],
            'told': [{
                'speaker': '王', 'listener': '主角',
                'content': '王在门口守着', 'about': [],
                'speaker_believes': True,
            }],
            'corrections': [],
        },
        reply_hash='h10', baseline_facts=[],
        narrator_reply='王在门口守着，一动不动。',
    )
    assert stats['actor_name_text_matched'] == 0
    assert stats['told_rejected_offstage'] == 1


# ---------------------------------------------------------------------------
# 7. ambiguous 不兜底
# ---------------------------------------------------------------------------
def test_t1_ambiguous_not_text_matched(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 't1_ambiguous'
    stats = mr.ingest_turn_extraction(
        sid, 52, state={'onstage': ['右边那名官差', '佩刀官差']},
        parsed={
            'facts': [],
            'told': [{
                'speaker': '官差', 'listener': '主角',
                'content': '牢里那人昨夜咬舌自尽', 'about': [],
                'speaker_believes': True,
            }],
            'corrections': [],
        },
        reply_hash='h52', baseline_facts=[],
        narrator_reply='官差上前一步，沉声说了几句。',
    )
    assert stats['actor_name_ambiguous'] == 1
    assert stats['actor_name_text_matched'] == 0
    assert stats['told_rejected_offstage'] == 1
    assert mr.load_records(sid) == []


# ---------------------------------------------------------------------------
# 8. _process_turn_summary 传入本轮正文；取正文抛异常时传 '' 且流程不中断
# ---------------------------------------------------------------------------
def test_t1_process_turn_summary_passes_narrator_reply(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 't1_process_text'
    from runtime_store import save_history
    save_history(sid, [
        {'role': 'user', 'content': '我贴在窗板上听'},
        {'role': 'assistant', 'content': (
            '赵彪粗哑的嗓音自天井泥地上传来。\n年轻燕刀卫孙成的脚步声在回廊下兜了一圈。'
        ), 'completion_status': 'complete'},
    ])
    monkeypatch.setattr('simple_memory.resolve_provider_model', lambda role: {'model': 'mock-model'})
    reply = json.dumps({
        'summary': '主角在窗边偷听。',
        'state': {'time': '夜', 'location': '客栈', 'onstage': [], 'goal': '',
                  'risks': [], 'items': [], 'secrets': []},
        'facts': [],
        'told': [{
            'speaker': '赵彪', 'listener': '孙成',
            'content': '赵彪命孙成带两人守前半夜', 'about': [],
            'speaker_believes': True,
        }],
        'corrections': [],
    }, ensure_ascii=False)
    monkeypatch.setattr('simple_memory.call_model', lambda c, s, u: (reply, {}))

    captured: list[dict] = []

    def fake_ingest(*args, **kwargs):
        captured.append(dict(kwargs))
        return {}

    monkeypatch.setattr('simple_memory.ingest_turn_extraction', fake_ingest)
    reply_hash = hashlib.sha1(
        '赵彪粗哑的嗓音自天井泥地上传来。\n年轻燕刀卫孙成的脚步声在回廊下兜了一圈。'
        .encode('utf-8')
    ).hexdigest()
    sm.upsert_turn_summary(sid, {
        'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash, 'status': 'pending',
    })
    t_rec = sm._find_turn_record(sid, 1)
    sm._process_turn_summary(sid, t_rec, None)

    assert len(captured) == 1
    assert captured[0]['narrator_reply'] == (
        '赵彪粗哑的嗓音自天井泥地上传来。\n年轻燕刀卫孙成的脚步声在回廊下兜了一圈。'
    )


def test_t1_process_turn_summary_load_error_passes_empty_reply(tmp_path, monkeypatch, caplog):
    import logging
    _patch_env(monkeypatch, tmp_path, records_enabled=True)
    sid = 't1_process_load_error'
    narrator_text = '赵彪粗哑的嗓音自天井泥地上传来。'
    pair = {'user': {'content': '我贴在窗板上听'}, 'assistant': {'content': narrator_text}}
    reply_hash = hashlib.sha1(narrator_text.encode('utf-8')).hexdigest()

    calls = {'n': 0}

    def flaky_load(session_id, turn):
        # 第 1 次调用来自 _current_reply_hash（校验原文），之后模拟读取失败
        calls['n'] += 1
        if calls['n'] >= 2:
            raise RuntimeError('history read failed')
        return pair

    monkeypatch.setattr('simple_memory.load_history_turn_pair', flaky_load)
    monkeypatch.setattr('simple_memory.generate_turn_summary', lambda sid_, turn, arbiter_result=None: {
        'turn': 1,
        'turn_id': 'turn-0001',
        'reply_hash': reply_hash,
        'status': 'ok',
        'summary': '主角在窗边偷听。',
        'state_after': {'time': '夜', 'location': '客栈', 'onstage': [],
                        'goal': '', 'risks': [], 'items': [], 'secrets': []},
        '_records_extraction': {'facts': [], 'told': [], 'corrections': [], 'retracted': []},
        '_summary_diag': {'finish_reason': 'stop', 'max_output_tokens': 4000,
                          'input_tokens': 10, 'output_tokens': 10,
                          'reasoning_tokens': None, 'reasoning_chars': None,
                          'output_chars': 10},
    })

    captured: list[dict] = []

    def fake_ingest(*args, **kwargs):
        captured.append(dict(kwargs))
        return {}

    monkeypatch.setattr('simple_memory.ingest_turn_extraction', fake_ingest)
    sm.upsert_turn_summary(sid, {
        'turn': 1, 'turn_id': 'turn-0001', 'reply_hash': reply_hash, 'status': 'pending',
    })
    t_rec = sm._find_turn_record(sid, 1)

    caplog.set_level(logging.WARNING, logger='threadloom.simple_memory')
    sm._process_turn_summary(sid, t_rec, None)

    assert len(captured) == 1
    assert captured[0]['narrator_reply'] == ''
    warns = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any('Failed to load narrator reply for turn 1' in m for m in warns)
