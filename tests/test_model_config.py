#!/usr/bin/env python3
"""P1: summarizer 输出上限默认 8000（下限 8000，override 仍优先）。"""
import importlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

model_config = importlib.import_module('model_config')

SITE = {
    'baseUrl': 'https://example.test/v1',
    'apiKey': 'test-key',
    'api': 'openai-completions',
    'models': [{'id': 'test-model', 'name': 'test-model', 'api': 'openai-completions', 'input': ['text']}],
}


@pytest.fixture()
def runtime_env(monkeypatch, tmp_path):
    """把 model_config 的三处 IO 全部指向 tmp，避开真实配置。"""
    def fake_site_store():
        return {'site': dict(SITE)}

    def fake_user_store():
        return {
            'version': 1,
            'active_preset': 'world-sim-drama',
            'narrator': {'model': 'test-model'},
            'summarizer': {'model': 'test-model'},
            'state_keeper': {'model': 'test-model'},
        }

    def fake_global_store():
        path = tmp_path / 'runtime.json'
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}

    monkeypatch.setattr(model_config, 'load_site_store', fake_site_store)
    monkeypatch.setattr(model_config, 'load_user_model_store', fake_user_store)
    monkeypatch.setattr(model_config, '_global_runtime_store', fake_global_store)
    monkeypatch.delenv('THREADLOOM_OVERRIDE_SUMMARIZER_MAX_TOKENS', raising=False)

    def set_runtime(payload: dict) -> None:
        (tmp_path / 'runtime.json').write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')

    return set_runtime


def _summarizer_max_tokens() -> int:
    return model_config.resolve_provider_model('summarizer')['max_output_tokens']


def test_p1a_summarizer_defaults_to_8000_without_section(runtime_env):
    """a. runtime.json 无 summarizer 段 → 8000。"""
    runtime_env({})
    assert _summarizer_max_tokens() == 8000


def test_p1b_summarizer_lower_bound_8000(runtime_env):
    """b. runtime.json 写 4000 → 8000（下限生效）。"""
    runtime_env({'model_defaults': {'summarizer': {'max_output_tokens': 4000}}})
    assert _summarizer_max_tokens() == 8000


def test_p1c_summarizer_accepts_larger_value(runtime_env):
    """c. runtime.json 写 12000 → 12000。"""
    runtime_env({'model_defaults': {'summarizer': {'max_output_tokens': 12000}}})
    assert _summarizer_max_tokens() == 12000


def test_p1d_override_still_wins(runtime_env, monkeypatch):
    """d. THREADLOOM_OVERRIDE_SUMMARIZER_MAX_TOKENS=6000 → 6000。"""
    runtime_env({})
    monkeypatch.setenv('THREADLOOM_OVERRIDE_SUMMARIZER_MAX_TOKENS', '6000')
    assert _summarizer_max_tokens() == 6000


def test_p1e_state_keeper_inherits_summarizer_value(runtime_env):
    """e. state_keeper 继承 summarizer 的 8000；实际值以 resolve_provider_model 为准。"""
    runtime_env({})
    cfg = model_config.load_runtime_config()
    assert cfg['models']['state_keeper']['max_output_tokens'] == 8000
    # state_keeper 自己在 resolve 阶段另有 STATE_KEEPER_MIN_OUTPUT_TOKENS 下限
    resolved = model_config.resolve_provider_model('state_keeper')['max_output_tokens']
    assert resolved == max(8000, model_config.STATE_KEEPER_MIN_OUTPUT_TOKENS)
