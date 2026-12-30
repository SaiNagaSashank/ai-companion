"""Reproducible Cognee self-hosted companion evaluation harness.

Checks the live API route inventory and authentication guards.

Usage:
    Set-Location backend
    ..\\.venv\\Scripts\\python.exe -m app.evaluation.run_eval
"""

import json
from datetime import datetime, timezone
from pathlib import Path
import time
import urllib.error
import urllib.request


BASE_URL = "http://127.0.0.1:8002"
REPORT_PATH = Path(__file__).resolve().parents[3] / "data" / "ops" / "eval_results.json"


def _http_get(path: str) -> tuple[int, dict]:
    req = urllib.request.Request(f"{BASE_URL}{path}", method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8") or "{}")


def _http_post_unauth(path: str, payload: dict) -> int:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as err:
        return err.code


def main() -> None:
    started = time.perf_counter()
    checks: list[dict] = []

    # 1. Health & configuration
    code, body = _http_get("/api/chat/status")
    checks.append({"check": "chat_status", "status_code": code, "passed": code == 200 and isinstance(body.get("llm_configured"), bool)})

    # 2. Auth guards on protected endpoints (must return 401 when unauthenticated)
    protected_get = [
        "/api/sources/provenance",
        "/api/conversations",
        "/api/documents",
        "/api/memory/overview",
    ]
    for path in protected_get:
        c, _ = _http_get(path)
        checks.append({"check": f"auth_guard GET {path}", "status_code": c, "passed": c == 401})

    protected_post = [
        ("/api/chat", {"message": "hi"}),
    ]
    for path, payload in protected_post:
        c = _http_post_unauth(path, payload)
        checks.append({"check": f"auth_guard POST {path}", "status_code": c, "passed": c == 401})

    # 3. OpenAPI route inventory
    code, spec = _http_get("/openapi.json")
    routes = sorted(spec.get("paths", {}).keys()) if code == 200 else []
    required = {"/api/chat", "/api/conversations", "/api/documents", "/api/sources/ingest-folder", "/api/memory/overview"}
    retired = ("/api/ops", "/api/health", "/api/datasets", "/api/graph")
    checks.append({
        "check": "openapi_routes_registered", "status_code": code,
        "passed": required.issubset(routes) and not any(route.startswith(retired) for route in routes),
        "route_count": len(routes),
    })

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    passed = sum(1 for c in checks if c["passed"])
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "base_url": BASE_URL,
        "elapsed_ms": elapsed_ms,
        "passed": passed,
        "total": len(checks),
        "checks": checks,
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"EVAL: {passed}/{len(checks)} checks passed in {elapsed_ms} ms -> {REPORT_PATH}")
    for c in checks:
        if not c["passed"]:
            print("  FAIL:", c)


if __name__ == "__main__":
    main()
