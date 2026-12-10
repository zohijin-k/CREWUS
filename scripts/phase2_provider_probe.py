"""Zero-token provider check: list model IDs the key can see and compare with the free allowlist.

Sends no prompt or team data (GET model list only). Never prints the key.
Usage: .venv/bin/python -m scripts.phase2_provider_probe --provider groq
Reads GROQ_API_KEY / GEMINI_API_KEY from the environment or the allowlisted .env reader.
"""
from __future__ import annotations
import argparse, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.decision import FREE_MODELS
from crewus.server import load_env

ENDPOINTS = {'groq': 'https://api.groq.com/openai/v1/models', 'gemini': 'https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000'}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--provider', choices=('groq', 'gemini'), required=True)
    p.add_argument('--out', default='artifacts/phase2-provider-probe')
    a = p.parse_args()
    load_env(Path('.env'))
    key = os.getenv('GROQ_API_KEY' if a.provider == 'groq' else 'GEMINI_API_KEY')
    record = {'provider': a.provider, 'checked_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'tokens_used': 0, 'api_cost_usd': 0,
              'free_confirmation_env': os.getenv('CREWUS_FREE_PROVIDER_CONFIRMED') == a.provider}
    if not key:
        record.update(status='blocked', reason='missing_free_api_credentials')
    else:
        import httpx
        headers = {'Authorization': f'Bearer {key}'} if a.provider == 'groq' else {'x-goog-api-key': key}
        try:
            r = httpx.get(ENDPOINTS[a.provider], headers=headers, timeout=20)
            record['http_status'] = r.status_code
            if r.status_code == 200:
                data = r.json()
                ids = sorted(m['id'] for m in data.get('data', [])) if a.provider == 'groq' else sorted(m['name'].removeprefix('models/') for m in data.get('models', []))
                record.update(status='ok', visible_model_count=len(ids),
                              allowlist={m: (m in ids) for m in sorted(FREE_MODELS[a.provider])})
            else:
                record.update(status='http_error')  # body not stored: may echo request details
        except Exception as exc:
            record.update(status='request_failed', error_type=type(exc).__name__)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    (out / f'{a.provider}.json').write_text(json.dumps(record, indent=2))
    print(json.dumps(record, indent=2))
    return 0 if record['status'] == 'ok' else 2


if __name__ == '__main__':
    raise SystemExit(main())
