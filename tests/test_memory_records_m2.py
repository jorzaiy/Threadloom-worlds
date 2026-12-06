#!/usr/bin/env python3
"""M2 单元测试：source_refs 回滚清理（单来源删除、多来源摘引用、置顶/标错被删留提示）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import memory_records as mr
import simple_memory as sm
from regenerate_turn import _rollback_derived_artifacts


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


def test_rollback_deletes_single_source_and_detaches_multi_source(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm2_rollback'

    # 第1轮写入 A（单来源 turn-0001）和 B（turn-0001 + turn-0002 多来源）
    mr.ingest_turn_extraction(
        sid, 1,
        state={'onstage': ['林大夫']},
        parsed={'facts': [
            {'content': '药铺门前挂着铜铃', 'about': ['药铺']},
            {'content': '林大夫每日卯时熬药', 'about': ['林大夫']},
        ]},
        reply_hash='h1',
        baseline_facts=[],
    )
    # 第2轮再次提及“林大夫每日卯时熬药”（多来源），并新增 C（单来源 turn-0002）
    mr.ingest_turn_extraction(
        sid, 2,
        state={'onstage': ['林大夫']},
        parsed={'facts': [
            {'content': '林大夫每日卯时熬药', 'about': ['林大夫']},
            {'content': '柜台底下放着一把生锈钥匙', 'about': ['钥匙']},
        ]},
        reply_hash='h2',
        baseline_facts=[],
    )

    assert len(mr.load_world_facts(sid)) == 3

    # 回滚第2轮
    sm.delete_turn_summaries_from(sid, 2)

    facts_after = {f['content']: f for f in mr.load_world_facts(sid)}
    assert '药铺门前挂着铜铃' in facts_after
    assert '林大夫每日卯时熬药' in facts_after
    assert '柜台底下放着一把生锈钥匙' not in facts_after
    # 多来源只摘掉 turn-0002
    assert [r['turn_id'] for r in facts_after['林大夫每日卯时熬药']['source_refs']] == ['turn-0001']

    recs_after = mr.load_records(sid)
    assert all('柜台底下放着一把生锈钥匙' != r['content'] for r in recs_after)
    multi_recs = [r for r in recs_after if r['content'] == '林大夫每日卯时熬药']
    assert len(multi_recs) == 2
    for r in multi_recs:
        assert [ref['turn_id'] for ref in r['source_refs']] == ['turn-0001']


def test_rollback_leaves_notice_when_pinned_or_flagged_record_deleted(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm2_pinned_notice'

    mr.ingest_turn_extraction(
        sid, 2,
        state={'onstage': ['林大夫']},
        parsed={'facts': [
            {'content': '暗室里有一面铜镜', 'about': ['暗室']},
            {'content': '桌上有假账本', 'about': ['账本']},
        ]},
        reply_hash='h2',
        baseline_facts=[],
    )

    store = mr.load_records_store(sid)
    for rec in store['items']:
        if rec['owner'] == '主角' and rec['content'] == '暗室里有一面铜镜':
            rec['pinned'] = True
        if rec['owner'] == '主角' and rec['content'] == '桌上有假账本':
            rec['flagged_wrong'] = True
    mr.save_records_store(sid, store)

    # 通过 regenerate_turn._rollback_derived_artifacts 触发回滚
    _rollback_derived_artifacts(sid, 'turn-0002', {'pre_turn': {'state': {'onstage': ['林大夫']}}})

    assert mr.load_records(sid) == []
    notices = mr.load_records_store(sid)['notices']
    assert len(notices) == 2
    assert all(n['type'] == 'pinned_or_flagged_deleted' for n in notices)
    messages = '\n'.join(n['message'] for n in notices)
    assert '暗室里有一面铜镜' in messages
    assert '桌上有假账本' in messages


def test_cleanup_records_for_turn_exact_only_and_regen_endpoint(tmp_path, monkeypatch):
    _patch_env(monkeypatch, tmp_path)
    sid = 'm2_exact_turn'

    for t, text in [(1, '第1轮事实'), (2, '第2轮事实'), (3, '第3轮事实')]:
        mr.ingest_turn_extraction(
            sid, t,
            state={'onstage': ['林大夫']},
            parsed={'facts': [{'content': text, 'about': ['药铺']}]},
            reply_hash=f'h{t}',
            baseline_facts=[],
        )

    # 只清理第 2 轮，第 1、3 轮必须完整保留
    mr.cleanup_records_for_turn(sid, 2)
    fact_contents = {f['content'] for f in mr.load_world_facts(sid)}
    assert fact_contents == {'第1轮事实', '第3轮事实'}

    # 再通过 /api/memory/turn-summary/regenerate 验证第 3 轮清理
    sm.upsert_turn_summary(sid, {'turn': 3, 'turn_id': 'turn-0003', 'status': 'ok', 'summary': 's3'})
    from server import Handler

    class _Dummy(Handler):
        def __init__(self):
            self.headers = {'Authorization': 'Bearer t'}
            self.client_address = ('127.0.0.1', 8000)
            self.status = None
            self.data = None
        def _resolve_scoped_session(self, raw, allow_missing=False):
            return raw or sid
        def _send(self, status, payload):
            self.status = status
            self.data = payload
            return payload

    monkeypatch.setattr('simple_memory.enqueue_after_turn', lambda *a, **kw: None)
    h = _Dummy()
    h._post_memory_turn_summary_regenerate(None, {'session_id': sid, 'turn': 3})
    assert h.status == 200
    assert {f['content'] for f in mr.load_world_facts(sid)} == {'第1轮事实'}
