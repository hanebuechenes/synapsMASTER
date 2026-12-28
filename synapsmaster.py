#!/usr/bin/env python3
"""synapsMASTER - Control panel for /opt synaps universe with synapsBrain SQLite telemetry."""

from __future__ import annotations

import argparse
import html
import json
import os
import socket
import sqlite3
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

OPT_ROOT = Path(os.environ.get("SYNAPS_OPT_ROOT", "/opt"))
BRAIN_DIR = Path(os.environ.get("SYNAPS_BRAIN_DIR", str(OPT_ROOT / "synapsBrain")))

MODULES: list[str] = [
    "synapsBINAURAL",
    "synapsBrain",
    "synapsDSP",
    "synapsMIX",
    "synapsNEURO",
    "synapsSAMPLE",
    "synapsTRACK",
]

ALLOWED_UNITS: dict[str, str] = {
    "synapsbrain-worker": "synapsbrain-worker.service",
    "synaps-sample-web": "synaps-sample-web.service",
    "synaps-binaural-admin": "synaps-binaural-admin.service",
    "synapsneuro-renderer": "synapsneuro-renderer.service",
}

PORT_CHECKS: list[dict[str, Any]] = [
    {"name": "synapsBINAURAL Admin", "host": "127.0.0.1", "port": 8096, "proto": "tcp"},
    {"name": "synapsNEURO Stream", "host": "127.0.0.1", "port": 8097, "proto": "tcp"},
    {"name": "synapsNEURO UDP", "host": "127.0.0.1", "port": 18765, "proto": "udp"},
]

HTML_TEMPLATE = """<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8" />
  <title>synapsMASTER // audio</title>
  <style>
    body { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: #0d1015; color: #e6edf3; margin: 2rem; }
    h1 { margin: 0 0 1rem; font-size: 1.35rem; letter-spacing: 0.08em; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 1rem; }
    .card { background: #151b23; border: 1px solid #26303d; border-radius: 8px; padding: 1rem; }
    .row { display: flex; justify-content: space-between; align-items: center; padding: 0.42rem 0; border-bottom: 1px solid #202833; gap: 0.5rem; }
    .row:last-child { border-bottom: none; }
    .ok { color: #3fb950; }
    .bad { color: #f85149; }
    .muted { color: #8b949e; font-size: 0.8rem; }
    button { background: #212a36; color: #e6edf3; border: 1px solid #384659; border-radius: 4px; padding: 0.25rem 0.6rem; cursor: pointer; }
    button:hover { background: #2d3a4b; }
    pre { background: #0a0d12; padding: 0.75rem; border-radius: 6px; overflow: auto; max-height: 280px; font-size: 0.8rem; }
  </style>
</head>
<body>
  <h1>synapsMASTER // /opt @ <span id="hostmeta">audio</span></h1>
  <div class="grid">
    <div class="card">
      <h2>systemd Units</h2>
      <div id="units">Lade...</div>
    </div>
    <div class="card">
      <h2>Sockets &amp; DB</h2>
      <div id="ports">Lade...</div>
      <div id="brain" style="margin-top:0.75rem;"></div>
    </div>
    <div class="card">
      <h2>/opt Modules</h2>
      <div id="modules">Lade...</div>
    </div>
  </div>
  <div class="card" style="margin-top: 1rem;">
    <h2>Live Log</h2>
    <pre id="logs"></pre>
  </div>
  <script>
    async function refresh() {
      const res = await fetch('/api/status');
      const data = await res.json();

      const unitsEl = document.getElementById('units');
      unitsEl.innerHTML = '';
      for (const [key, info] of Object.entries(data.units)) {
        const active = info.active === 'active';
        const div = document.createElement('div');
        div.className = 'row';
        div.innerHTML = `
          <span><strong>${key}</strong> <small class="${active ? 'ok' : 'bad'}">[${info.active}]</small></span>
          <span>
            <button onclick="action('${key}','restart')">restart</button>
            <button onclick="action('${key}','stop')">stop</button>
            <button onclick="loadLog('${info.unit}')">log</button>
          </span>`;
        unitsEl.appendChild(div);
      }

      const portsEl = document.getElementById('ports');
      portsEl.innerHTML = data.ports.map(p =>
        `<div class="row"><span>${p.name} (${p.proto.toUpperCase()} ${p.port})</span><span class="${p.reachable ? 'ok' : 'bad'}">${p.reachable ? 'UP' : 'CHECK'}</span></div>`
      ).join('');

      const b = data.brain;
      const tablesHtml = Object.entries(b.tables || {}).map(([t, c]) =>
        `<div class="row"><span class="muted">${t}</span><strong>${c}</strong></div>`
      ).join('') || '<div class="muted">Keine Tabellen erkannt</div>';
      const t = b.tables || {};
      const funnel = `
        <div class="row"><span class="muted">candidates → scored → loops</span><strong>${t.pattern_candidates ?? 0} → ${t.pattern_scores ?? 0} → ${t.loops ?? 0}</strong></div>
        <div class="row"><span class="muted">links / v2 / pinned</span><strong>${t.loop_links ?? 0} / ${t.loop_links_v2 ?? 0} / ${t.pinned_bundles ?? 0}</strong></div>`;
      const hm = data.host_info || {};
      if (hm.lxc || hm.ip) {
        document.getElementById('hostmeta').textContent = `${hm.lxc || 'audio'} (${hm.ip || 'local'})`;
      }
      const backendLabel = b.backend === 'postgres'
        ? `postgres · ${b.db_size_gb ?? '?'} GB`
        : (b.db_path ? b.db_path.split('/').pop() : 'MISSING');
      document.getElementById('brain').innerHTML =
        `<div class="row"><strong>synapsBrain DB</strong><span class="${(b.backend === 'postgres' || b.db_path) ? 'ok' : 'bad'}" title="${b.db_path || b.backend || ''}">${backendLabel}</span></div>` +
        funnel + tablesHtml;

      document.getElementById('modules').innerHTML = data.modules.map(m =>
        `<div class="row"><span><strong>${m.name}</strong> <span class="muted">(${m.owner})</span></span><span class="${m.exists ? 'ok' : 'bad'}">${m.exists ? m.entries + ' items' : 'MISSING'}</span></div>`
      ).join('');
    }
    async function action(key, verb) {
      await fetch('/api/action', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({key, action: verb})
      });
      setTimeout(refresh, 400);
    }
    async function loadLog(unit) {
      const res = await fetch('/api/log?unit=' + encodeURIComponent(unit));
      document.getElementById('logs').textContent = await res.text();
    }
    refresh();
    setInterval(refresh, 5000);
  </script>
</body>
</html>
"""


def run_cmd(args: list[str], timeout: float = 4.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return proc.returncode, (proc.stdout or proc.stderr).strip()
    except Exception as exc:
        return 1, str(exc)


def check_tcp(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def discover_brain_db() -> Path | None:
    env_db = os.environ.get("SYNAPS_BRAIN_DB")
    if env_db:
        p = Path(env_db)
        if p.exists():
            return p
    if not BRAIN_DIR.exists():
        return None
    top_candidates = sorted(
        [x for x in list(BRAIN_DIR.glob("*.db")) + list(BRAIN_DIR.glob("*.sqlite*")) if x.is_file()],
        key=lambda x: x.stat().st_mtime,
        reverse=True,
    )
    if top_candidates:
        return top_candidates[0]
    fallback = sorted(
        [
            x
            for x in BRAIN_DIR.rglob("*.db")
            if x.is_file() and "backup" not in str(x).lower() and "cutover" not in str(x).lower()
        ],
        key=lambda x: x.stat().st_mtime,
        reverse=True,
    )
    return fallback[0] if fallback else None


def collect_brain_stats() -> dict[str, Any]:
    db_path = discover_brain_db()
    if not db_path:
        return {"db_path": None, "tables": {}}
    tables_out: dict[str, int] = {}
    try:
        uri = f"file:{db_path}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=2.0) as conn:
            cur = conn.cursor()
            rows = cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name LIMIT 12"
            ).fetchall()
            for (name,) in rows:
                try:
                    cnt = cur.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                    tables_out[name] = int(cnt)
                except Exception:
                    tables_out[name] = -1
    except Exception as exc:
        return {"db_path": str(db_path), "error": str(exc), "tables": {}}
    return {"db_path": str(db_path), "tables": tables_out}


def collect_modules() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in MODULES:
        p = OPT_ROOT / name
        if p.exists():
            st = p.stat()
            try:
                entries = sum(1 for _ in p.iterdir())
            except Exception:
                entries = -1
            out.append({"name": name, "exists": True, "owner": f"{st.st_uid}:{st.st_gid}", "entries": entries})
        else:
            out.append({"name": name, "exists": False, "owner": "-", "entries": 0})
    return out




def collect_postgres_stats() -> dict[str, Any] | None:
    dsn = os.environ.get("SYNAPS_PG_DSN", "").strip()
    if not dsn:
        env_file = Path("/etc/synapsbrain/brain.env")
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "SYNAPS_PG_DSN":
                    dsn = v.strip().strip('"').strip("'")
                    break
    if not dsn:
        host = os.environ.get("SYNAPS_PG_HOST", "127.0.0.1")
        port = os.environ.get("SYNAPS_PG_PORT", "5432")
        db = os.environ.get("SYNAPS_PG_DB", "synaps_brain")
        user = os.environ.get("SYNAPS_PG_USER", "synaps_brain")
        pw = os.environ.get("SYNAPS_PG_PASSWORD", "")
        auth = f"{user}:{pw}@" if pw else f"{user}@"
        dsn = f"postgresql://{auth}{host}:{port}/{db}"

    target_tables = [
        "loops",
        "pattern_candidates",
        "pattern_scores",
        "brain_decisions",
        "loop_links_v2",
        "dsp_module_registry",
        "wav_evaluations",
        "orders",
        "products",
        "support_tickets",
        "audit_log",
    ]

    # 1) psycopg / psycopg2
    for mod_name in ("psycopg", "psycopg2"):
        try:
            mod = __import__(mod_name)
            with mod.connect(dsn, connect_timeout=2) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT pg_database_size(current_database())")
                    db_bytes = int(cur.fetchone()[0])
                    cur.execute(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
                    )
                    existing = {r[0] for r in cur.fetchall()}
                    chosen = [t for t in target_tables if t in existing] or sorted(existing)[:12]
                    counts: dict[str, int] = {}
                    for t in chosen:
                        try:
                            cur.execute(f'SELECT COUNT(*) FROM public."{t}"')
                            counts[t] = int(cur.fetchone()[0])
                        except Exception:
                            conn.rollback()
                    return {
                        "backend": "postgres",
                        "db_bytes": db_bytes,
                        "db_size_gb": round(db_bytes / (1024**3), 2),
                        "tables": counts,
                    }
        except Exception:
            continue

    # 2) psql Fallback (schemabewusst, kein Alles-oder-Nichts-Subselect)
    list_sql = "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;"
    psql_base = ["psql", "-w", dsn, "-t", "-A", "-c"]
    rc_sz, out_sz = run_cmd(psql_base + ["SELECT pg_database_size(current_database());"], timeout=3.0)
    if rc_sz != 0 or not out_sz:
        psql_base = ["runuser", "-u", "postgres", "--", "psql", "-w", "-d", "synaps_brain", "-t", "-A", "-c"]
        rc_sz, out_sz = run_cmd(psql_base + ["SELECT pg_database_size(current_database());"], timeout=3.0)
    if rc_sz != 0 or not out_sz:
        return None
    try:
        db_bytes = int(out_sz.splitlines()[-1].strip())
    except Exception:
        return None

    rc_tb, out_tb = run_cmd(psql_base + [list_sql], timeout=3.0)
    existing = set(out_tb.splitlines()) if rc_tb == 0 else set()
    chosen = [t for t in target_tables if t in existing] or sorted(existing)[:12]
    counts = {}
    for t in chosen:
        rc_c, out_c = run_cmd(
            psql_base + [f'SELECT count(*) FROM public."{t}";'],
            timeout=3.0,
        )
        if rc_c == 0 and out_c:
            try:
                counts[t] = int(out_c.splitlines()[-1].strip())
            except Exception:
                pass
    return {
        "backend": "postgres",
        "db_bytes": db_bytes,
        "db_size_gb": round(db_bytes / (1024**3), 2),
        "tables": counts,
    }


def collect_status() -> dict[str, Any]:
    units_out: dict[str, Any] = {}
    for key, unit in ALLOWED_UNITS.items():
        rc, state = run_cmd(["systemctl", "is-active", unit])
        units_out[key] = {"unit": unit, "active": state if rc == 0 else (state or "inactive")}

    ports_out = []
    for item in PORT_CHECKS:
        reachable = check_tcp(item["host"], item["port"]) if item["proto"] == "tcp" else True
        ports_out.append({**item, "reachable": reachable})

    dsp_dir = OPT_ROOT / "synapsDSP"
    dsp_bundles = len(list(dsp_dir.glob("*.synapsdsp"))) if dsp_dir.exists() else 0
    dsp_so_modules = len(list(dsp_dir.rglob("*.so"))) if dsp_dir.exists() else 0

    return {
        "units": units_out,
        "ports": ports_out,
        "brain": collect_postgres_stats() or collect_brain_stats(),
        "modules": collect_modules(),
        "host_info": {"lxc": "audio", "ip": "10.1.1.190"},
        "manifests": {"synapsdsp_bundles": dsp_bundles, "synapsdsp_so_modules": dsp_so_modules},
    }


def handle_unit_action(key: str, action: str) -> tuple[int, dict[str, Any]]:
    if key not in ALLOWED_UNITS or action not in {"start", "stop", "restart"}:
        return 400, {"error": "invalid unit or action"}
    unit = ALLOWED_UNITS[key]
    rc, out = run_cmd(["systemctl", action, unit], timeout=10.0)
    return (200 if rc == 0 else 500), {"ok": rc == 0, "output": out}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            raw = HTML_TEMPLATE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif parsed.path == "/api/status":
            self._send_json(200, collect_status())
        elif parsed.path == "/api/brain":
            self._send_json(200, collect_brain_stats())
        elif parsed.path == "/api/log":
            unit = "synapsbrain-worker.service"
            if "unit=" in parsed.query:
                unit = parsed.query.split("unit=", 1)[1].split("&", 1)[0]
            if unit not in set(ALLOWED_UNITS.values()):
                self.send_response(400)
                self.end_headers()
                return
            _, out = run_cmd(["journalctl", "-u", unit, "-n", "60", "--no-pager"], timeout=5.0)
            raw = html.unescape(out).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:
        if self.path != "/api/action":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        try:
            data = json.loads(body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "invalid json"})
            return
        code, payload = handle_unit_action(str(data.get("key", "")), str(data.get("action", "")))
        self._send_json(code, payload)


def main() -> None:
    parser = argparse.ArgumentParser(description="synapsMASTER control panel")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--cli-status", action="store_true")
    args = parser.parse_args()

    if args.cli_status:
        print(json.dumps(collect_status(), indent=2))
        return

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"synapsMASTER listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
