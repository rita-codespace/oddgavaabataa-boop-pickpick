import json
import os
import pathlib
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_env(path=ROOT / ".env"):
    """.env 파일의 KEY=VALUE 를 환경변수로 읽는다 (이미 있는 값은 덮어쓰지 않음)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_config():
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def http_json(url, headers=None, body=None, timeout=30):
    """GET(body 없음) 또는 JSON POST 후 JSON 응답을 돌려준다."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    all_headers = {"Content-Type": "application/json"} if data else {}
    all_headers.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=all_headers,
                                 method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        hint = ""
        if e.code in (401, 403):
            hint = " → .env 의 키(Client ID/Secret 또는 API 키)가 맞는지, 앞뒤 공백이 없는지 확인하세요."
        raise RuntimeError(f"HTTP {e.code} {url.split('?')[0]} — {detail}{hint}") from None
