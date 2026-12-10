"""Model usage and failure-type ledger (JSONL). Counts only; never prompts, outputs, keys or provider error text.

Written only for an actual model invocation (a provider was constructed and invoked).
Blocked calls (no key, unconfirmed free account, paid mode) make no API call and are
reported by the caller, not here. Path: CREWUS_USAGE_LOG or artifacts/model-usage.jsonl.
"""
from __future__ import annotations
import json
import os
import re
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_LOCK = threading.Lock()
# Shapes of common provider secrets. Used to refuse writing anything that looks like one.
SECRET_PATTERNS = (re.compile(r'gsk_[A-Za-z0-9]{20,}'), re.compile(r'AIza[0-9A-Za-z_\-]{30,}'),
                   re.compile(r'sk-[A-Za-z0-9_\-]{20,}'), re.compile(r'lsv2_[A-Za-z0-9_]{20,}'))


def contains_secret(text: str) -> bool:
    return any(p.search(text) for p in SECRET_PATTERNS)


def failure_type(result: dict) -> str:
    errors = result.get('validation_errors') or []
    if result.get('quota_exhausted'):
        return 'quota_exhausted'
    if any(str(e).startswith(('model_execution_failed', 'native_retry_failed', 'model_setup_failed', 'repair_execution_failed')) for e in errors):
        return 'execution_error'
    if 'structured_response_missing' in errors:
        return 'structured_output_missing'
    if errors:
        return 'integrity_validation_failed'
    return 'none'


def record_usage(result: dict, *, label: str | None = None, path: str | os.PathLike | None = None) -> dict | None:
    attempts = result.get('model_attempts') or []
    if not attempts:  # provider never invoked: nothing was sent, nothing to meter
        return None
    usage = result.get('usage') or {}
    row = {'ts': round(time.time(), 3), 'mode': result.get('mode'), 'model': result.get('model'),
           'remote': result.get('mode') in ('gemini', 'groq'), 'label': (label or '')[:80],
           'prompt_version': result.get('prompt_version'), 'context_hash': result.get('context_hash'),
           'model_requests': len(attempts), 'input_tokens': usage.get('input_tokens', 0), 'output_tokens': usage.get('output_tokens', 0),
           'total_tokens': usage.get('total_tokens', 0), 'elapsed_seconds': result.get('elapsed_seconds'),
           'model_status': result.get('model_status'), 'failure_type': failure_type(result),
           'validation_errors': [str(e)[:80] for e in (result.get('validation_errors') or [])][:12],
           'api_cost_usd': 0.0}
    line = json.dumps(row, ensure_ascii=False)
    if contains_secret(line):
        raise RuntimeError('refusing to log a secret-shaped value')
    target = Path(path or os.getenv('CREWUS_USAGE_LOG') or ROOT / 'artifacts' / 'model-usage.jsonl')
    target.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, target.open('a', encoding='utf-8') as handle:
        handle.write(line + '\n')
    return row


def summarize(path: str | os.PathLike) -> dict:
    rows = [json.loads(l) for l in Path(path).read_text(encoding='utf-8').splitlines() if l.strip()] if Path(path).is_file() else []
    out = {}
    for row in rows:
        key = f"{row['mode']}:{row['model']}"
        s = out.setdefault(key, {'invocations': 0, 'model_requests': 0, 'input_tokens': 0, 'output_tokens': 0, 'failure_types': {}, 'api_cost_usd': 0.0})
        s['invocations'] += 1
        s['model_requests'] += row.get('model_requests', 0)
        s['input_tokens'] += row.get('input_tokens', 0)
        s['output_tokens'] += row.get('output_tokens', 0)
        s['failure_types'][row['failure_type']] = s['failure_types'].get(row['failure_type'], 0) + 1
    return out
