#!/usr/bin/env python3
"""synapsMASTER - Full-viewport rack control panel for the synaps universe."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import socket
import sqlite3
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

OPT_ROOT = Path(os.environ.get("SYNAPS_OPT_ROOT", "/opt"))
BRAIN_DIR = Path(os.environ.get("SYNAPS_BRAIN_DIR", str(OPT_ROOT / "synapsBrain")))
DSP_DIR = Path(os.environ.get("SYNAPS_DSP_DIR", str(OPT_ROOT / "synapsDSP")))

MODULES: list[str] = [
    "synapsBINAURAL",
    "synapsBrain",
    "synapsDSP",
    "synapsLOOP",
    "synapsMASTER",
    "synapsMIX",
    "synapsNEURO",
    "synapsSAMPLE",
    "synapsTRACK",
]

SEED_UNITS: list[str] = [
    "synapsbrain-worker.service",
    "synaps-sample-web.service",
    "synaps-binaural-admin.service",
    "synapsneuro-renderer.service",
    "synapsmaster.service",
]

PORT_CHECKS: list[dict[str, Any]] = [
    {"name": "synapsMASTER", "host": "127.0.0.1", "port": 8090, "proto": "tcp"},
    {"name": "synapsBINAURAL Admin", "host": "127.0.0.1", "port": 8096, "proto": "tcp"},
    {"name": "synapsBrain Compact", "host": "127.0.0.1", "port": 8777, "proto": "tcp"},
    {"name": "synapsLOOP Admin", "host": "127.0.0.1", "port": 8098, "proto": "tcp"},
    {"name": "synapsDSP Admin", "host": "127.0.0.1", "port": 8099, "proto": "tcp"},
    {"name": "synapsNEURO Stream", "host": "127.0.0.1", "port": 8097, "proto": "tcp"},
    {"name": "synapsNEURO UDP", "host": "127.0.0.1", "port": 18765, "proto": "udp"},
]

HTML_TEMPLATE = r"""<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>synapsMASTER // Rack</title>
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 viewBox=%270 0 64 64%27%3E%3Crect width=%2764%27 height=%2764%27 rx=%2712%27 fill=%27%23070a0e%27/%3E%3Crect x=%2710%27 y=%2712%27 width=%2744%27 height=%2711%27 rx=%273%27 fill=%27%23f85149%27/%3E%3Crect x=%2710%27 y=%2727%27 width=%2744%27 height=%2711%27 rx=%273%27 fill=%27%23d946ef%27/%3E%3Crect x=%2710%27 y=%2742%27 width=%2744%27 height=%2711%27 rx=%273%27 fill=%27%23e3b341%27/%3E%3Ccircle cx=%2747%27 cy=%2717.5%27 r=%272.5%27 fill=%27%23070a0e%27/%3E%3Ccircle cx=%2747%27 cy=%2732.5%27 r=%272.5%27 fill=%27%23070a0e%27/%3E%3Ccircle cx=%2747%27 cy=%2747.5%27 r=%272.5%27 fill=%27%23070a0e%27/%3E%3C/svg%3E" />
  <style>
    :root {
      --bg: #070a0e;
      --panel: #0e131a;
      --panel-2: #141c26;
      --line: #222d3b;
      --line-hi: #36485e;
      --fg: #e6edf3;
      --muted: #7d8b9c;
      --ok: #3fb950;
      --warn: #d29922;
      --bad: #f85149;
      --accent: #58a6ff;
      --violet: #a371f7;
    }
    * { box-sizing: border-box; }
    html, body {
      width: 100%; height: 100%; margin: 0; overflow: hidden;
      background: var(--bg); color: var(--fg);
      font: 11.5px/1.35 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }
    .app {
      width: 99vw; height: 98.5vh; margin: 0.75vh auto;
      display: grid; grid-template-rows: 36px minmax(180px, 1fr) 8px var(--log-h, 185px);
      gap: 6px;
    }
    .topbar {
      display: flex; align-items: center; justify-content: space-between; gap: 10px;
      background: var(--panel); border: 1px solid var(--line); border-radius: 6px; padding: 0 10px;
    }
    .brand { display: flex; align-items: center; gap: 8px; font-weight: 700; letter-spacing: .07em; white-space: nowrap; }
    .pills { display: flex; align-items: center; gap: 6px; overflow: hidden; }
    .pill {
      background: var(--panel-2); border: 1px solid var(--line); border-radius: 999px;
      padding: 2px 8px; color: var(--muted); font-size: 10.5px; white-space: nowrap;
    }
    .pill strong { color: var(--fg); }
    .led { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex-shrink: 0; background: var(--muted); }
    .led.ok { background: var(--ok); box-shadow: 0 0 7px var(--ok); }
    .led.warn { background: var(--warn); box-shadow: 0 0 7px var(--warn); }
    .led.bad { background: var(--bad); box-shadow: 0 0 7px var(--bad); }
    .led.ping { animation: ping .45s ease-out; }
    @keyframes ping { 0% { transform: scale(1.55); filter: brightness(1.6); } 100% { transform: scale(1); filter: none; } }

    .grid {
      display: grid; grid-template-columns: 1.05fr 1.35fr 1.05fr; gap: 6px;
      min-height: 0; overflow: hidden;
    }
    .col { display: flex; flex-direction: column; gap: 6px; min-height: 0; overflow: hidden; }
    .card {
      background: var(--panel); border: 1px solid var(--line); border-radius: 6px;
      padding: 7px 9px; display: flex; flex-direction: column; min-height: 0; overflow: hidden;
    }
    .card.grow { flex: 1 1 auto; }
    .hdr {
      display: flex; align-items: center; justify-content: space-between; gap: 6px;
      border-bottom: 1px solid var(--line); padding-bottom: 4px; margin-bottom: 5px;
      font-size: 10.5px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted);
      flex-shrink: 0;
    }
    .hdr strong { color: var(--fg); }
    .scroll { overflow: auto; flex: 1 1 auto; min-height: 0; padding-right: 2px; }
    .row {
      display: flex; align-items: center; justify-content: space-between; gap: 6px;
      padding: 3px 0; border-bottom: 1px solid rgba(34,45,59,.5);
    }
    .row:last-child { border-bottom: none; }
    .left { display: flex; align-items: center; gap: 6px; min-width: 0; }
    .name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: 600; }
    .sub { color: var(--muted); font-size: 10px; white-space: nowrap; }
    .btns { display: flex; gap: 3px; flex-shrink: 0; }
    button, input {
      background: var(--panel-2); color: var(--fg); border: 1px solid var(--line-hi);
      border-radius: 4px; padding: 2px 6px; font: 10px/1.25 inherit;
    }
    button { cursor: pointer; }
    button:hover, button.active { border-color: var(--accent); color: var(--accent); }
    input { width: 120px; }

    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; margin-bottom: 6px; flex-shrink: 0; }
    .kpi { background: var(--panel-2); border: 1px solid var(--line); border-radius: 4px; padding: 4px 6px; }
    .kpi .k { font-size: 9.5px; color: var(--muted); text-transform: uppercase; }
    .kpi .v { font-size: 12px; font-weight: 700; color: var(--fg); margin-top: 1px; }

    .bar-row { margin: 4px 0; }
    .bar-meta { display: flex; justify-content: space-between; font-size: 10px; color: var(--muted); margin-bottom: 2px; }
    .bar-meta b { color: var(--fg); }
    .bar { height: 5px; background: var(--bg); border: 1px solid var(--line); border-radius: 999px; overflow: hidden; }
    .bar > i { display: block; height: 100%; background: linear-gradient(90deg, var(--accent), var(--violet), var(--ok)); }

    .chips { display: flex; flex-wrap: wrap; gap: 3px; margin-top: 4px; }
    .chip { background: var(--panel-2); border: 1px solid var(--line); border-radius: 4px; padding: 1px 5px; font-size: 9.5px; color: var(--muted); }
    .chip b { color: var(--fg); }

    .spark { width: 100%; height: 34px; background: var(--bg); border: 1px solid var(--line); border-radius: 4px; display: block; flex-shrink: 0; }
    .ok { color: var(--ok); }
    .warn { color: var(--warn); }
    .bad { color: var(--bad); }

    .splitter {
      height: 8px; cursor: ns-resize; display: flex; align-items: center; justify-content: center;
      border-radius: 4px; background: transparent;
    }
    .splitter::before {
      content: ""; width: 64px; height: 3px; border-radius: 999px; background: var(--line-hi);
    }
    .splitter:hover::before { background: var(--accent); }

    pre {
      margin: 0; flex: 1 1 auto; min-height: 0; overflow: auto;
      background: var(--bg); border: 1px solid var(--line); border-radius: 4px;
      padding: 6px 8px; font-size: 10.5px; color: #c9d1d9;
    }
    @media (max-width: 1120px) {
      html, body { overflow: auto; }
      .app { height: auto; min-height: 98vh; grid-template-rows: auto auto 8px 240px; }
      .grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <div class="app" id="app">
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
        <span class="pill">DSP <strong id="dsp-val">-</strong></span>
        <a id="master-dsp-audit-link" class="pill" href="http://10.1.1.190:8099/#dsp-audit" target="_blank" rel="noopener" style="text-decoration:none;"><span id="master-dsp-audit-dot" style="width:7px;height:7px;border-radius:50%;background:#64748b;display:inline-block;margin-right:5px;"></span>audit <strong id="master-dsp-audit-text">…</strong></a>
        <span class="pill">EVAL <strong id="eval-val">-</strong></span>
      </div>
    </header>

    <main class="grid">
      <div class="col">
        <section class="card grow">
          <div class="hdr"><strong>systemd Services</strong><span id="unit-summary">-</span></div>
          <div class="scroll" id="units"></div>
        </section>
        <section class="card">
          <div class="hdr"><strong>Sockets &amp; Probes</strong><span id="sock-summary">-</span></div>
          <div id="ports"></div>
        </section>
      </div>

      <div class="col">
        <section class="card">
          <div class="hdr"><strong>synapsBrain Activity &amp; Worker Eval</strong><span id="db-backend">-</span></div>
          <div class="kpi-grid">
            <div class="kpi"><div class="k">Reward</div><div class="v" id="k-rew">-</div></div>
            <div class="kpi"><div class="k">RMS / Peak</div><div class="v" id="k-rms">-</div></div>
            <div class="kpi"><div class="k">Sub Energy</div><div class="v" id="k-sub">-</div></div>
            <div class="kpi"><div class="k">Seed / Role</div><div class="v" id="k-seed">-</div></div>
          </div>
          <canvas class="spark" id="spark" width="600" height="34"></canvas>
          <div class="bar-row">
            <div class="bar-meta"><span>Storage Quota</span><span id="db-quota">-</span></div>
            <div class="bar"><i id="db-bar" style="width:0%"></i></div>
          </div>
        </section>

        <section class="card grow">
          <div class="hdr">
            <strong>Tensors, Schemas &amp; DB Tables</strong>
            <div class="btns">
              <button id="tab-schemas" class="active" onclick="setBrainTab('schemas')">schemas</button>
              <button id="tab-tensors" onclick="setBrainTab('tensors')">tensors</button>
              <button id="tab-tables" onclick="setBrainTab('tables')">tables</button>
            </div>
          </div>
          <div class="scroll" id="brain-body"></div>
        </section>
      </div>

      <div class="col">
        <section class="card grow">
          <div class="hdr">
            <strong>synapsDSP Analysis Path</strong>
            <input id="dsp-filter" placeholder="filter .so / engine..." oninput="renderDsp()" />
          </div>
          <div class="sub" id="dsp-path" style="margin-bottom:4px;word-break:break-all;">/opt/synapsDSP</div>
          <div class="chips" id="dsp-stats" style="margin-bottom:5px;"></div>
          <div class="scroll" id="dsp-list"></div>
        </section>
        <section class="card">
          <div class="hdr"><strong>/opt Universe</strong><span id="mod-count">-</span></div>
          <div id="modules"></div>
        </section>
      </div>
    </main>

    <div class="splitter" id="splitter" title="Ziehen, um das Log nach oben zu vergrößern"></div>

    <section class="card">
      <div class="hdr">
        <strong>Live Log · <span id="log-unit">synapsbrain-worker.service</span></strong>
        <div class="btns">
          <button id="freeze-btn" onclick="toggleFreeze()">freeze</button>
          <button onclick="loadLog(currentUnit)">refresh</button>
          <button onclick="document.getElementById('logs').textContent=''">clear</button>
        </div>
      </div>
      <pre id="logs"></pre>
    </section>
  </div>

  <script>
    let currentUnit = 'synapsbrain-worker.service';
    let brainTab = 'schemas';
    let lastDetail = {};
    let lastStatus = {};
    let frozen = false;
    const rewardHistory = [];

    function setBrainTab(t) {
      brainTab = t;
      for (const id of ['schemas','tensors','tables']) {
        document.getElementById('tab-' + id).classList.toggle('active', id === t);
      }
      renderBrain();
    }
    function toggleFreeze() {
      frozen = !frozen;
      document.getElementById('freeze-btn').classList.toggle('active', frozen);
    }
    function drawSpark() {
      const c = document.getElementById('spark');
      const ctx = c.getContext('2d');
      ctx.clearRect(0, 0, c.width, c.height);
      if (rewardHistory.length < 2) return;
      const min = Math.min(...rewardHistory), max = Math.max(...rewardHistory);
      const span = (max - min) || 1;
      ctx.strokeStyle = '#3fb950';
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      rewardHistory.forEach((v, i) => {
        const x = (i / (rewardHistory.length - 1)) * (c.width - 8) + 4;
        const y = c.height - 5 - ((v - min) / span) * (c.height - 10);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }
    function renderBrain() {
      const b = lastStatus.brain || {};
      const cat = lastDetail.catalog || {};
      const ev = lastDetail.worker_eval || {};
      const el = document.getElementById('brain-body');
      const t = b.tables || {};

      if (brainTab === 'schemas') {
        const schemas = cat.schemas || [];
        const counts = cat.schema_table_counts || {};
        const hits = cat.brain_tables || [];
        const evLine = ev.pattern_sig
          ? `<div class="row"><div class="left"><span class="led ${ev.clipping ? 'bad' : 'ok'}"></span><span class="name">${ev.pattern_sig}</span></div><span class="sub">centroid ${ev.spectral_centroid ?? '-'} · onset ${ev.onset_density ?? '-'}</span></div>`
          : '';
        const schChips = schemas.map(s => `<span class="chip">${s}: <b>${counts[s] ?? '?'}</b></span>`).join('');
        const rows = hits.slice(0, 28).map(h =>
          `<div class="row"><span class="name">${h.schema}.${h.table}</span><span class="sub">${h.rows ?? 'pg'}</span></div>`
        ).join('');
        el.innerHTML = evLine + `<div class="chips" style="margin-bottom:5px;">${schChips}</div>` + rows;
      } else if (brainTab === 'tensors') {
        const tRows = (cat.tensor_tables || []);
        const summary = cat.tensor_summary || {};
        const chips = Object.entries(summary).map(([k,v]) => `<span class="chip">${k}: <b>${v}</b></span>`).join('');
        const rows = tRows.map(r =>
          `<div class="row"><span class="name">${r.schema}.${r.table}</span><span class="sub">${r.rows ?? '-'} rows</span></div>`
        ).join('') || '<div class="sub">Keine Tensor-Tabellen gefunden.</div>';
        el.innerHTML = `<div class="chips" style="margin-bottom:5px;">${chips}</div>` + rows;
      } else {
        const entries = Object.entries(t);
        const maxV = Math.max(1, ...entries.map(([,v]) => Number(v) || 0));
        el.innerHTML = entries.map(([k,v]) => {
          const pct = Math.min(100, Math.round((Number(v) / maxV) * 100));
          return `<div class="bar-row"><div class="bar-meta"><span>${k}</span><b>${Number(v).toLocaleString()}</b></div><div class="bar"><i style="width:${pct}%"></i></div></div>`;
        }).join('') || '<div class="sub">Keine Tabellen-Counts.</div>';
      }
    }
    function renderDsp() {
      const cat = lastDetail.catalog || {};
      const q = (document.getElementById('dsp-filter').value || '').toLowerCase().trim();
      const items = (cat.dsp_modules || []).filter(m => !q || m.name.toLowerCase().includes(q) || m.path.toLowerCase().includes(q));
      document.getElementById('dsp-path').textContent = cat.dsp_path || '/opt/synapsDSP';
      document.getElementById('dsp-stats').innerHTML = [
        `<span class="chip">.so: <b>${cat.dsp_so_count ?? 0}</b></span>`,
        `<span class="chip">bundles: <b>${cat.dsp_bundle_count ?? 0}</b></span>`,
        `<span class="chip">registry: <b>${cat.dsp_registry_count ?? '-'}</b></span>`,
        `<span class="chip">audits: <b>${cat.dsp_audit_runs ?? '-'}</b></span>`,
      ].join('');
      document.getElementById('dsp-list').innerHTML = items.slice(0, 120).map(m =>
        `<div class="row"><div class="left"><span class="led ok"></span><span class="name" title="${m.path}">${m.name}</span></div><span class="sub">${m.kb} KB</span></div>`
      ).join('') || '<div class="sub">Kein Treffer.</div>';
    }
    async function refresh() {
      const led = document.getElementById('poll-led');
      led.classList.add('ping');
      try {
        const [stRes, dtRes] = await Promise.all([fetch('/api/status'), fetch('/api/detail')]);
        lastStatus = await stRes.json();
        lastDetail = await dtRes.json();

        const hm = lastStatus.host_info || {};
        document.getElementById('hostmeta').textContent = `${hm.lxc || 'audio'} · ${hm.ip || 'local'}`;
        const loadEl = document.getElementById('load-val');
        loadEl.textContent = hm.load1 ?? '-';
        loadEl.className = (hm.load1 || 0) > (hm.cpus || 4) * 1.5 ? 'bad' : ((hm.load1 || 0) > (hm.cpus || 4) ? 'warn' : '');
        document.getElementById('mem-val').textContent = (hm.mem_pct ?? '-') + '%';

        const b = lastStatus.brain || {};
        const gb = b.db_size_gb ?? (b.db_bytes ? (b.db_bytes / 1073741824).toFixed(2) : null);
        document.getElementById('db-val').textContent = gb ? `${gb} GB` : 'SQLite';
        document.getElementById('db-backend').textContent = b.backend || 'sqlite';
        const pct = gb ? Math.min(100, Math.round((Number(gb) / 64) * 100)) : 0;
        document.getElementById('db-quota').textContent = gb ? `${gb} / 64 GB (${pct}%)` : '-';
        document.getElementById('db-bar').style.width = pct + '%';

        const cat = lastDetail.catalog || {};
        document.getElementById('dsp-val').textContent = `${cat.dsp_so_count ?? 0}/${cat.dsp_registry_count ?? '?'}`;

        const ev = lastDetail.worker_eval || {};
        document.getElementById('eval-val').textContent = ev.reward != null ? Number(ev.reward).toFixed(3) : '-';
        document.getElementById('k-rew').textContent = ev.reward != null ? Number(ev.reward).toFixed(4) : '-';
        document.getElementById('k-rms').textContent = ev.rms != null ? `${Number(ev.rms).toFixed(3)}/${ev.peak != null ? Number(ev.peak).toFixed(2) : '-'}` : '-';
        document.getElementById('k-sub').textContent = ev.sub_energy != null ? Number(ev.sub_energy).toFixed(3) : '-';
        document.getElementById('k-seed').textContent = ev.role ? `${ev.role}` : '-';
        if (ev.reward != null) {
          rewardHistory.push(Number(ev.reward));
          if (rewardHistory.length > 60) rewardHistory.shift();
          drawSpark();
        }

        const units = Object.entries(lastStatus.units || {});
        const upUnits = units.filter(([,v]) => v.active === 'active').length;
        document.getElementById('unit-summary').textContent = `${upUnits}/${units.length} UP`;
        document.getElementById('units').innerHTML = units.map(([key, info]) => {
          const ok = info.active === 'active';
          const activeLog = info.unit === currentUnit ? 'active' : '';
          return `<div class="row">
            <div class="left"><span class="led ${ok ? 'ok' : 'bad'}"></span><span class="name" title="${info.unit}">${key}</span></div>
            <div class="btns">
              <button onclick="action('${key}','restart')">rst</button>
              <button onclick="action('${key}','stop')">stp</button>
              <button class="${activeLog}" onclick="loadLog('${info.unit}')">log</button>
            </div>
          </div>`;
        }).join('');

        const ports = lastStatus.ports || [];
        document.getElementById('sock-summary').textContent = `${ports.filter(p=>p.reachable).length}/${ports.length}`;
        document.getElementById('ports').innerHTML = ports.map(p =>
          `<div class="row"><div class="left"><span class="led ${p.reachable ? 'ok' : 'bad'}"></span><span class="name">${p.name}</span></div><span class="sub">${p.proto.toUpperCase()} ${p.port}</span></div>`
        ).join('');

        const mods = lastStatus.modules || [];
        document.getElementById('mod-count').textContent = `${mods.filter(m=>m.exists).length}/${mods.length}`;
        document.getElementById('modules').innerHTML = mods.map(m =>
          `<div class="row"><div class="left"><span class="led ${m.exists ? 'ok' : 'bad'}"></span><span class="name">${m.name}</span></div><span class="sub">${m.entries}</span></div>`
        ).join('');

        renderBrain();
        renderDsp();
        if (!frozen) await loadLog(currentUnit, true);
      } finally {
        setTimeout(() => led.classList.remove('ping'), 450);
      }
    }
    async function action(key, verb) {
      await fetch('/api/action', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({key, action:verb}) });
      setTimeout(refresh, 400);
    }
    async function loadLog(unit, silent=false) {
      currentUnit = unit;
      document.getElementById('log-unit').textContent = unit;
      const res = await fetch('/api/log?unit=' + encodeURIComponent(unit));
      const txt = await res.text();
      const pre = document.getElementById('logs');
      const nearBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 24;
      pre.textContent = txt;
      if (!silent || nearBottom) pre.scrollTop = pre.scrollHeight;
    }

    // Splitter zum flexiblen Hochziehen des Logs
    const splitter = document.getElementById('splitter');
    const app = document.getElementById('app');
    let dragging = false;
    splitter.addEventListener('mousedown', () => { dragging = true; document.body.style.userSelect = 'none'; });
    window.addEventListener('mouseup', () => { dragging = false; document.body.style.userSelect = ''; });
    window.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      const rect = app.getBoundingClientRect();
      const h = Math.max(90, Math.min(rect.height - 230, rect.bottom - e.clientY - 4));
      app.style.setProperty('--log-h', h + 'px');
    });

    refresh();
    setInterval(refresh, 4000);
  </script>

<script>
(() => {
  async function refreshMasterAuditCounter() {
    const el = document.getElementById("master-dsp-audit-text");
    const dot = document.getElementById("master-dsp-audit-dot");
    if (!el || !dot) return;
    try {
      const r = await fetch("/api/dsp-audit-summary", { cache: "no-store" });
      const d = await r.json();
      if (!d.ok) {
        dot.style.background = "#f59e0b";
        el.textContent = "offline";
        return;
      }
      dot.style.background = (d.quarantined || 0) > 0 ? "#f87171" : "#4ade80";
      el.textContent = `${d.present}/${d.registry} · ${d.quarantined}q`;
    } catch (_) {
      dot.style.background = "#64748b";
      el.textContent = "n/a";
    }
  }
  refreshMasterAuditCounter();
  setInterval(refreshMasterAuditCounter, 15000);
})();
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


def discover_units() -> dict[str, str]:
    units: dict[str, str] = {}
    rc, out = run_cmd(
        ["systemctl", "list-units", "--type=service", "--all", "--no-legend", "--no-pager", "synaps*"],
        timeout=3.0,
    )
    if rc == 0 and out:
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0].endswith(".service"):
                u = parts[0]
                key = u[:-8]
                units[key] = u
    for u in SEED_UNITS:
        key = u[:-8]
        units.setdefault(key, u)
    return dict(sorted(units.items()))


def get_psql_base() -> list[str]:
    dsn = os.environ.get("SYNAPS_PG_DSN", "").strip()
    if not dsn:
        env_file = Path("/etc/synapsbrain/brain.env")
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if line.startswith("SYNAPS_PG_DSN="):
                    dsn = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if dsn:
        return ["psql", "-w", dsn, "-t", "-A", "-c"]
    return ["runuser", "-u", "postgres", "--", "psql", "-w", "-d", "synaps_brain", "-t", "-A", "-c"]


def discover_brain_db() -> Path | None:
    env_db = os.environ.get("SYNAPS_BRAIN_DB")
    if env_db and Path(env_db).exists():
        return Path(env_db)
    if not BRAIN_DIR.exists():
        return None
    for candidate in (BRAIN_DIR / "data" / "synaps_brain.db", BRAIN_DIR / "synaps_brain.db"):
        if candidate.exists():
            return candidate
    return None


def collect_brain_stats() -> dict[str, Any]:
    db_path = discover_brain_db()
    if not db_path:
        return {"db_path": None, "tables": {}}
    tables_out: dict[str, int] = {}
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0) as conn:
            cur = conn.cursor()
            rows = cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name LIMIT 12"
            ).fetchall()
            for (name,) in rows:
                try:
                    tables_out[name] = int(cur.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
                except Exception:
                    tables_out[name] = -1
    except Exception as exc:
        return {"db_path": str(db_path), "error": str(exc), "tables": {}}
    return {"db_path": str(db_path), "tables": tables_out}


def collect_postgres_stats() -> dict[str, Any] | None:
    psql_base = get_psql_base()
    rc_sz, out_sz = run_cmd(psql_base + ["SELECT pg_database_size(current_database());"], timeout=3.0)
    if rc_sz != 0 or not out_sz:
        return None
    try:
        db_bytes = int(out_sz.splitlines()[-1].strip())
    except Exception:
        return None

    target_tables = [
        "loops", "pattern_candidates", "pattern_scores", "brain_decisions",
        "loop_links_v2", "dsp_module_registry", "orders", "products", "support_tickets", "audit_log",
    ]
    rc_tb, out_tb = run_cmd(
        psql_base + ["SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;"],
        timeout=3.0,
    )
    existing = set(out_tb.splitlines()) if rc_tb == 0 else set()
    chosen = [t for t in target_tables if t in existing] or sorted(existing)[:12]
    counts: dict[str, int] = {}
    for t in chosen:
        rc_c, out_c = run_cmd(psql_base + [f'SELECT count(*) FROM public."{t}";'], timeout=2.5)
        if rc_c == 0 and out_c:
            try:
                counts[t] = int(out_c.splitlines()[-1].strip())
            except Exception:
                pass
    return {"backend": "postgres", "db_bytes": db_bytes, "db_size_gb": round(db_bytes / (1024**3), 2), "tables": counts}


def collect_worker_eval() -> dict[str, Any]:
    rc, out = run_cmd(
        ["journalctl", "-u", "synapsbrain-worker.service", "-n", "160", "--no-pager"],
        timeout=3.0,
    )
    if rc != 0 or not out:
        return {}
    last: dict[str, Any] = {}
    for line in out.splitlines():
        s = line.strip()
        for key in ("seed", "role", "pattern_sig", "reward"):
            m = re.search(rf'"{key}"\s*:\s*([^,\s]+)', s)
            if m:
                raw = m.group(1).strip('"')
                if key in ("role", "pattern_sig"):
                    last[key] = raw
                else:
                    try:
                        last[key] = float(raw) if "." in raw else int(raw)
                    except ValueError:
                        pass
        for metric in ("rms", "peak", "sub_energy", "spectral_centroid", "onset_density"):
            m = re.search(rf'"{metric}"\s*:\s*([0-9.eE+-]+)', s)
            if m:
                try:
                    last[metric] = float(m.group(1))
                except ValueError:
                    pass
        if '"clipping"' in s:
            last["clipping"] = "true" in s.lower()
    return last


def collect_detail_catalog() -> dict[str, Any]:
    psql_base = get_psql_base()
    schemas: list[str] = []
    schema_counts: dict[str, int] = {}
    rc, out = run_cmd(
        psql_base + [
            "SELECT table_schema, count(*) FROM information_schema.tables "
            "WHERE table_schema NOT IN ('pg_catalog','information_schema') "
            "GROUP BY table_schema ORDER BY table_schema;"
        ],
        timeout=3.0,
    )
    if rc == 0 and out:
        for line in out.splitlines():
            if "|" in line:
                sch, cnt = line.split("|", 1)
                schemas.append(sch.strip())
                schema_counts[sch.strip()] = int(cnt.strip() or 0)

    brain_tables: list[dict[str, Any]] = []
    tensor_tables: list[dict[str, Any]] = []
    rc2, out2 = run_cmd(
        psql_base + [
            "SELECT n.nspname, c.relname, COALESCE(s.n_live_tup, 0) "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "LEFT JOIN pg_stat_user_tables s ON s.relid = c.oid "
            "WHERE c.relkind IN ('r','p') AND n.nspname NOT IN ('pg_catalog','information_schema') "
            "ORDER BY n.nspname, c.relname LIMIT 120;"
        ],
        timeout=3.0,
    )
    if rc2 == 0 and out2:
        for line in out2.splitlines():
            parts = line.split("|")
            if len(parts) == 3:
                sch, tbl, rows = parts[0].strip(), parts[1].strip(), parts[2].strip()
                item = {"schema": sch, "table": tbl, "rows": int(rows or 0)}
                brain_tables.append(item)
                if sch == "tensors" or "tensor" in tbl:
                    tensor_tables.append(item)

    dsp_modules: list[dict[str, Any]] = []
    bundle_count = 0
    if DSP_DIR.exists():
        bundle_count = len(list(DSP_DIR.rglob("*.synapsdsp")))
        for so in sorted(DSP_DIR.rglob("*.so")):
            try:
                kb = round(so.stat().st_size / 1024, 1)
            except OSError:
                kb = 0.0
            dsp_modules.append({"name": so.stem, "path": str(so), "kb": kb})

    registry_count = None
    audit_runs = None
    rc3, out3 = run_cmd(
        psql_base + [
            "SELECT COALESCE((SELECT count(*) FROM public.dsp_module_registry), -1), "
            "COALESCE((SELECT count(*) FROM dsp_audit.audit_runs), -1);"
        ],
        timeout=3.0,
    )
    if rc3 == 0 and out3:
        parts = out3.splitlines()[-1].split("|")
        if len(parts) == 2:
            registry_count = int(parts[0]) if int(parts[0]) >= 0 else None
            audit_runs = int(parts[1]) if int(parts[1]) >= 0 else None

    return {
        "schemas": schemas,
        "schema_table_counts": schema_counts,
        "brain_tables": brain_tables,
        "tensor_tables": tensor_tables,
        "tensor_summary": {
            "tables": len(tensor_tables),
            "total_rows": sum(x["rows"] for x in tensor_tables),
        },
        "dsp_path": str(DSP_DIR),
        "dsp_so_count": len(dsp_modules),
        "dsp_bundle_count": bundle_count,
        "dsp_registry_count": registry_count,
        "dsp_audit_runs": audit_runs,
        "dsp_modules": dsp_modules,
    }


def collect_modules() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    names = list(dict.fromkeys(
        MODULES + sorted(
            d.name for d in OPT_ROOT.iterdir()
            if d.is_dir() and d.name.startswith("synaps")
        )
    )) if OPT_ROOT.exists() else MODULES
    for name in names:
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


def collect_status() -> dict[str, Any]:
    units_map = discover_units()
    units_out: dict[str, Any] = {}
    for key, unit in units_map.items():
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

    load1, _, _ = os.getloadavg()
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

    dsp_bundles = len(list(DSP_DIR.rglob("*.synapsdsp"))) if DSP_DIR.exists() else 0
    dsp_so_modules = len(list(DSP_DIR.rglob("*.so"))) if DSP_DIR.exists() else 0

    return {
        "units": units_out,
        "ports": ports_out,
        "brain": collect_postgres_stats() or collect_brain_stats(),
        "modules": collect_modules(),
        "host_info": {
            "lxc": "audio",
            "ip": "10.1.1.190",
            "load1": round(load1, 2),
            "mem_pct": mem_pct,
            "cpus": os.cpu_count() or 1,
        },
        "manifests": {"synapsdsp_bundles": dsp_bundles, "synapsdsp_so_modules": dsp_so_modules},
    }


def handle_unit_action(key: str, action: str) -> tuple[int, dict[str, Any]]:
    units_map = discover_units()
    if key not in units_map or action not in {"start", "stop", "restart"}:
        return 400, {"error": "invalid unit or action"}
    unit = units_map[key]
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
            self._send_json(200, collect_postgres_stats() or collect_brain_stats())
        elif parsed.path == "/api/dsp-audit-summary":
            import urllib.request, json as _json
            try:
                with urllib.request.urlopen("http://127.0.0.1:8099/api/dsp-audit?filter_mode=all", timeout=1.5) as resp:
                    data = _json.loads(resp.read().decode("utf-8"))
                c = data.get("counts") or {}
                payload = {
                    "ok": True,
                    "source": data.get("source") or "pg",
                    "present": c.get("present_bundles", 0),
                    "registry": c.get("registry_keys", 0),
                    "quarantined": c.get("quarantined", 0),
                    "missing": c.get("missing_non_banned", 0),
                    "href": "http://10.1.1.190:8099/#dsp-audit",
                }
            except Exception:
                payload = {
                    "ok": False,
                    "source": "offline",
                    "present": 0,
                    "registry": 0,
                    "quarantined": 0,
                    "missing": 0,
                    "href": "http://10.1.1.190:8099/#dsp-audit",
                }
            body = _json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        elif parsed.path == "/api/detail":
            self._send_json(200, {"worker_eval": collect_worker_eval(), "catalog": collect_detail_catalog()})
        elif parsed.path == "/api/log":
            units_map = discover_units()
            unit = "synapsbrain-worker.service"
            if "unit=" in parsed.query:
                unit = parsed.query.split("unit=", 1)[1].split("&", 1)[0]
            if unit not in set(units_map.values()):
                self.send_response(400)
                self.end_headers()
                return
            _, out = run_cmd(["journalctl", "-u", unit, "-n", "90", "--no-pager"], timeout=5.0)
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
