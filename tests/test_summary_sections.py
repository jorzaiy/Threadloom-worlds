#!/usr/bin/env python3
"""R4-a 验收：大/超级总结缺段检测（纯函数，无行为变更）。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import simple_memory as sm

FIVE = ('## 剧情\n甲。\n\n## 人物档案\n★ 陆小环：主角。\n\n## 未解线索\n无\n\n'
        '## 设定\n无\n\n## 秘密与知情\n无')


def test_a1_constant_matches_prompts():
    assert sm.BIG_SUPER_REQUIRED_SECTIONS == ('剧情', '人物档案', '未解线索', '设定', '秘密与知情')


def test_a2_all_five_present():
    assert sm._missing_summary_sections(FIVE) == []


def test_a3_v12_big5_only_two_sections():
    content = '## 剧情\n补叙。\n\n## 人物档案\n★ 陆小环：主角。\n'
    assert sm._missing_summary_sections(content) == ['未解线索', '设定', '秘密与知情']


@pytest.mark.parametrize('content', ['', None, '   ', '\n\n'])
def test_a4_empty_content_missing_all(content):
    assert sm._missing_summary_sections(content) == list(sm.BIG_SUPER_REQUIRED_SECTIONS)


def test_a5_heading_level_three_not_counted():
    content = FIVE.replace('## 剧情', '### 剧情')
    assert sm._missing_summary_sections(content) == ['剧情']


def test_a6_heading_inside_sentence_not_counted():
    content = FIVE.replace('## 设定', '设定说明：上文提到 ## 设定 的写法') + '\n'
    # '## 设定' 只出现在句中，行首不是二级标题
    assert sm._missing_summary_sections(content) == ['设定']


@pytest.mark.parametrize('content', [
    '  ## 剧情  \n## 人物档案\n## 未解线索\n## 设定\n## 秘密与知情',
    '\t## 剧情\t\n## 人物档案\n## 未解线索\n## 设定\n## 秘密与知情',
    '##剧情\n##人物档案\n##未解线索\n##设定\n##秘密与知情',
])
def test_a7_trailing_and_leading_spaces_tolerated(content):
    assert sm._missing_summary_sections(content) == []


def test_a8_order_follows_constant():
    content = '## 设定\n## 剧情\n'
    assert sm._missing_summary_sections(content) == ['人物档案', '未解线索', '秘密与知情']
