#!/usr/bin/env python3
"""Recall benchmark — is fact-log `retrieve()` actually better than the lexical
baseline it replaces, on real sessions?

Scores hand-labelled queries (`tests/fixtures/recall_bench.jsonl`: query -> the
turns whose facts *should* come back) against two rankers:

    baseline    |query bigrams ∩ fact bigrams|, recency as tie-break — the scoring
                core of selector.py, which is what long-tail recall used before
    retrieve()  BM25 + entity link + near window, fused by RRF

Three deliberate properties of the label set:

- it is split into **verbatim** and **paraphrase**. Queries written by lifting rare
  words out of the gold text measure the baseline's best case; the actual complaint
  ("同义换个说法就漏召") only shows up on paraphrases, so a single blended number
  hides the thing worth knowing.
- it spans **several saves**, and every save is also scored on its own. Lane weights
  fitted to one session can be a loss on the next, and a pooled average is exactly
  where that would hide. The saves differ in shape on purpose: 93 facts / 5 entities,
  283 facts of which 218 are `knows` rows, 137 facts / 38 entities with a block of
  20 identical seed observations — old saves carry that kind of duplicate mass, and
  production retrieval runs on them.
- baseline ranks are computed over the facts it can actually score. Where overlap is
  zero the baseline still "returns" the gold fact eventually — that is its recency
  tie-break landing on it by accident, not recall, so `--strict-baseline` (default)
  reports those as a miss rather than crediting a rank.

Usage:
    python3 scripts/recall_bench.py [--bench PATH] [--data-root DIR] [--gate] [--lenient-baseline]

`runtime-data/` is gitignored, so a git worktree has no sessions of its own — point
`--data-root` (or `$THREADLOOM_DATA_ROOT`) at the checkout that actually holds them.

`--gate` exits non-zero unless retrieve() beats the baseline on overall MRR without
regressing recall@8, overall or on any single save — the promotion condition for
THREADLOOM_RETRIEVE_V2 (see doc/ROADMAP.md P1). A per-save MRR dip is printed but
does not gate: on ~20 queries it moves with a couple of them, while recall@8 is the
capability floor ("can this be found at all") and should never drop.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'backend'))

from backend.fact_log import FactLog                         # noqa: E402
from backend.fact_retrieval import _display_text, retrieve as _fr_retrieve  # noqa: E402
from backend.selector import _topic_tokens                    # noqa: E402


class _SimpleResolver:
    def __init__(self, entities: dict):
        self.entities = entities

    def canon_eid(self, eid):
        return eid


class _V3SummaryLog:
    """Adapter allowing recall_bench to score V3 sessions stored as turn_summaries.jsonl."""
    def __init__(self, memory_dir: Path):
        self.facts = []
        entities = {}
        ts_path = memory_dir / 'turn_summaries.jsonl'
        idx = 0
        for line in ts_path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            turn = int(d.get('turn', 0) or 0)
            summary = str(d.get('summary', '') or '').strip()
            if not summary:
                continue
            state = d.get('state_after') or {}
            onstage = [str(x).strip() for x in (state.get('onstage') or []) if str(x).strip()]
            for name in onstage:
                if name not in entities:
                    entities[name] = {'canonical': name, 'kind': 'npc', 'aliases': []}
            idx += 1
            self.facts.append({
                'id': idx,
                'turn': turn,
                'predicate': 'observation',
                'text': summary,
                'subject': '',
                'entities': onstage,
            })
        self.resolver = _SimpleResolver(entities)

    def retrieve(self, query: str, *, limit: int = 8) -> list[dict]:
        return _fr_retrieve(self.facts, self.resolver.entities, query=query, limit=limit)


def _label_resolver(log: FactLog):
    def label_of(eid):
        if not eid:
            return ''
        ent = log.resolver.entities.get(log.resolver.canon_eid(eid))
        return getattr(ent, 'canonical', '') or str(eid)
    return label_of

DEFAULT_BENCH = ROOT / 'tests/fixtures/recall_bench.jsonl'
SUBJECTIVE_BENCH = ROOT / 'tests/fixtures/subjective_recall_bench.json'
SESSIONS_GLOB = 'runtime-data/*/characters/*/sessions'
KS = (1, 3, 8)


def find_session(session_id: str, data_root: Path) -> Path | None:
    for sessions_dir in data_root.glob(SESSIONS_GLOB):
        candidate = sessions_dir / session_id
        if (candidate / 'memory' / 'facts.jsonl').exists() or (candidate / 'memory' / 'turn_summaries.jsonl').exists():
            return candidate
    return None


def baseline_ranks(log: FactLog, query: str, gold: set, *, strict: bool) -> int | None:
    """Rank of the first gold fact under bigram set overlap.

    Scored over the *same* candidate pool retrieve() sees, rendered the same way.
    Restricting the baseline to `observation` facts (its historical pool, since the
    selector only ever searched event summaries) would hand it a cleaner field with
    fewer distractors and measure the pool, not the scoring function.
    """
    tokens = _topic_tokens(query)
    label_of = _label_resolver(log)
    scored = []
    for fact in log.facts:
        text = _display_text(fact, label_of)
        overlap = len(tokens & _topic_tokens(text))
        if strict and overlap == 0:
            continue
        scored.append((overlap, int(fact.get('turn', 0) or 0)))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    for rank, (_, turn) in enumerate(scored, start=1):
        if turn in gold:
            return rank
    return None


def retrieve_rank(log: FactLog, query: str, gold: set) -> int | None:
    for rank, hit in enumerate(log.retrieve(query, limit=len(log.facts)), start=1):
        if int(hit.get('turn', 0) or 0) in gold:
            return rank
    return None


def summarise(ranks: list) -> dict:
    n = len(ranks) or 1
    out = {f'recall@{k}': sum(1 for r in ranks if r and r <= k) / n for k in KS}
    out['MRR'] = sum(1 / r for r in ranks if r) / n
    out['misses'] = sum(1 for r in ranks if not r)
    return out


def fmt(label: str, stats: dict) -> str:
    cells = '  '.join(f'{k} {stats[k]:.2f}' for k in (f'recall@{k}' for k in KS))
    return f'  {label:<24} {cells}  MRR {stats["MRR"]:.3f}  misses {stats["misses"]}'


def run_subjective_bench(bench_path: Path = SUBJECTIVE_BENCH) -> int:
    import tempfile
    import backend.memory_records as mr

    data = json.loads(bench_path.read_text(encoding='utf-8'))
    sid = data.get('session_id', 'bench_subjective_01')
    queries = data.get('queries', [])

    orig_resolve = mr.resolve_session_dir
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        mr.resolve_session_dir = lambda s, create=False: (tmp_root / s)
        try:
            mr.save_records_store(sid, {'version': 1, 'items': data.get('records', []), 'migrated_secrets': True, 'notices': []})
            mr.save_world_facts_store(sid, {'version': 1, 'items': data.get('world_facts', [])})

            pos_ranks = []
            neg_violations = 0
            neg_total = 0
            print(f'\n### subjective memory bench ({len(queries)} queries)')
            for q in queries:
                res = mr.recall_memory_for_turn(
                    sid,
                    query=q['query'],
                    state={'onstage': q.get('onstage', []), 'location': q.get('location', '')},
                    current_turn=16,
                    max_chars=4000,
                    baseline_facts=[],
                )
                injected_ids = [it['id'] for it in res['injected_items']]
                gold = set(q.get('gold_ids', []))
                forbidden = set(q.get('forbidden_ids', []))
                if gold:
                    rank = next((i for i, rid in enumerate(injected_ids, start=1) if rid in gold), None)
                    pos_ranks.append(rank)
                    mark = str(rank) if rank else '·'
                    print(f'  [{q["kind"]:<16}] rank {mark:>2}  {q["query"]}')
                if forbidden:
                    neg_total += 1
                    leaked = forbidden & set(injected_ids)
                    if leaked:
                        neg_violations += 1
                    print(f'  [{q["kind"]:<16}] {"LEAK" if leaked else "OK  "}  {q["query"]}')

            stats = summarise(pos_ranks)
            print(fmt('subjective recall', stats))
            print(f'  negative isolation       {neg_total - neg_violations}/{neg_total} clean (leaks={neg_violations})')
        finally:
            mr.resolve_session_dir = orig_resolve
    return 0 if (stats['misses'] == 0 and neg_violations == 0) else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--bench', default=str(DEFAULT_BENCH))
    parser.add_argument('--data-root', default=os.environ.get('THREADLOOM_DATA_ROOT', str(ROOT)),
                        help='checkout holding runtime-data/ (gitignored, so a worktree has none)')
    parser.add_argument('--gate', action='store_true')
    parser.add_argument('--lenient-baseline', action='store_true',
                        help='credit the baseline for zero-overlap facts its recency tie-break happens to surface')
    parser.add_argument('--subjective', action='store_true',
                        help='run subjective memory bench (tests/fixtures/subjective_recall_bench.json)')
    args = parser.parse_args()
    if args.subjective:
        return run_subjective_bench()
    data_root = Path(args.data_root)

    rows = [json.loads(line) for line in Path(args.bench).read_text(encoding='utf-8').splitlines() if line.strip()]
    skipped_missing = sum(1 for r in rows if r.get('status') == 'missing_session')
    if skipped_missing:
        print(f'skipped {skipped_missing} missing_session row(s) retained in {Path(args.bench).name}')
    logs: dict[str, FactLog | _V3SummaryLog | None] = {}
    results = []
    for row in rows:
        if row.get('status') == 'missing_session':
            continue
        session_id = row['session']
        if session_id not in logs:
            session_dir = find_session(session_id, data_root)
            if session_dir is None:
                print(f'!! session not on disk under {data_root}, skipping its rows: {session_id}')
                logs[session_id] = None
            elif (session_dir / 'memory' / 'facts.jsonl').exists():
                logs[session_id] = FactLog.load(session_dir / 'memory')
            else:
                logs[session_id] = _V3SummaryLog(session_dir / 'memory')
        log = logs[session_id]
        if log is None:
            continue
        gold = set(row['gold_turns'])
        results.append({
            'session': session_id,
            'kind': row.get('kind', 'unlabelled'),
            'query': row['query'],
            'base': baseline_ranks(log, row['query'], gold, strict=not args.lenient_baseline),
            'new': retrieve_rank(log, row['query'], gold),
        })
    if not results:
        print('no scorable rows — is the benchmark session present under runtime-data/?')
        return 1

    print(f'\n{len(results)} queries over {len({r for r in logs if logs[r]})} session(s)'
          f'   [baseline: {"lenient" if args.lenient_baseline else "strict"}]')
    for kind in ('verbatim', 'paraphrase'):
        subset = [r for r in results if r['kind'] == kind]
        if not subset:
            continue
        print(f'\n### {kind} ({len(subset)})')
        print(fmt('baseline (bigram)', summarise([r['base'] for r in subset])))
        print(fmt('retrieve() RRF', summarise([r['new'] for r in subset])))
    overall_base = summarise([r['base'] for r in results])
    overall_new = summarise([r['new'] for r in results])

    # Per save, not just pooled: the whole reason the label set spans several
    # sessions is that a tuning win on one save can be a loss on the next, and a
    # pooled average is exactly where that hides.
    per_session = []
    for session_id in dict.fromkeys(r['session'] for r in results):
        subset = [r for r in results if r['session'] == session_id]
        per_session.append((session_id, len(subset),
                            summarise([r['base'] for r in subset]),
                            summarise([r['new'] for r in subset])))
    print(f'\n### per session ({len(per_session)})')
    for session_id, n, base, new in per_session:
        print(f'  {session_id}  ({n} queries)')
        print(fmt('  baseline (bigram)', base))
        print(fmt('  retrieve() RRF', new))

    print('\n### overall')
    print(fmt('baseline (bigram)', overall_base))
    print(fmt('retrieve() RRF', overall_new))

    print('\n### per query (rank of first gold fact; · = miss)')
    for r in sorted(results, key=lambda r: (r['session'], r['kind'])):
        base = r['base'] if r['base'] else '·'
        new = r['new'] if r['new'] else '·'
        flag = '  <-- worse' if (r['new'] or 999) > (r['base'] or 999) else ''
        print(f'  [{r["kind"][:4]}] base {str(base):>4} -> new {str(new):>4}   {r["query"]}{flag}')

    better_mrr = overall_new['MRR'] > overall_base['MRR']
    no_regression = overall_new['recall@8'] >= overall_base['recall@8']
    # recall@8 is "can this be found at all"; MRR is ranking quality and moves with
    # a couple of queries on a ~20-query save, so only the capability floor gates
    # per session — a per-session MRR dip is reported, not blocking.
    sunk = [sid for sid, _, base, new in per_session if new['recall@8'] < base['recall@8']]
    verdict = 'PASS' if (better_mrr and no_regression and not sunk) else 'FAIL'
    print(f'\nVERDICT {verdict} — MRR {overall_new["MRR"]:.3f} vs {overall_base["MRR"]:.3f}, '
          f'recall@8 {overall_new["recall@8"]:.2f} vs {overall_base["recall@8"]:.2f}')
    for sid, _, base, new in per_session:
        if new['MRR'] < base['MRR']:
            print(f'  note: MRR below baseline on {sid} '
                  f'({new["MRR"]:.3f} vs {base["MRR"]:.3f}) — advisory, not gating')
    if sunk:
        print(f'  recall@8 regressed on: {", ".join(sunk)}')
    if verdict == 'FAIL':
        print('  (promotion condition for THREADLOOM_RETRIEVE_V2 not met — keep injection off)')
    return 1 if (args.gate and verdict == 'FAIL') else 0


if __name__ == '__main__':
    raise SystemExit(main())
