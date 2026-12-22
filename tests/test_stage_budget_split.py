#!/usr/bin/env python3
"""T2 单元测试：阶段记忆（超级总结 / 大总结）预算拆分。

超级总结上限 STAGE_SUPER_BUDGET=9000、大总结上限 STAGE_BIG_BUDGET=7500，
按整份取舍（从最新往前），不再按行截头。
"""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import narrator_input as ni
from narrator_input import build_narrator_input, STAGE_SUPER_BUDGET, STAGE_BIG_BUDGET

SEP = '\n\n---\n\n'


def _super_text(index: int, body_chars: int) -> str:
    """构造一份带五个 ## 段的超级/大总结文本，总长度约 body_chars。"""
    sections = ['## 剧情', '## 人物档案', '## 未解线索', '## 设定', '## 秘密与知情']
    per = max(1, (body_chars - 100) // len(sections))
    parts = []
    for i, sec in enumerate(sections):
        filler = f'S{index}-{i}-' + '甲' * max(0, per - 8)
        parts.append(f'{sec}\n{filler}')
    return '\n\n'.join(parts)


def _item(index: int, text: str, t_start: int = 1, t_end: int = 10) -> dict:
    return {'index': index, 'turn_start': t_start, 'turn_end': t_end, 'text': text}


def _base_context(mem_ctx: dict, *, total_prompt_chars=200000) -> dict:
    return {
        'runtime_rules': '规则',
        'character_core': {'name': '测试世界'},
        'active_preset': {'reply_rules': []},
        'memory_context': mem_ctx,
        'recent_history': [
            {'role': 'user', 'content': '第1轮：行动'},
            {'role': 'assistant', 'content': '第1轮：正文', 'completion_status': 'complete'},
        ],
        'recent_full_prose_turns': 1,
        'total_prompt_chars': total_prompt_chars,
        'scene_facts': {'location': '测试地', 'onstage_npcs': []},
    }


def _stage_block(system_prompt: str, header: str) -> str:
    """取出 system_prompt 中某块的正文（不含标题行）。"""
    for part in system_prompt.split('\n\n【'):
        if part.startswith(header.lstrip('【')) or part.lstrip('【').startswith(header.lstrip('【')):
            lines = part.split('\n', 1)
            return lines[1] if len(lines) > 1 else ''
    return ''


def test_super_two_items_under_budget_both_kept_verbatim():
    t1 = _super_text(1, 3000)
    t2 = _super_text(2, 5000)
    assert len(t1) + len(t2) + len(SEP) <= STAGE_SUPER_BUDGET
    mem_ctx = {
        'super_summary_block': t1 + SEP + t2,
        'big_summary_block': '',
        'turn_summary_block': '',
        'recall_memory_block': '',
        'state_block': '地点：测试地',
        'super_summary_items': [_item(1, t1, 1, 50), _item(2, t2, 51, 100)],
        'big_summary_items': [],
    }
    sys_prompt, _ = build_narrator_input(_base_context(mem_ctx), '继续')
    block = _stage_block(sys_prompt, '长期记忆·超级总结')
    assert block == t1 + SEP + t2
    for sec in ['## 剧情', '## 人物档案', '## 未解线索', '## 设定', '## 秘密与知情']:
        assert block.count(sec) == 2
    assert 'S1-' in block and 'S2-' in block


def test_super_three_items_over_budget_drops_oldest_whole(caplog):
    t1 = _super_text(1, 4000)
    t2 = _super_text(2, 4000)
    t3 = _super_text(3, 4000)
    mem_ctx = {
        'super_summary_block': SEP.join([t1, t2, t3]),
        'big_summary_block': '',
        'turn_summary_block': '',
        'recall_memory_block': '',
        'state_block': '地点：测试地',
        'super_summary_items': [_item(1, t1, 1, 50), _item(2, t2, 51, 100), _item(3, t3, 101, 150)],
        'big_summary_items': [],
    }
    with caplog.at_level(logging.INFO, logger='narrator_input'):
        sys_prompt, _ = build_narrator_input(_base_context(mem_ctx), '继续')
    block = _stage_block(sys_prompt, '长期记忆·超级总结')
    assert len(t2) + len(t3) + len(SEP) <= STAGE_SUPER_BUDGET
    assert len(t1) + len(t2) + len(t3) + 2 * len(SEP) > STAGE_SUPER_BUDGET
    assert block == t2 + SEP + t3
    assert 'S1-' not in block
    # 不出现任何半份
    for sec in ['## 剧情', '## 人物档案', '## 未解线索', '## 设定', '## 秘密与知情']:
        assert block.count(sec) == 2
    assert any('Stage budget: super kept=[2, 3] dropped=[1]' in r.getMessage() for r in caplog.records)


def test_big_three_items_10247_keeps_newest_two(caplog):
    lens = [3191, 3618, 3438]
    texts = []
    for i, n in enumerate(lens, start=11):
        header = f'### 大总结 B{i} (第{i * 10 - 9}-{i * 10}轮)'
        body = _super_text(i, n - len(header) - 1)
        texts.append(f'{header}\n{body}')
    total = sum(len(t) for t in texts) + 2 * len(SEP)
    assert 10000 < total < 10600, total
    mem_ctx = {
        'super_summary_block': '',
        'big_summary_block': SEP.join(texts),
        'turn_summary_block': '',
        'recall_memory_block': '',
        'state_block': '地点：测试地',
        'super_summary_items': [],
        'big_summary_items': [
            _item(11, texts[0], 101, 110),
            _item(12, texts[1], 111, 120),
            _item(13, texts[2], 121, 130),
        ],
    }
    with caplog.at_level(logging.INFO, logger='narrator_input'):
        sys_prompt, _ = build_narrator_input(_base_context(mem_ctx), '继续')
    block = _stage_block(sys_prompt, '阶段记忆·大总结')
    assert block == texts[1] + SEP + texts[2]
    assert lens[1] + lens[2] + len(SEP) <= STAGE_BIG_BUDGET
    assert texts[0] not in block
    assert block.count('### 大总结 B') == 2
    assert any('Stage budget: super kept=[] dropped=[] chars=0; big kept=[12, 13] dropped=[11]' in r.getMessage()
               for r in caplog.records)


def test_big_newest_item_alone_over_budget_kept_whole_with_warning(caplog):
    header = '### 大总结 B14 (第131-140轮)'
    body = _super_text(14, STAGE_BIG_BUDGET + 500)
    text = f'{header}\n{body}'
    assert len(text) > STAGE_BIG_BUDGET
    mem_ctx = {
        'super_summary_block': '',
        'big_summary_block': text,
        'turn_summary_block': '',
        'recall_memory_block': '',
        'state_block': '地点：测试地',
        'super_summary_items': [],
        'big_summary_items': [_item(14, text, 131, 140)],
    }
    with caplog.at_level(logging.WARNING, logger='narrator_input'):
        sys_prompt, _ = build_narrator_input(_base_context(mem_ctx), '继续')
    block = _stage_block(sys_prompt, '阶段记忆·大总结')
    assert block == text
    assert any(r.levelno == logging.WARNING and 'keeping it whole' in r.getMessage() for r in caplog.records)


def test_super_8950_plus_big_two_items_produces_non_empty_big_block():
    """回归 t101：超级总结占满旧 6000 合计上限时，大总结块被截成空串。"""
    sup = _super_text(2, 8950)
    assert 8800 < len(sup) <= STAGE_SUPER_BUDGET
    big1 = f"### 大总结 B12 (第111-120轮)\n{_super_text(12, 3618)}"
    big2 = f"### 大总结 B13 (第121-130轮)\n{_super_text(13, 3438)}"
    mem_ctx = {
        'super_summary_block': sup,
        'big_summary_block': SEP.join([big1, big2]),
        'turn_summary_block': '',
        'recall_memory_block': '',
        'state_block': '地点：测试地',
        'super_summary_items': [_item(2, sup, 51, 100)],
        'big_summary_items': [_item(12, big1, 111, 120), _item(13, big2, 121, 130)],
    }
    sys_prompt, _ = build_narrator_input(_base_context(mem_ctx), '继续')
    assert '【阶段记忆·大总结】' in sys_prompt
    block = _stage_block(sys_prompt, '阶段记忆·大总结')
    assert block.strip()
    assert block == SEP.join([big1, big2])
    assert _stage_block(sys_prompt, '长期记忆·超级总结') == sup


def test_legacy_mem_ctx_without_items_keeps_old_6000_logic():
    """没有 items 键（旧调用 / 测试替身）时，保持原 6000 合计逻辑，逐字不变。"""
    super_block = '\n'.join(f'超级总结第{i}行' + '文' * 40 for i in range(1, 120))  # > 6000
    big_block = '\n'.join(f'大总结第{i}行' + '字' * 40 for i in range(1, 60))
    mem_ctx = {
        'super_summary_block': super_block,
        'big_summary_block': big_block,
        'turn_summary_block': '第1轮：小结',
        'recall_memory_block': '',
        'state_block': '地点：测试地',
    }
    sys_prompt, _ = build_narrator_input(_base_context(mem_ctx), '继续')

    # 复刻改前逻辑，逐字对比
    sb, bb = super_block.strip(), big_block.strip()
    stage_budget = 6000
    if len(sb) + len(bb) > stage_budget:
        avail_big = max(0, stage_budget - len(sb))
        if len(bb) > avail_big:
            lines = bb.splitlines()
            while lines and len('\n'.join(lines)) > avail_big:
                lines.pop(0)
            bb = '\n'.join(lines)
        if len(sb) > stage_budget:
            lines = sb.splitlines()
            while lines and len('\n'.join(lines)) > stage_budget:
                lines.pop(0)
            sb = '\n'.join(lines)
    assert _stage_block(sys_prompt, '长期记忆·超级总结') == sb
    assert _stage_block(sys_prompt, '阶段记忆·大总结') == bb


def test_total_budget_none_keeps_stage_blocks_unlimited():
    sup = _super_text(2, 12000)
    big1 = f"### 大总结 B99 (第981-990轮)\n{_super_text(99, 9000)}"
    big2 = f"### 大总结 B100 (第991-1000轮)\n{_super_text(100, 9000)}"
    mem_ctx = {
        'super_summary_block': sup,
        'big_summary_block': SEP.join([big1, big2]),
        'turn_summary_block': '',
        'recall_memory_block': '',
        'state_block': '地点：测试地',
        'super_summary_items': [_item(2, sup, 51, 100)],
        'big_summary_items': [_item(99, big1, 981, 990), _item(100, big2, 991, 1000)],
    }
    ctx = _base_context(mem_ctx)
    ctx['total_prompt_chars'] = None
    sys_prompt, _ = build_narrator_input(ctx, '继续')
    assert _stage_block(sys_prompt, '长期记忆·超级总结') == sup
    assert _stage_block(sys_prompt, '阶段记忆·大总结') == SEP.join([big1, big2])
