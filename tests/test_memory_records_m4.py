#!/usr/bin/env python3
"""M4 单元测试：turn-trace injection_trace 持久化、/api/memory/injection、pin/flag 接口与鉴权。"""
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import memory_records as mr
from runtime_store import load_injection_trace, load_turn_trace, save_meta, save_turn_trace, session_paths
from server import Handler


def _patch_env(monkeypatch, tmp_path):
    def _fake_resolve(sid, create=False):
        d = tmp_path / sid
        if create:
            d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr('memory_records.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('simple_memory.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('runtime_store.resolve_session_dir', _fake_resolve)
    monkeypatch.setattr('memory_records.load_runtime_config', lambda: {'memory': {'records_enabled': True}})
    monkeypatch.setattr('runtime_store.trace_runtime_settings', lambda: {'enabled': False, 'keep_last_turns': 40})


class _TestHandler(Handler):
    def __init__(self, sid, *, token='valid-token'):
        self.headers = {'Authorization': f'Bearer {token}'} if token else {}
        self.client_address = ('127.0.0.1', 8000)
        self.status = None
        self.data = None
        self._sid = sid

    def _resolve_scoped_session(self, raw, allow_missing=False):
        return raw or self._sid

    def _send(self, status, payload):
        self.status = status
        self.data = payload
        return payload


def test_turn_trace_persists_injection_trace_and_get_api(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm4_trace'
    save_meta(sid, {'last_turn_id': 2})

    trace_items = [
        {'id': 'rec_1', 'kind': 'record', 'owner': '主角', 'content': '古井有符文', 'block': '【召回记忆】', 'score': 0.9, 'reasons': ['车道:lexical#1'], 'injected': True, 'drop_reason': ''},
        *[
            {'id': f'rec_drop_{i}', 'kind': 'record', 'owner': '林大夫', 'content': f'候选{i}', 'block': '【召回记忆】', 'score': 0.1 * i, 'reasons': [], 'injected': False, 'drop_reason': 'quota'}
            for i in range(1, 13)
        ],
    ]
    save_turn_trace(sid, 'turn-0002', {'turn_id': 'turn-0002', 'injection_trace': trace_items, 'skipped_counts': {'not_known': 7}})

    # trace.enabled=False 时不得写 turn-0002.json，而应另存 injection-0002.json
    assert load_turn_trace(sid, 'turn-0002') == {}
    assert (session_paths(sid)['trace_dir'] / 'injection-0002.json').exists()
    loaded = load_injection_trace(sid, 'turn-0002')
    assert len(loaded['injection_trace']) == 13
    assert loaded['skipped_counts']['not_known'] == 7

    h = _TestHandler(sid)
    h._get_memory_injection(None, {'session_id': [sid]})
    assert h.status == 200
    assert h.data['turn_id'] == 'turn-0002'
    assert len(h.data['injected']) == 1
    assert len(h.data['near_misses']) == 10
    assert h.data['near_misses'][0]['id'] == 'rec_drop_12'
    assert h.data['skipped_counts']['not_known'] == 7


def test_pin_and_flag_apis_and_auth_check(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm4_pin_flag'

    mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['林大夫']},
        parsed={'facts': [{'content': '药铺柜台下有暗格', 'about': ['药铺', '暗格']}]},
        reply_hash='h1',
        baseline_facts=[],
    )
    recs = mr.load_records(sid)
    pc_rec = next(r for r in recs if r['owner'] == '主角')

    h = _TestHandler(sid)
    # 1. 置顶（带仅相关人物在场时）
    h._post_memory_record_pin(None, {
        'session_id': sid,
        'record_id': pc_rec['id'],
        'pinned': True,
        'pin_when_present': True,
    })
    assert h.status == 200
    assert h.data['record']['pinned'] is True
    assert h.data['record']['pin_when_present'] is True

    # 2. 标错并附一句更正 -> 生成 player_correction 事实
    h._post_memory_record_flag(None, {
        'session_id': sid,
        'record_id': pc_rec['id'],
        'flagged_wrong': True,
        'correction': '暗格其实在后院柴房里',
    })
    assert h.status == 200
    assert h.data['record']['flagged_wrong'] is True
    assert h.data['correction_fact']['authority'] == 'player_correction'
    assert h.data['correction_fact']['content'] == '暗格其实在后院柴房里'

    # 3. 非 bool 参数返回 400，未知 record_id 返回 404
    h._post_memory_record_pin(None, {'session_id': sid, 'record_id': pc_rec['id'], 'pinned': 'false'})
    assert h.status == 400
    h._post_memory_record_pin(None, {'session_id': sid, 'record_id': pc_rec['id'], 'pinned': True, 'pin_when_present': 1})
    assert h.status == 400
    h._post_memory_record_flag(None, {'session_id': sid, 'record_id': pc_rec['id'], 'flagged_wrong': 'true'})
    assert h.status == 400

    h._post_memory_record_pin(None, {'session_id': sid, 'record_id': 'rec_missing', 'pinned': True})
    assert h.status == 404

    # 4. 验证路由表已注册且走现有 Bearer 鉴权（multi-user 开启且无 token 时返回 401）
    assert '/api/memory/injection' in Handler._GET_ROUTES
    assert '/api/memory/record/pin' in Handler._POST_ROUTES
    assert '/api/memory/record/flag' in Handler._POST_ROUTES

    monkeypatch.setattr(
        'server.begin_request_user_context',
        lambda path, method, headers: (None, None, bool(headers.get('Authorization'))),
    )

    class _RealAuthHandler(Handler):
        def __init__(self):
            self.headers = {}
            self.client_address = ('127.0.0.1', 8000)
            self.status = None
            self.data = None
        def _send(self, status, payload):
            self.status = status
            self.data = payload
            return payload

    unauth = _RealAuthHandler()
    unauth.path = f'/api/memory/injection?session_id={sid}'
    unauth.do_GET()
    assert unauth.status == 401


def test_injection_prune_rollback_numeric_sort_and_canonical_owner(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    monkeypatch.setattr('memory_records.protagonist_names', lambda: {'陆小环'})
    assert mr.canonical_owner('陆小环') == '主角'

    sid = 'm4_prune_rollback'
    monkeypatch.setattr('runtime_store.trace_runtime_settings', lambda: {'enabled': False, 'keep_last_turns': 3})
    for t in (1, 2, 9, 10):
        save_turn_trace(sid, f'turn-{t:04d}', {'turn_id': f'turn-{t:04d}', 'injection_trace': [{'id': f'r{t}', 'injected': True}]})

    tdir = session_paths(sid)['trace_dir']
    # keep_last_turns=3 时，按数字排序应保留 2, 9, 10，淘汰 1
    remaining = sorted(p.name for p in tdir.glob('injection-*.json'))
    assert remaining == ['injection-0002.json', 'injection-0009.json', 'injection-0010.json']

    # 不传 turn 时，按数字后缀取最新（turn-0010，而非字典序的 injection-0009）
    h = _TestHandler(sid)
    h._get_memory_injection(None, {'session_id': [sid]})
    assert h.status == 200
    assert h.data['turn_id'] == 'turn-0010'

    # 回滚第 9 轮时应删除 injection-0009.json 与 injection-0010.json
    from regenerate_turn import _rollback_derived_artifacts
    _rollback_derived_artifacts(sid, 'turn-0009', {'pre_turn': {'state': {}}})
    assert sorted(p.name for p in tdir.glob('injection-*.json')) == ['injection-0002.json']


def test_injection_near_misses_excludes_inactive_offstage_flagged(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm4_near_miss_filter'
    save_meta(sid, {'last_turn_id': 1})
    trace_items = [
        {'id': 'r_inact', 'kind': 'record', 'content': '停用', 'score': 0.9, 'injected': False, 'drop_reason': 'inactive'},
        {'id': 'r_off', 'kind': 'record', 'content': '不在场', 'score': 0.8, 'injected': False, 'drop_reason': 'offstage'},
        {'id': 'r_flag', 'kind': 'record', 'content': '标错', 'score': 0.7, 'injected': False, 'drop_reason': 'flagged_wrong'},
        {'id': 'r_quota', 'kind': 'record', 'content': '配额', 'score': 0.4, 'injected': False, 'drop_reason': 'quota'},
        {'id': 'r_qpin', 'kind': 'record', 'content': '置顶配额', 'score': 0.3, 'injected': False, 'drop_reason': 'quota_pinned'},
        {'id': 'r_qtot', 'kind': 'record', 'content': '总预算', 'score': 0.2, 'injected': False, 'drop_reason': 'quota_total_budget'},
        {'id': 'r_dedup', 'kind': 'record', 'content': '去重', 'score': 0.1, 'injected': False, 'drop_reason': 'dedup'},
    ]
    save_turn_trace(sid, 'turn-0001', {'turn_id': 'turn-0001', 'injection_trace': trace_items})

    h = _TestHandler(sid)
    h._get_memory_injection(None, {'session_id': [sid], 'turn': ['1']})
    assert h.status == 200
    assert [it['id'] for it in h.data['near_misses']] == ['r_quota', 'r_qpin', 'r_qtot', 'r_dedup']


def test_trace_records_full_untruncated_recall_block(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    monkeypatch.setattr('runtime_store.trace_runtime_settings', lambda: {'enabled': True, 'keep_last_turns': 40})
    sid = 'm4_full_recall_trace'
    from runtime_store import load_turn_trace, save_turn_trace
    from narrator_input import build_narrator_input, extract_recall_block
    from handler_message import _redact_trace_prompt, _trim_trace_text

    long_lines = [f'- （亲眼所见，确信）线索条目{i:03d}：' + ('甲乙丙丁戊己庚辛' * 8) for i in range(60)]
    recall_body = '以下按人物与来源标注记忆可信度：\n[主角的记忆]\n' + '\n'.join(long_lines)
    assert len(recall_body) > 4500

    ctx = {
        'active_preset': {'name': 'world-sim-drama'},
        'character_card': {'name': '碎影江湖', 'summary': '江湖背景'},
        'scene_facts': {'location': '明德堂', 'time': '子时', 'onstage_npcs': ['老掌柜']},
        'memory_context': {
            'recall_memory_block': recall_body,
        },
        'recent_history': [],
    }
    sys_prompt, _ = build_narrator_input(ctx, '我推开后门', arbiter_result={}, world_check_block='')
    expected_block = '【召回记忆】\n' + recall_body
    assert expected_block in sys_prompt

    extracted = extract_recall_block(sys_prompt)
    assert extracted == expected_block
    assert len(extracted) > 4500

    # 即使 system_prompt 在 trace 中被截断到 ~4015 字，recalled_memories_text 仍完整保存
    trace_payload = {
        'turn_id': 'turn-0001',
        'runtime': {
            'narrator': {
                'system_prompt': _trim_trace_text(_redact_trace_prompt(sys_prompt)),
                'recalled_memories_text': extracted,
            }
        },
    }
    save_turn_trace(sid, 'turn-0001', trace_payload)
    loaded = load_turn_trace(sid, 'turn-0001')
    assert len(loaded['runtime']['narrator']['system_prompt']) <= 4020
    assert loaded['runtime']['narrator']['recalled_memories_text'] == expected_block
