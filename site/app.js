// Renders every chart and table from data/results.json. Vanilla JS + inline SVG, no dependencies.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const ORDER = ["savant14", "dsflash41", "inkling"];
  const KEY_TASKS = ["l4_constraint_roster", "l5_motor_sql", "l5_inventario_evolutivo", "l5_migracion_crm",
    "l7_nombres_indescubribles", "l7_fx_intermitente", "l7_limpieza_contradictoria", "l7_test_colgado"];
  const LEVELS = ["L3", "L4", "L5", "L6", "L7"];
  const $ = (s) => document.querySelector(s);
  let D, lang, M;

  // ---------- language & formatting ----------
  const store = (k, v) => { try { v === undefined ? (v = localStorage.getItem(k)) : localStorage.setItem(k, v); } catch (e) { v = null; } return v; };
  const qlang = new URLSearchParams(location.search).get("lang");
  lang = (qlang in I18N && qlang) || store("lang") || ((navigator.language || "en").toLowerCase().startsWith("es") ? "es" : "en");
  const T = (k) => (I18N[lang][k] ?? I18N.en[k] ?? k);
  const nf = (v, d = 0) => new Intl.NumberFormat(lang, { minimumFractionDigits: d, maximumFractionDigits: d }).format(v);
  const usd = (v, d = 2) => lang === "es" ? `${nf(v, d)} $` : `$${nf(v, d)}`;
  const dur = (s) => s < 10 ? `${nf(s, 1)} s` : s < 90 ? `${nf(s)} s` : s < 600 ? `${nf(s / 60, 1)} min` : s < 5400 ? `${nf(s / 60)} min` : `${nf(s / 3600, 1)} h`;
  const ktok = (v) => v >= 1e6 ? `${nf(v / 1e6, 1)}M` : `${nf(v / 1e3)}K`;
  const fill = (s, vars) => s.replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
  const color = (m) => `var(--${m})`;
  const median = (xs) => { const a = [...xs].sort((x, y) => x - y), n = a.length; return n % 2 ? a[(n - 1) / 2] : (a[n / 2 - 1] + a[n / 2]) / 2; };

  // ---------- svg helpers ----------
  function svg(w, h, label) {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", `0 0 ${w} ${h}`);
    s.setAttribute("width", w); s.setAttribute("height", h);
    s.setAttribute("role", "img"); s.setAttribute("aria-label", label || "");
    return s;
  }
  function add(p, tag, attrs = {}, text) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) if (v !== undefined) e.setAttribute(k, v);
    if (text !== undefined) e.textContent = text;
    p.appendChild(e); return e;
  }
  // horizontal bar anchored at x0 with a 4px rounded data end
  function hbar(x0, y, w, h) {
    const r = Math.min(4, w / 2, h / 2);
    return `M${x0},${y}H${x0 + w - r}Q${x0 + w},${y} ${x0 + w},${y + r}V${y + h - r}Q${x0 + w},${y + h} ${x0 + w - r},${y + h}H${x0}Z`;
  }
  function legend(models = ORDER) {
    const d = document.createElement("div"); d.className = "legend";
    d.innerHTML = models.map((m) => `<span><i class="sw sw-${m}"></i>${M[m].short}</span>`).join("");
    return d;
  }
  function figure(id, models) {
    const f = $(id); f.innerHTML = "";
    if (models) f.appendChild(legend(models));
    return f;
  }
  const width = (f) => Math.max(300, f.clientWidth || 900);
  function caption(f, key) { const c = document.createElement("figcaption"); c.className = "caption"; c.textContent = T(key); f.appendChild(c); }

  // ---------- tooltip ----------
  const tip = $("#tip");
  function showTip(e, html) {
    tip.innerHTML = html; tip.hidden = false;
    const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
    const y = e.clientY + 16 + tip.offsetHeight > window.innerHeight ? e.clientY - tip.offsetHeight - 10 : e.clientY + 16;
    tip.style.left = `${Math.max(8, x)}px`; tip.style.top = `${y}px`;
  }
  document.addEventListener("pointermove", (e) => {
    const t = e.target.closest && e.target.closest("[data-tip]");
    t ? showTip(e, t.getAttribute("data-tip")) : (tip.hidden = true);
  });
  document.addEventListener("pointerdown", (e) => {
    const t = e.target.closest && e.target.closest("[data-tip]");
    t ? showTip(e, t.getAttribute("data-tip")) : (tip.hidden = true);
  });
  window.addEventListener("scroll", () => (tip.hidden = true), { passive: true });

  // ---------- generic grouped horizontal bars ----------
  // groups: [{label, vals: {model: number}, text: {model: string}, tip: {model: html}}]
  function hGrouped(f, groups, { models = ORDER, left = 64, right = 92, barH = 13, max, label }) {
    const W = width(f), gap = 3, groupGap = 16, top = 4;
    const gh = models.length * (barH + gap) - gap;
    const H = top + groups.length * (gh + groupGap);
    const mx = max || Math.max(...groups.flatMap((g) => models.map((m) => g.vals[m] || 0)));
    const x = (v) => (v / mx) * (W - left - right);
    const s = svg(W, H, label);
    groups.forEach((g, i) => {
      const y0 = top + i * (gh + groupGap);
      add(s, "text", { x: left - 10, y: y0 + gh / 2 + 4, "text-anchor": "end", class: "axis-label" }, g.label);
      models.forEach((m, j) => {
        const v = g.vals[m]; if (v == null) return;
        const y = y0 + j * (barH + gap), w = Math.max(1, x(v));
        add(s, "path", { d: hbar(left, y, w, barH), class: "bar", style: `fill:${color(m)};transition-delay:${(i * models.length + j) * 35}ms` });
        add(s, "text", { x: left + w + 6, y: y + barH - 2, class: "val" }, g.text[m]);
        add(s, "rect", { x: 0, y: y - 1, width: W, height: barH + 2, class: "hit", "data-tip": g.tip[m] });
      });
    });
    add(s, "line", { x1: left, x2: left, y1: 0, y2: H - groupGap + 4, class: "base" });
    f.appendChild(s);
  }

  // ---------- sections ----------
  function vars() {
    const t = D.totals, L = D.latency;
    const others = (t.dsflash41.llm_h + t.inkling.llm_h) / 2;
    return {
      wait_ratio: nf(t.savant14.llm_h / others, 1), ttft_max: dur(L.savant14.ttft_max),
      sav_cost: usd(t.savant14.cost), ds_cost: usd(t.dsflash41.cost), ink_cost: usd(t.inkling.cost),
      sav_ttft50: dur(L.savant14.ttft["50"]), sav_ttft90: dur(L.savant14.ttft["90"]),
      sav_llm: `${nf(t.savant14.llm_h, 1)} h`, ds_llm: `${nf(t.dsflash41.llm_h, 1)} h`, ink_llm: `${nf(t.inkling.llm_h, 1)} h`,
      ds_ttftmax: dur(L.dsflash41.ttft_max), ink_ttftmax: dur(L.inkling.ttft_max),
      sav_req: nf(t.savant14.requests), sav_score: nf(t.savant14.mean_score, 3), ds_score: nf(t.dsflash41.mean_score, 3), sav_pass: t.savant14.passed, ds_pass: t.dsflash41.passed, ink_pass: t.inkling.passed,
    };
  }

  function receipt() {
    const t = D.totals, L = D.latency;
    const rows = [
      ["r_passed", (m) => t[m].passed, (v) => `${v} / ${t.savant14.runs}`, "max"],
      ["r_score", (m) => t[m].mean_score, (v) => nf(v, 3), "max"],
      ["r_cost", (m) => t[m].cost, (v) => usd(v), "min"],
      ["r_llm", (m) => t[m].llm_h, (v) => `${nf(v, 1)} h`, "min"],
      ["r_ttft", (m) => L[m].ttft["50"], (v, m) => `${dur(v)} / ${dur(L[m].ttft["90"])}`, "min"],
      ["r_tokens", (m) => t[m].prompt_tokens, (v) => ktok(v), "min"],
    ];
    let h = `<table><thead><tr><th>${T("r_metric")}</th>${ORDER.map((m) =>
      `<th><span class="head-model"><i class="sw sw-${m}"></i>${M[m].short}</span></th>`).join("")}</tr></thead><tbody>`;
    for (const [k, get, fmt, best] of rows) {
      const vs = ORDER.map(get), b = best === "max" ? Math.max(...vs) : Math.min(...vs);
      h += `<tr><td>${T(k)}</td>${ORDER.map((m, i) => `<td class="mono${vs[i] === b ? " best" : ""}">${fmt(vs[i], m)}</td>`).join("")}</tr>`;
    }
    $("#receipt").innerHTML = h + "</tbody></table>";
    const lt = $("#legend-top"); lt.innerHTML = ""; lt.appendChild(legend());
    lt.querySelectorAll("span").forEach((s, i) => {
      const m = D.models[i];
      s.insertAdjacentHTML("beforeend", ` <span class="muted small">· ${m.served} · ${m.date}</span>`);
    });
  }

  function accChart() {
    const f = figure("#acc-chart", ORDER);
    const W = width(f), left = 44, right = 20, top = 8, rowH = 38, bottom = 28;
    const H = top + LEVELS.length * rowH + bottom, lo = 0.85, hi = 1.0;
    const x = (v) => left + ((v - lo) / (hi - lo)) * (W - left - right);
    const s = svg(W, H, T("acc_title"));
    for (let v = lo; v <= hi + 1e-9; v += 0.05) {
      add(s, "line", { x1: x(v), x2: x(v), y1: top, y2: H - bottom, class: "grid" });
      add(s, "text", { x: x(v), y: H - 8, "text-anchor": "middle" }, nf(v, 2));
    }
    LEVELS.forEach((lv, i) => {
      const yc = top + i * rowH + rowH / 2;
      add(s, "text", { x: left - 10, y: yc + 4, "text-anchor": "end", class: "axis-label" }, lv);
      add(s, "line", { x1: left, x2: W - right, y1: yc, y2: yc, class: "grid" });
      ORDER.forEach((m, j) => {
        const r = D.levels.find((l) => l.level === lv && l.model === m);
        const cy = yc + (j - 1) * 9, cx = x(Math.max(lo, r.mean_score));
        add(s, "circle", { cx, cy, r: 5.5, class: "dot", style: `fill:${color(m)};stroke:var(--paper);stroke-width:2;transition-delay:${(i * 3 + j) * 60}ms` });
        add(s, "circle", { cx, cy, r: 11, class: "hit",
          "data-tip": `<b>${M[m].short} · ${lv}</b><br>${T("tt_mean")} ${nf(r.mean_score, 3)}<br>${T("tt_passed")} ${r.passed}/${r.runs}` });
      });
    });
    f.appendChild(s);
  }

  function timeChart() {
    const f = figure("#time-chart", ORDER);
    const groups = LEVELS.map((lv) => {
      const g = { label: lv, vals: {}, text: {}, tip: {} };
      for (const m of ORDER) {
        const r = D.levels.find((l) => l.level === lv && l.model === m);
        g.vals[m] = r.wall_p50; g.text[m] = dur(r.wall_p50);
        g.tip[m] = `<b>${M[m].short} · ${lv}</b><br>p50 ${dur(r.wall_p50)} · p90 ${dur(r.wall_p90)}<br>${r.runs} ${T("tt_runs")}`;
      }
      return g;
    });
    hGrouped(f, groups, { label: T("time_title") });
  }

  function latStats() {
    const L = D.latency;
    const tiles = [
      ["st_ttft50", (m) => dur(L[m].ttft["50"])], ["st_ttft90", (m) => dur(L[m].ttft["90"])],
      ["st_ttftmax", (m) => dur(L[m].ttft_max)], ["st_over", (m) => nf(L[m].ttft_over_300)],
      ["st_tps", (m) => nf(L[m].tps_after_first_token_p50)],
    ];
    $("#lat-stats").innerHTML = tiles.map(([k, f]) => `<div class="stat"><div class="k"><i class="sw sw-savant14"></i>${T(k)}</div>
      <div class="v">${f("savant14")}</div><div class="s">${M.dsflash41.short} ${f("dsflash41")} · ${M.inkling.short} ${f("inkling")}</div></div>`).join("");
  }

  function ttftChart() {
    const f = figure("#ttft-chart", ORDER);
    const lab = (b) => b.hi > 1e8 ? `≥ ${b.lo / 60} min` : b.hi <= 60 ? `${b.lo}–${b.hi} s` : `${b.lo / 60}–${b.hi / 60} min`;
    const bins = D.latency.savant14.ttft_hist;
    const groups = bins.map((b, i) => {
      const g = { label: lab(b), vals: {}, text: {}, tip: {} };
      for (const m of ORDER) {
        const h = D.latency[m].ttft_hist[i], tot = D.latency[m].requests, p = (100 * h.n) / tot;
        g.vals[m] = p; g.text[m] = h.n ? `${nf(p, p < 1 ? 1 : 0)} %` : "";
        g.tip[m] = `<b>${M[m].short} · ${lab(b)}</b><br>${nf(h.n)} / ${nf(tot)} ${T("tt_requests")}`;
      }
      return g;
    });
    hGrouped(f, groups, { left: 92, barH: 11, label: T("wait_title") });
    caption(f, "ttft_caption");
  }

  function sseChart() {
    const f = figure("#sse-chart");
    const ev = D.sse_probe.events, rows = ["empty", "keepalive", "content", "reasoning"];
    const W = width(f), narrow = W < 560, left = narrow ? 4 : 180, right = 16, top = 6, rowH = narrow ? 44 : 30, bottom = 28;
    const H = top + rows.length * rowH + bottom, tmax = Math.ceil(Math.max(...ev.map((e) => e[0])) + 1);
    const x = (t) => left + (t / tmax) * (W - left - right);
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "play"; btn.id = "sse-play"; btn.textContent = T("play");
    btn.addEventListener("click", () => playSse(s, x, tmax, ev, btn));
    f.appendChild(btn);
    const s = svg(W, H, T("sse_title"));
    for (let t = 0; t <= tmax; t += 5) {
      add(s, "line", { x1: x(t), x2: x(t), y1: top, y2: H - bottom, class: "grid" });
      add(s, "text", { x: x(t), y: H - 8, "text-anchor": "middle" }, `${t} s`);
    }
    rows.forEach((k, i) => {
      const n = ev.filter((e) => e[1] === k).length, yc = top + i * rowH + rowH / 2 + (narrow ? 7 : 0);
      if (narrow) add(s, "text", { x: left, y: yc - 14 }, `${T("ev_" + k)} (${n})`);
      else add(s, "text", { x: left - 10, y: yc + 4, "text-anchor": "end" }, `${T("ev_" + k)} (${n})`);
      const c = k === "content" ? color("savant14") : k === "reasoning" ? "var(--ink)" : "var(--ink-3)";
      const h = k === "reasoning" || k === "keepalive" ? 20 : 12;
      ev.filter((e) => e[1] === k).forEach(([t]) => {
        add(s, "line", { x1: x(t), x2: x(t), y1: yc - h / 2, y2: yc + h / 2, class: "ev", "data-t": t, style: `stroke:${c};stroke-width:${h > 12 ? 3 : 1.5}` });
        add(s, "rect", { x: x(t) - 4, y: yc - 12, width: 8, height: 24, class: "hit", "data-tip": `${T("ev_" + k)} · ${nf(t, 2)} s` });
      });
    });
    const first = ev.find((e) => e[1] === "content");
    if (first) {
      add(s, "line", { x1: x(first[0]), x2: x(first[0]), y1: top, y2: H - bottom, style: "stroke:var(--ink-2);stroke-dasharray:3 3" });
    }
    add(s, "line", { x1: x(0), x2: x(0), y1: top, y2: H - bottom, class: "cursor", style: `stroke:${color("savant14")};stroke-width:2` });
    add(s, "text", { x: W - right, y: H - bottom - 6, "text-anchor": "end", class: "clock" }, "");
    f.appendChild(s);
    caption(f, "sse_caption");
  }

  function playSse(s, x, tmax, ev, btn) {
    const evs = [...s.querySelectorAll(".ev")], cur = s.querySelector(".cursor"), clock = s.querySelector(".clock");
    const first = (ev.find((e) => e[1] === "content") || [tmax])[0], last = ev[ev.length - 1][0];
    evs.forEach((e) => e.classList.remove("on"));
    s.classList.add("playing"); btn.disabled = true; btn.textContent = T("playing");
    const start = performance.now();
    const step = (now) => {
      const t = Math.max(0, Math.min((now - start) / 1000, tmax));
      evs.forEach((e) => { if (+e.dataset.t <= t) e.classList.add("on"); });
      cur.setAttribute("x1", x(t)); cur.setAttribute("x2", x(t));
      clock.textContent = `${nf(t, 1)} s · ${T(t < first ? "ph_think" : t < last ? "ph_answer" : "ph_done")}`;
      if (t < tmax) requestAnimationFrame(step);
      else setTimeout(() => { s.classList.remove("playing"); btn.disabled = false; btn.textContent = T("play"); }, 2500);
    };
    requestAnimationFrame(step);
  }

  function l6Rows() {
    const by = {};
    for (const r of D.l6) if (r.task.startsWith("l6_A_")) (by[r.task] ||= {})[r.model] = [...((by[r.task] || {})[r.model] || []), r];
    return Object.entries(by).map(([task, ms]) => ({
      task, size: median(Object.values(ms).flat().map((r) => r.peak_prompt)),
      m: Object.fromEntries(ORDER.map((m) => [m, { ttft: median(ms[m].map((r) => r.ttft_first)), score: ms[m].reduce((a, r) => a + r.score, 0) / ms[m].length, reps: ms[m] }])),
    })).sort((a, b) => a.size - b.size);
  }

  function ctxChart() {
    const f = figure("#ctx-chart", ORDER), rows = l6Rows();
    const W = width(f), left = 56, right = 20, top = 10, bottom = 30, H = 300;
    const lx = (v) => Math.log10(v), x0 = lx(50e3), x1 = lx(1.1e6), y0 = lx(1), y1 = lx(1000);
    const x = (v) => left + ((lx(v) - x0) / (x1 - x0)) * (W - left - right);
    const y = (v) => H - bottom - ((lx(v) - y0) / (y1 - y0)) * (H - top - bottom);
    const s = svg(W, H, T("ctx_title"));
    for (const v of [1, 10, 60, 600]) {
      add(s, "line", { x1: left, x2: W - right, y1: y(v), y2: y(v), class: "grid" });
      add(s, "text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, v < 60 ? `${v} s` : `${v / 60} min`);
    }
    for (const v of [64e3, 128e3, 256e3, 512e3, 1e6]) {
      add(s, "line", { x1: x(v), x2: x(v), y1: top, y2: H - bottom, class: "grid" });
      add(s, "text", { x: x(v), y: H - 8, "text-anchor": "middle" }, ktok(v));
    }
    for (const m of ORDER) {
      add(s, "polyline", { points: rows.map((r) => `${x(r.size)},${y(r.m[m].ttft)}`).join(" "), pathLength: 1, class: "trend", style: `fill:none;stroke:${color(m)};stroke-width:2` });
      for (const r of rows) {
        const cx = x(r.size), cy = y(r.m[m].ttft);
        add(s, "circle", { cx, cy, r: 4.5, class: "dot", style: `fill:${color(m)};stroke:var(--paper);stroke-width:2` });
        add(s, "circle", { cx, cy, r: 10, class: "hit", "data-tip": `<b>${M[m].short} · ${ktok(r.size)}</b><br>${T("tt_median")} ${dur(r.m[m].ttft)}<br>${r.m[m].reps.map((x) => dur(x.ttft_first)).join(" · ")}<br>${T("tt_mean")} ${nf(r.m[m].score, 2)}` });
      }
    }
    f.appendChild(s);
    caption(f, "ctx_caption");
    $("#ctx-table").innerHTML = `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>${T("size")}</th>${ORDER.map((m) =>
      `<th class="num"><span class="head-model"><i class="sw sw-${m}"></i>${M[m].short}</span></th>`).join("")}</tr></thead><tbody>${rows.map((r) =>
      `<tr><td class="mono">${ktok(r.size)}</td>${ORDER.map((m) => `<td class="num">${nf(r.m[m].score, 2)} · ${dur(r.m[m].ttft)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  function chips(v) {
    if (!v) return "";
    return `<div class="reps">${v.scores.map((sc, i) => {
      const c = sc >= 0.999 ? "pass" : sc > 0 ? "partial" : "fail", ic = { pass: "✓", partial: "◐", fail: "✗" }[c];
      return `<span class="rep ${c}" data-tip="${nf(sc, 3)}${v.timeouts[i] ? " · timeout" : ""}"><span class="ic">${ic}</span> <span class="t">${dur(v.walls[i])}${v.timeouts[i] ? " ⏱" : ""}</span></span>`;
    }).join("")}</div>`;
  }
  function taskTable(tasks, withNotes) {
    return `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>${T("th_task")}</th>${ORDER.map((m) =>
      `<th><span class="head-model"><i class="sw sw-${m}"></i>${M[m].short}</span></th>`).join("")}</tr></thead><tbody>${tasks.map((t) =>
      `<tr data-level="${t.level}"><td><div class="task">${t.task}</div>${withNotes && I18N.en["note_" + t.task] ? `<div class="note">${T("note_" + t.task)}</div>` : ""}</td>${ORDER.map((m) =>
        `<td>${chips(t.models[m])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  function tasks() {
    $("#key-tasks").innerHTML = taskTable(KEY_TASKS.map((k) => D.tasks.find((t) => t.task === k)), true);
    $("#task-filter").innerHTML = ["all", ...LEVELS].map((l) =>
      `<button type="button" class="chip${l === lvFilter ? " on" : ""}" data-lv="${l}">${l === "all" ? T("filter_all") : l}</button>`).join("");
    $("#all-tasks").innerHTML = taskTable(D.tasks.filter((t) => lvFilter === "all" || t.level === lvFilter), true);
  }
  let lvFilter = "all";
  $("#task-filter").addEventListener("click", (e) => {
    const b = e.target.closest(".chip"); if (!b) return;
    lvFilter = b.dataset.lv; tasks();
  });

  function tldr(v) {
    const t = D.totals, L = D.latency, sw = `<i class="sw sw-savant14"></i>`;
    const tiles = [
      ["tl_pass", `${t.savant14.passed}/80`, `${M.dsflash41.short} ${t.dsflash41.passed} · ${M.inkling.short} ${t.inkling.passed}`],
      ["tl_cost", usd(t.savant14.cost), `${M.dsflash41.short} ${usd(t.dsflash41.cost)} · ${M.inkling.short} ${usd(t.inkling.cost)}`],
      ["tl_wait", `${v.wait_ratio}×`, fill(T("tl_wait_s"), v)],
      ["tl_silence", dur(L.savant14.ttft_max), fill(T("tl_silence_s"), v)],
    ];
    $("#tldr").innerHTML = tiles.map(([k, val, sub]) =>
      `<div class="stat"><div class="k">${sw}${T(k)}</div><div class="v">${val}</div><div class="s">${sub}</div></div>`).join("");
  }

  function cost() {
    const f = figure("#cost-chart", ORDER);
    const groups = LEVELS.map((lv) => {
      const g = { label: lv, vals: {}, text: {}, tip: {} };
      for (const m of ORDER) {
        const r = D.levels.find((l) => l.level === lv && l.model === m);
        g.vals[m] = r.prompt_per_run; g.text[m] = ktok(r.prompt_per_run);
        g.tip[m] = `<b>${M[m].short} · ${lv}</b><br>${ktok(r.prompt_per_run)} prompt · ${ktok(r.output_per_run)} out<br>${usd(r.cost_per_run, 4)} / run`;
      }
      return g;
    });
    hGrouped(f, groups, { label: T("cost_title") });
    caption(f, "cost_caption");
    let h = `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>${T("th_level")}</th><th></th><th class="num">${T("th_cost_run")}</th><th class="num">${T("th_prompt_run")}</th><th class="num">${T("th_tools_run")}</th></tr></thead><tbody>`;
    for (const lv of LEVELS) ORDER.forEach((m, i) => {
      const r = D.levels.find((l) => l.level === lv && l.model === m);
      h += `<tr>${i === 0 ? `<td rowspan="3" class="mono">${lv}</td>` : ""}<td><span class="head-model"><i class="sw sw-${m}"></i>${M[m].short}</span></td><td class="num">${usd(r.cost_per_run, 4)}</td><td class="num">${ktok(r.prompt_per_run)}</td><td class="num">${nf(r.tools_per_run, 1)}</td></tr>`;
    });
    $("#cost-table").innerHTML = h + "</tbody></table></div>";
  }

  function issues(v) {
    const ev = {
      i1: D.stalls.map((s) => `${s.run_id} · ${nf(s.dur, 1)} s${s.excluded ? " · excluded" : ""}`).join("<br>"),
      i2: "results/proxy.jsonl · results/sse_probe/",
      i3: "results/effort_probe.jsonl",
      i4: "results/proxy.jsonl",
      i5: "",
    };
    $("#issues").innerHTML = ["i1", "i2", "i3", "i4", "i5"].map((k) =>
      `<li><b>${T(k + "_t")}</b>${fill(T(k + "_d"), v)}${ev[k] ? `<div class="ev">${ev[k]}</div>` : ""}</li>`).join("");
  }

  function hourChart() {
    const f = figure("#hour-chart");
    const groups = D.ttft_by_hour.map((h) => ({
      label: `${h.hour_cet}:00`, vals: { savant14: h.ttft_p50 },
      text: { savant14: `${dur(h.ttft_p50)} · ${ktok(h.prompt_p50)} tok` },
      tip: { savant14: `<b>${h.hour_cet}:00–${h.hour_cet + 1}:00</b><br>p50 ${dur(h.ttft_p50)} · p90 ${dur(h.ttft_p90)}<br>${h.n} ${T("tt_requests")} · prompt p50 ${ktok(h.prompt_p50)}` },
    }));
    hGrouped(f, groups, { models: ["savant14"], left: 56, right: 132, barH: 14, label: T("hour_title") });
    caption(f, "hour_caption");
  }

  function lists(v) {
    $("#takeaways").innerHTML = ["t1", "t2", "t3", "t4", "t5", "t6"].map((k) => `<li>${fill(T(k), v)}</li>`).join("");
    $("#method").innerHTML = ["m1", "m2", "m3", "m4", "m5", "m6", "m7"].map((k) => `<li>${T(k)}</li>`).join("");
    $("#caveats").innerHTML = ["c1", "c2", "c3", "c4", "c5"].map((k) => `<li>${T(k)}</li>`).join("");
  }

  // ---------- chrome ----------
  function isDark() {
    const t = document.documentElement.dataset.theme;
    return t ? t === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  }
  function chrome() {
    $("#lang").textContent = T("lang_other");
    $("#theme").textContent = isDark() ? T("theme_light") : T("theme_dark");
  }

  function render() {
    const v = vars();
    document.documentElement.lang = lang;
    document.title = T("doc_title");
    document.querySelectorAll("[data-i18n]").forEach((e) => (e.textContent = fill(T(e.dataset.i18n), v)));
    chrome(); tldr(v); receipt(); accChart(); timeChart(); latStats(); ttftChart(); sseChart(); ctxChart(); tasks(); cost();
    issues(v); hourChart(); lists(v);
    reveal();
  }

  // charts animate in when they scroll into view; the section index follows the reader
  let io;
  function reveal() {
    const figs = document.querySelectorAll(".chart");
    if (!("IntersectionObserver" in window)) return figs.forEach((f) => f.classList.add("in"));
    io ||= new IntersectionObserver((es) => es.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
    }), { threshold: 0.2 });
    figs.forEach((f) => { if (!f.classList.contains("in")) io.observe(f); });
  }
  function spyToc() {
    if (!("IntersectionObserver" in window)) return;
    const links = [...document.querySelectorAll(".toc a")];
    const spy = new IntersectionObserver((es) => es.forEach((e) => {
      if (!e.isIntersecting) return;
      links.forEach((a) => a.classList.toggle("on", a.getAttribute("href") === `#${e.target.id}`));
      const on = links.find((a) => a.classList.contains("on"));
      if (on) { const c = on.parentElement; c.scrollLeft = on.offsetLeft - (c.clientWidth - on.offsetWidth) / 2; }
    }), { rootMargin: "-45% 0px -50% 0px" });
    document.querySelectorAll("section.block").forEach((s) => spy.observe(s));
  }

  const savedTheme = store("theme");
  if (savedTheme) document.documentElement.dataset.theme = savedTheme;
  $("#lang").addEventListener("click", () => { lang = lang === "en" ? "es" : "en"; store("lang", lang); render(); });
  $("#theme").addEventListener("click", () => {
    const t = isDark() ? "light" : "dark";
    document.documentElement.dataset.theme = t; store("theme", t); chrome();
  });
  let rw = 0, lastW = innerWidth;
  window.addEventListener("resize", () => {
    if (innerWidth === lastW) return;
    lastW = innerWidth; clearTimeout(rw); rw = setTimeout(render, 150);
  });

  fetch("data/results.json").then((r) => r.json()).then((d) => {
    D = d; M = Object.fromEntries(d.models.map((m) => [m.key, m]));
    render();
    requestAnimationFrame(spyToc);
  });
})();
