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
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>synapsMASTER // Rack</title>
  <style>
    :root {
      --bg: #090c10;
      --panel: #10151c;
      --panel-2: #151c26;
      --line: #232d3b;
      --line-hi: #344459;
      --fg: #e6edf3;
      --muted: #7d8999;
      --ok: #3fb950;
      --warn: #d29922;
      --bad: #f85149;
      --accent: #58a6ff;
    }
    * { box-sizing: border-box; }
    html, body { height: 100%; margin: 0; background: var(--bg); color: var(--fg); font: 12px/1.35 ui-monospace, SFMono-Regular, Menlo, monospace; }
    .shell { height: 100vh; display: grid; grid-template-rows: 40px 1fr 168px; gap: 8px; padding: 8px; overflow: hidden; }
    .topbar {
      display: flex; align-items: center; justify-content: space-between; gap: 12px;
      background: var(--panel); border: 1px solid var(--line); border-radius: 6px; padding: 0 12px;
    }
    .brand { display: flex; align-items: center; gap: 8px; font-weight: 700; letter-spacing: .06em; }
    .pills { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .pill { background: var(--panel-2); border: 1px solid var(--line); border-radius: 999px; padding: 2px 8px; color: var(--muted); font-size: 11px; }
    .pill strong { color: var(--fg); }
    .led { width: 8px; height: 8px; border-radius: 50%; display: inline-block; background: var(--muted); box-shadow: 0 0 6px currentColor; }
    .led.ok { background: var(--ok); color: var(--ok); }
    .led.bad { background: var(--bad); color: var(--bad); }
    .led.pulse { animation: blink 1.1s infinite; }
    @keyframes blink { 0%,100% { opacity: 1; } 50% { opacity: .25; } }
    .main { display: grid; grid-template-columns: 1.15fr 1.15fr .9fr; gap: 8px; min-height: 0; }
    .card {
      background: var(--panel); border: 1px solid var(--line); border-radius: 6px;
      padding: 8px 10px; display: flex; flex-direction: column; min-height: 0; overflow: hidden;
    }
    .card-hdr {
      display: flex; align-items: center; justify-content: space-between;
      border-bottom: 1px solid var(--line); padding-bottom: 5px; margin-bottom: 6px;
      font-size: 11px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted);
    }
    .card-hdr strong { color: var(--fg); }
    .scroll { overflow: auto; flex: 1; padding-right: 2px; }
    .row {
      display: flex; align-items: center; justify-content: space-between; gap: 6px;
      padding: 4px 0; border-bottom: 1px solid rgba(35,45,59,.55);
    }
    .row:last-child { border-bottom: none; }
    .left { display: flex; align-items: center; gap: 7px; min-width: 0; }
    .name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: 600; }
    .sub { color: var(--muted); font-size: 10px; }
    .btns { display: flex; gap: 3px; flex-shrink: 0; }
    button {
      background: var(--panel-2); color: var(--fg); border: 1px solid var(--line-hi);
      border-radius: 4px; padding: 2px 6px; font: 10px/1.2 inherit; cursor: pointer;
    }
    button:hover { border-color: var(--accent); color: var(--accent); }
    .bar-wrap { margin: 5px 0 7px; }
    .bar-label { display: flex; justify-content: space-between; font-size: 10px; color: var(--muted); margin-bottom: 2px; }
    .bar { height: 6px; background: var(--bg); border: 1px solid var(--line); border-radius: 999px; overflow: hidden; }
    .bar > i { display: block; height: 100%; background: linear-gradient(90deg, var(--accent), var(--ok)); }
    .chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
    .chip { background: var(--panel-2); border: 1px solid var(--line); border-radius: 4px; padding: 2px 6px; font-size: 10px; color: var(--muted); }
    .chip b { color: var(--fg); }
    .ok { color: var(--ok); }
    .bad { color: var(--bad); }
    pre {
      margin: 0; flex: 1; overflow: auto; background: var(--bg); border: 1px solid var(--line);
      border-radius: 4px; padding: 6px 8px; font-size: 11px; color: #c9d1d9;
    }
    @media (max-width: 1080px) {
      .shell { height: auto; overflow: auto; grid-template-rows: auto auto 220px; }
      .main { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <header class="topbar">
      <div class="brand">
        <span id="poll-led" class="led ok"></span>
        <span>synapsMASTER</span>
        <span class="sub" id="hostmeta">audio · 10.1.1.190</span>
      </div>
      <div class="pills">
        <span class="pill">LOAD <strong id="load-val">-</strong></span>
        <span class="pill">MEM <strong id="mem-val">-</strong></span>
        <span class="pill">DB <strong id="db-val">-</strong></span>
        <span class="pill">DSP .SO <strong id="so-val">-</strong></span>
      </div>
    </header>

    <main class="main">
      <section class="card">
        <div class="card-hdr"><strong>systemd Workers</strong><span id="unit-summary">0/0</span></div>
        <div class="scroll" id="units"></div>
        <div class="card-hdr" style="margin-top:8px;"><strong>Sockets &amp; Probes</strong><span id="sock-summary">-</span></div>
        <div id="ports"></div>
      </section>

      <section class="card">
        <div class="card-hdr"><strong>synapsBrain DB</strong><span id="db-backend">-</span></div>
        <div class="scroll">
          <div class="bar-wrap">
            <div class="bar-label"><span>Storage (vs. 64 GB quota)</span><span id="db-quota">-</span></div>
            <div class="bar"><i id="db-bar" style="width:0%"></i></div>
          </div>
          <div id="brain-funnel"></div>
          <div class="chips" id="brain-chips"></div>
        </div>
      </section>

      <section class="card">
        <div class="card-hdr"><strong>/opt Universe</strong><span id="mod-count">0</span></div>
        <div class="scroll" id="modules"></div>
      </section>
    </main>

    <section class="card">
      <div class="card-hdr">
        <strong>Live Log · <span id="log-unit">synapsbrain-worker.service</span></strong>
        <div class="btns">
          <button onclick="loadLog(currentUnit)">refresh</button>
          <button onclick="document.getElementById('logs').textContent=''">clear</button>
        </div>
      </div>
      <pre id="logs"></pre>
    </section>
  </div>

  <script>
    let currentUnit = 'synapsbrain-worker.service';
    function barRow(label, val, max) {
      const pct = max > 0 ? Math.min(100, Math.round((val / max) * 100)) : 0;
      return `<div class="bar-wrap"><div class="bar-label"><span>${label}</span><strong>${Number(val).toLocaleString()}</strong></div><div class="bar"><i style="width:${pct}%"></i></div></div>`;
    }
    async function refresh() {
      const led = document.getElementById('poll-led');
      led.classList.add('pulse');
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        const hm = data.host_info || {};
        document.getElementById('hostmeta').textContent = `${hm.lxc || 'audio'} · ${hm.ip || 'local'}`;
        document.getElementById('load-val').textContent = hm.load1 ?? '-';
        document.getElementById('mem-val').textContent = (hm.mem_pct ?? '-') + '%';
        document.getElementById('so-val').textContent = data.manifests?.synapsdsp_so_modules ?? 0;

        const entries = Object.entries(data.units || {});
        const upUnits = entries.filter(([,v]) => v.active === 'active').length;
        document.getElementById('unit-summary').textContent = `${upUnits}/${entries.length} UP`;
        document.getElementById('units').innerHTML = entries.map(([key, info]) => {
          const ok = info.active === 'active';
          return `<div class="row">
            <div class="left"><span class="led ${ok ? 'ok pulse' : 'bad'}"></span><span class="name">${key}</span><span class="sub">${info.active}</span></div>
            <div class="btns">
              <button onclick="action('${key}','restart')">rst</button>
              <button onclick="action('${key}','stop')">stp</button>
              <button onclick="loadLog('${info.unit}')">log</button>
            </div>
          </div>`;
        }).join('');

        const ports = data.ports || [];
        const upPorts = ports.filter(p => p.reachable).length;
        document.getElementById('sock-summary').textContent = `${upPorts}/${ports.length}`;
        document.getElementById('ports').innerHTML = ports.map(p =>
          `<div class="row"><div class="left"><span class="led ${p.reachable ? 'ok' : 'bad'}"></span><span class="name">${p.name}</span></div><span class="sub">${p.proto.toUpperCase()} ${p.port}</span></div>`
        ).join('');

        const b = data.brain || {};
        const gb = b.db_size_gb ?? (b.db_bytes ? (b.db_bytes / 1073741824).toFixed(2) : null);
        document.getElementById('db-val').textContent = gb ? `${gb} GB` : 'SQLite';
        document.getElementById('db-backend').textContent = b.backend || 'sqlite';
        const pct = gb ? Math.min(100, Math.round((Number(gb) / 64) * 100)) : 0;
        document.getElementById('db-quota').textContent = gb ? `${gb} / 64 GB (${pct}%)` : '-';
        document.getElementById('db-bar').style.width = pct + '%';

        const t = b.tables || {};
        const primary = ['pattern_candidates','pattern_scores','loops','loop_links_v2','brain_decisions','dsp_module_registry'];
        const maxVal = Math.max(1, ...primary.map(k => Number(t[k] || 0)));
        const funnelRows = primary.filter(k => k in t).map(k => barRow(k, t[k] || 0, maxVal));
        document.getElementById('brain-funnel').innerHTML = funnelRows.length
          ? funnelRows.join('')
          : '<div class="sub">Keine Brain-Pipeline-Tabellen im aktuellen Scan.</div>';
        const rest = Object.entries(t).filter(([k]) => !primary.includes(k));
        document.getElementById('brain-chips').innerHTML = rest.map(([k,v]) =>
          `<span class="chip">${k}: <b>${v}</b></span>`
        ).join('');

        const mods = data.modules || [];
        document.getElementById('mod-count').textContent = `${mods.filter(m=>m.exists).length}/${mods.length}`;
        document.getElementById('modules').innerHTML = mods.map(m =>
          `<div class="row"><div class="left"><span class="led ${m.exists ? 'ok' : 'bad'}"></span><span class="name">${m.name}</span><span class="sub">${m.owner}</span></div><span class="ok">${m.entries}</span></div>`
        ).join('');
      } finally {
        setTimeout(() => led.classList.remove('pulse'), 300);
      }
    }
    async function action(key, verb) {
      await fetch('/api/action', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({key, action:verb}) });
      setTimeout(refresh, 400);
    }
    async function loadLog(unit) {
      currentUnit = unit;
      document.getElementById('log-unit').textContent = unit;
      const res = await fetch('/api/log?unit=' + encodeURIComponent(unit));
      document.getElementById('logs').textContent = await res.text();
    }
    async function loadDetail() {
      try {
        const res = await fetch('/api/detail');
        const d = await res.json();
        const ev = d.worker_eval || {};
        const cat = d.catalog || {};
        const funnel = document.getElementById('brain-funnel');
        const evHtml = ev.pattern_sig
          ? `<div class="row"><div class="left"><span class="led ${ev.clipping ? 'bad' : 'ok pulse'}"></span><span class="name">${ev.pattern_sig}</span></div><span class="sub">rew ${ev.reward ?? '-'} · rms ${ev.rms ?? '-'}</span></div>`
          : '';
        const schHtml = (cat.schemas || []).length
          ? `<div class="chips">${cat.schemas.map(s => `<span class="chip">schema: <b>${s}</b></span>`).join('')}</div>`
          : '';
        const hitsHtml = (cat.brain_tables || []).slice(0, 10).map(h =>
          `<div class="row"><span class="name">${h.schema}.${h.table}</span><span class="sub">pg</span></div>`
        ).join('');
        if (funnel && (evHtml || schHtml || hitsHtml)) {
          funnel.insertAdjacentHTML('beforeend', evHtml + schHtml + hitsHtml);
        }
      } catch (_) {}
    }
    refresh();
    loadDetail();
    loadLog(currentUnit);
    setInterval(() => { refresh(); loadDetail(); }, 4000);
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


def collect_worker_eval() -> dict[str, Any]:
    rc, out = run_cmd(
        ["journalctl", "-u", "synapsbrain-worker.service", "-n", "120", "--no-pager"],
        timeout=3.0,
    )
    if rc != 0 or not out:
        return {}
    last: dict[str, Any] = {}
    for line in out.splitlines():
        s = line.strip()
        for key in ("seed", "role", "pattern_sig", "reward"):
            token = f'"{key}":'
            if token in s:
                val = s.split(token, 1)[1].strip().rstrip(",")
                if key in ("role", "pattern_sig"):
                    last[key] = val.strip('"')
                else:
                    try:
                        last[key] = float(val) if "." in val else int(val)
                    except ValueError:
                        pass
        for m in ("rms", "peak", "sub_energy", "spectral_centroid", "onset_density"):
            token = f'"{m}":'
            if token in s:
                try:
                    last[m] = float(s.split(token, 1)[1].strip().rstrip(","))
                except ValueError:
                    pass
        if '"clipping":' in s:
            last["clipping"] = "true" in s.lower()
    return last


def collect_pg_schemas_and_dsp_diff() -> dict[str, Any]:
    dsn = os.environ.get("SYNAPS_PG_DSN", "").strip()
    psql_base = (
        ["psql", "-w", dsn, "-t", "-A", "-c"]
        if dsn
        else ["runuser", "-u", "postgres", "--", "psql", "-w", "-d", "synaps_brain", "-t", "-A", "-c"]
    )
    schemas: list[str] = []
    rc, out = run_cmd(
        psql_base + ["SELECT schema_name FROM information_schema.schemata WHERE schema_name NOT LIKE 'pg_%' AND schema_name <> 'information_schema' ORDER BY schema_name;"],
        timeout=3.0,
    )
    if rc == 0 and out:
        schemas = [x.strip() for x in out.splitlines() if x.strip()]

    brain_hits: list[dict[str, Any]] = []
    rc2, out2 = run_cmd(
        psql_base + [
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_schema NOT IN ('pg_catalog','information_schema') "
            "AND (table_name ~ '(loop|pattern|brain|dsp|candidate|score|qd|bundle|seed|release)' OR table_schema <> 'public') "
            "ORDER BY table_schema, table_name LIMIT 40;"
        ],
        timeout=3.0,
    )
    if rc2 == 0 and out2:
        for line in out2.splitlines():
            if "|" in line:
                sch, tbl = line.split("|", 1)
                brain_hits.append({"schema": sch.strip(), "table": tbl.strip()})

    dsp_dir = OPT_ROOT / "synapsDSP"
    so_stems = sorted({f.stem for f in dsp_dir.rglob("*.so")}) if dsp_dir.exists() else []
    return {
        "schemas": schemas,
        "brain_tables": brain_hits,
        "dsp_so_count": len(so_stems),
        "dsp_so_sample": so_stems[:24],
    }


def collect_status() -> dict[str, Any]:
    units_out: dict[str, Any] = {}
    for key, unit in ALLOWED_UNITS.items():
        rc, state = run_cmd(["systemctl", "is-active", unit])
        units_out[key] = {"unit": unit, "active": state if rc == 0 else (state or "inactive")}

    ports_out = []
    for item in PORT_CHECKS:
        if item["proto"] == "tcp":
            reachable = check_tcp(item["host"], item["port"])
        else:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(0.4)
                    s.connect((item["host"], item["port"]))
                    reachable = True
            except OSError:
                reachable = False
        ports_out.append({**item, "reachable": reachable})

    load1, load5, load15 = os.getloadavg()
    mem_total_kb = mem_avail_kb = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                mem_total_kb = int(line.split()[1])
            elif line.startswith("MemAvailable:"):
                mem_avail_kb = int(line.split()[1])
    except Exception:
        pass
    mem_pct = round((1 - mem_avail_kb / mem_total_kb) * 100, 1) if mem_total_kb else 0.0

    dsp_dir = OPT_ROOT / "synapsDSP"
    dsp_bundles = len(list(dsp_dir.glob("*.synapsdsp"))) if dsp_dir.exists() else 0
    dsp_so_modules = len(list(dsp_dir.rglob("*.so"))) if dsp_dir.exists() else 0

    return {
        "units": units_out,
        "ports": ports_out,
        "brain": collect_postgres_stats() or collect_brain_stats(),
        "modules": collect_modules(),
        "host_info": {"lxc": "audio", "ip": "10.1.1.190", "load1": round(load1, 2), "mem_pct": mem_pct, "cpus": os.cpu_count() or 1},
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
        elif parsed.path == "/api/detail":
            self._send_json(200, {"worker_eval": collect_worker_eval(), "catalog": collect_pg_schemas_and_dsp_diff()})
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
