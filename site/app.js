"use strict";

/* Pünktlich: static dashboard. Reads data/dashboard.json (counts only) and does the last bit of
   aggregation in the browser, so every filter combination gives a correct ratio.
   Plain SVG, no libraries, no build step. */

const SVG_NS = "http://www.w3.org/2000/svg";
const $ = (sel, root = document) => root.querySelector(sel);
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const intFmt = new Intl.NumberFormat("en-CH");
const fmtInt = (n) => intFmt.format(n);
const fmtPct = (v) => (v == null ? "n/a" : `${v.toFixed(1)}%`);
const fmtMin = (v) => (v == null ? "n/a" : `${v.toFixed(1)} min`);
const hourLabel = (h) => `${String(h).padStart(2, "0")}:00`;

// Sequential ramp: one hue (blue), steps 100 -> 700 of the reference palette.
const RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"];
const MIN_HOUR_STOPS = 5; // fewer measured stops than this in an hour: leave a gap, not a point
const MIN_CELL_STOPS = 10; // same for heatmap cells
const TOP_N = 15;

const state = { products: new Set(), event: "arrival", minStops: 100, line: null, table: {} };
let META, HOURLY, LINES, LINE_HOURS, ALL_PRODUCTS;
const typeMatch = (p) => !state.products.size || state.products.has(p);

/* ---------- helpers ---------- */

function svg(name, attrs = {}, kids = []) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  for (const kid of [].concat(kids)) node.append(kid);
  return node;
}

function html(name, attrs = {}, kids = []) {
  const node = document.createElement(name);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else node.setAttribute(k, v);
  }
  for (const kid of [].concat(kids)) node.append(kid);
  return node;
}

function toObjects(table) {
  return table.rows.map((row) => Object.fromEntries(table.cols.map((c, i) => [c, row[i]])));
}

function groupBy(items, keyFn) {
  const map = new Map();
  for (const item of items) {
    const k = keyFn(item);
    if (!map.has(k)) map.set(k, []);
    map.get(k).push(item);
  }
  return map;
}

const sumOf = (rows, key) => rows.reduce((a, r) => a + r[key], 0);
function totals(rows) {
  return {
    events: sumOf(rows, "events"),
    cancelled: sumOf(rows, "cancelled"),
    measured: sumOf(rows, "measured"),
    on_time: sumOf(rows, "on_time"),
    late: sumOf(rows, "late"),
    delay_s: sumOf(rows, "delay_s"),
  };
}
const onTimePct = (t) => (t.measured ? (100 * t.on_time) / t.measured : null);
const notOnTimePct = (t) => (t.measured ? 100 - onTimePct(t) : null);
const latePct = (t) => (t.measured ? (100 * t.late) / t.measured : null);
const meanDelayMin = (t) => (t.measured ? t.delay_s / t.measured / 60 : null);
const cancelledPct = (t) => (t.events ? (100 * t.cancelled) / t.events : null);

const isDark = () => window.matchMedia("(prefers-color-scheme: dark)").matches;
const niceCeil = (v, step) => Math.max(step, Math.ceil(v / step) * step);

function filteredHourly() {
  return HOURLY.filter((r) => r.event === state.event && typeMatch(r.product));
}

function scopeText() {
  const what = state.products.size ? [...state.products].sort().join(" + ") : "All transport types";
  return `${what} · ${state.event === "arrival" ? "arrivals" : "departures"}`;
}

/* ---------- tooltip (textContent only: names come from data) ---------- */

const tip = $("#tip");
function showTip(evt, title, rows, note) {
  tip.replaceChildren();
  if (title) tip.append(html("div", { class: "t-title" }, title));
  for (const r of rows) {
    const row = html("div", { class: "t-row" });
    if (r.color) {
      const key = html("span", { class: "t-key" });
      key.style.background = r.color;
      row.append(key);
    }
    row.append(html("span", { class: "t-val" }, r.value), html("span", { class: "t-name" }, r.name));
    tip.append(row);
  }
  if (note) tip.append(html("div", { class: "t-note" }, note));
  tip.hidden = false;
  moveTip(evt);
}
function moveTip(evt) {
  const pad = 14;
  const { width, height } = tip.getBoundingClientRect();
  let x = evt.clientX + pad;
  let y = evt.clientY + pad;
  if (x + width > window.innerWidth - 8) x = evt.clientX - width - pad;
  if (y + height > window.innerHeight - 8) y = evt.clientY - height - pad;
  tip.style.left = `${Math.max(8, x)}px`;
  tip.style.top = `${Math.max(8, y)}px`;
}
const hideTip = () => {
  tip.hidden = true;
};

/* ---------- table view ---------- */

function tableView(columns, rows, note, rowClass) {
  const head = html("tr", {}, columns.map((c) => html("th", { scope: "col" }, c.label)));
  const body = rows.map((r) =>
    html("tr", rowClass && rowClass(r) ? { class: rowClass(r) } : {}, columns.map((c) => {
      const cell = html("td");
      const content = c.render(r);
      cell.append(content);
      return cell;
    })),
  );
  const table = html("table", {}, [html("thead", {}, head), html("tbody", {}, body)]);
  const wrap = html("div", { class: "table-wrap", tabindex: "0", role: "region" }, table);
  wrap.setAttribute("aria-label", "Data table");
  return note ? [wrap, html("p", { class: "hint" }, note)] : [wrap];
}

function emptyState(text) {
  return html("p", { class: "empty" }, text);
}

/* ---------- headline figures ---------- */

function drawKpis() {
  const t = totals(filteredHourly());
  $("#k-ontime").textContent = fmtPct(onTimePct(t));
  $("#k-ontime-note").textContent = t.measured
    ? `${fmtInt(t.measured)} measured stops, delay under ${META.on_time_minutes} min`
    : "no measured stops for this selection";
  $("#k-delay").textContent = fmtMin(meanDelayMin(t));
  $("#k-late-label").textContent = `Late (${META.late_minutes} min or more)`;
  $("#k-late").textContent = fmtPct(latePct(t));
  $("#k-cancel").textContent = fmtPct(cancelledPct(t));
}

/* ---------- transport types side by side ---------- */

function toggleProduct(p) {
  if (p === "all") state.products.clear();
  else if (state.products.has(p)) state.products.delete(p);
  else state.products.add(p);
  if (state.products.size === ALL_PRODUCTS.length) state.products.clear(); // every type = all
  drawChips();
  drawAll();
}

function drawChips() {
  const box = $("#f-types");
  box.replaceChildren();
  const chip = (label, key, pressed) => {
    const b = html("button", { type: "button", class: "chip", "aria-pressed": String(pressed) }, label);
    b.addEventListener("click", () => toggleProduct(key));
    return b;
  };
  box.append(chip("All", "all", !state.products.size));
  for (const p of ALL_PRODUCTS) box.append(chip(p, p, state.products.has(p)));
}

function drawTypes() {
  const body = $("#types-body");
  body.replaceChildren();
  $("#types-sub").textContent =
    `${state.event === "arrival" ? "Arrivals" : "Departures"} · all types are always shown here; select rows to filter everything else`;
  const rows = HOURLY.filter((r) => r.event === state.event);
  const list = [{ name: "All types", key: "all", t: totals(rows) }];
  for (const [p, rs] of [...groupBy(rows, (r) => r.product).entries()].sort()) {
    list.push({ name: p, key: p, t: totals(rs) });
  }
  const cols = [
    { label: "Transport type", render: (r) => {
        const b = html("button", { type: "button", "aria-pressed": String(isSelected(r)) }, r.name);
        b.addEventListener("click", () => toggleProduct(r.key));
        return b;
      } },
    { label: "Measured stops", render: (r) => fmtInt(r.t.measured) },
    { label: "On time", render: (r) => fmtPct(onTimePct(r.t)) },
    { label: "Mean delay", render: (r) => fmtMin(meanDelayMin(r.t)) },
    { label: `Late (${META.late_minutes}+ min)`, render: (r) => fmtPct(latePct(r.t)) },
    { label: "Cancelled", render: (r) => fmtPct(cancelledPct(r.t)) },
  ];
  const isSelected = (r) => (r.key === "all" ? !state.products.size : state.products.has(r.key));
  body.append(...tableView(cols, list, null, (r) => (isSelected(r) ? "is-selected" : "")));
}

/* ---------- 1. on time by hour of day (line) ---------- */

function hourSeries() {
  const byHour = groupBy(filteredHourly(), (r) => r.hour);
  const all = [...byHour.entries()]
    .map(([h, rows]) => {
      const t = totals(rows);
      return { h, v: onTimePct(t), m: t.measured, t };
    })
    .filter((p) => p.m >= MIN_HOUR_STOPS)
    .sort((a, b) => a.h - b.h);

  let line = [];
  if (state.line) {
    const rows = LINE_HOURS.filter((r) => r.line === state.line && r.event === state.event);
    line = [...groupBy(rows, (r) => r.hour).entries()]
      .map(([h, rs]) => {
        const t = { ...totals(rs.map((r) => ({ events: 0, cancelled: 0, ...r }))) };
        return { h, v: onTimePct(t), m: t.measured, t };
      })
      .filter((p) => p.m >= MIN_HOUR_STOPS)
      .sort((a, b) => a.h - b.h);
  }
  return { all, line };
}

function segments(points) {
  const segs = [];
  let cur = [];
  for (const p of points) {
    if (cur.length && p.h !== cur[cur.length - 1].h + 1) {
      segs.push(cur);
      cur = [];
    }
    cur.push(p);
  }
  if (cur.length) segs.push(cur);
  return segs;
}

function drawHours() {
  const body = $("#hours-body");
  const legend = $("#hours-legend");
  const hint = $("#hours-hint");
  body.replaceChildren();
  legend.replaceChildren();
  hint.textContent = "";
  $("#hours-sub").textContent = `${scopeText()} · share of stops under ${META.on_time_minutes} min late`;

  const { all, line } = hourSeries();
  if (!all.length) {
    body.append(emptyState("No measured stops for this selection."));
    return;
  }

  if (state.line) {
    const key = (color, label) => {
      const i = html("i");
      i.style.background = color;
      return html("span", { class: "key" }, [i, label]);
    };
    const clear = html("button", { type: "button", "aria-label": `Stop comparing ${state.line}` }, "×");
    clear.addEventListener("click", () => selectLine(null));
    legend.append(key("var(--context)", "All lines"), html("span", { class: "key" }, [
      key("var(--series-1)", state.line), clear,
    ]));
    if (!line.length) {
      hint.textContent = `No hour-by-hour profile for ${state.line}: it has too few measured stops here, or is not among the busiest lines in the export.`;
    }
  }

  if (state.table.hours) {
    const byH = new Map(line.map((p) => [p.h, p]));
    const cols = [
      { label: "Hour", render: (p) => hourLabel(p.h) },
      { label: "On time", render: (p) => fmtPct(p.v) },
      { label: "Mean delay", render: (p) => fmtMin(meanDelayMin(p.t)) },
      { label: "Measured stops", render: (p) => fmtInt(p.m) },
    ];
    if (state.line) {
      cols.push({ label: `${state.line}: on time`, render: (p) => fmtPct(byH.get(p.h)?.v ?? null) });
    }
    body.append(...tableView(cols, all));
    return;
  }

  const W = Math.max(280, body.clientWidth);
  const H = 280;
  const m = { l: 46, r: 18, t: 12, b: 30 };
  const iw = W - m.l - m.r;
  const ih = H - m.t - m.b;

  const values = [...all, ...line].map((p) => p.v);
  const lo = Math.max(0, Math.floor((Math.min(...values) - 5) / 5) * 5);
  const hi = Math.max(...values) > 96 ? 100 : Math.min(100, Math.ceil((Math.max(...values) + 3) / 5) * 5);
  const hours = all.map((p) => p.h);
  let x0 = Math.min(...hours);
  let x1 = Math.max(...hours);
  if (x0 === x1) { x0 -= 1; x1 += 1; }
  const X = (h) => m.l + ((h - x0) / (x1 - x0)) * iw;
  const Y = (v) => m.t + (1 - (v - lo) / (hi - lo)) * ih;

  const root = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, height: H, role: "img",
    "aria-label": `On time share by hour of day, ${scopeText()}. A table view is available.` });

  const step = hi - lo <= 20 ? 5 : 10;
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    root.append(
      svg("line", { class: "grid", x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }),
      svg("text", { x: m.l - 8, y: Y(v) + 4, "text-anchor": "end" }, `${v}%`),
    );
  }
  root.append(svg("line", { class: "axis", x1: m.l, x2: W - m.r, y1: m.t + ih, y2: m.t + ih }));
  const everyHours = iw > 520 ? 2 : 4;
  for (let h = Math.ceil(x0 / everyHours) * everyHours; h <= x1; h += everyHours) {
    root.append(svg("text", { x: X(h), y: H - 8, "text-anchor": "middle" }, hourLabel(h)));
  }

  const draw = (points, color) => {
    for (const seg of segments(points)) {
      if (seg.length > 1) {
        const d = seg.map((p, i) => `${i ? "L" : "M"}${X(p.h).toFixed(1)},${Y(p.v).toFixed(1)}`).join("");
        root.append(svg("path", { d, fill: "none", stroke: color, "stroke-width": 2,
          "stroke-linejoin": "round", "stroke-linecap": "round" }));
      }
    }
    // end markers, with a 2px ring in the surface colour so they stay legible over the line
    for (const seg of segments(points)) {
      for (const p of seg.length > 1 ? [seg[seg.length - 1]] : seg) {
        root.append(svg("circle", { cx: X(p.h), cy: Y(p.v), r: 4, fill: color,
          stroke: "var(--surface-1)", "stroke-width": 2 }));
      }
    }
  };
  if (state.line) {
    draw(all, "var(--context)");
    draw(line, "var(--series-1)");
  } else {
    draw(all, "var(--series-1)");
  }

  // hover layer: a crosshair that snaps to the nearest hour, one tooltip for every series
  const cross = svg("line", { class: "axis", y1: m.t, y2: m.t + ih, visibility: "hidden" });
  const dots = svg("g", { visibility: "hidden" });
  root.append(cross, dots);
  const overlay = svg("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent" });
  overlay.addEventListener("pointermove", (evt) => {
    const box = root.getBoundingClientRect();
    const px = ((evt.clientX - box.left) / box.width) * W;
    const near = all.reduce((best, p) => (Math.abs(X(p.h) - px) < Math.abs(X(best.h) - px) ? p : best));
    const mine = line.find((p) => p.h === near.h);
    cross.setAttribute("x1", X(near.h));
    cross.setAttribute("x2", X(near.h));
    cross.setAttribute("visibility", "visible");
    dots.replaceChildren();
    const rows = [];
    const addDot = (p, color) =>
      dots.append(svg("circle", { cx: X(p.h), cy: Y(p.v), r: 4.5, fill: color,
        stroke: "var(--surface-1)", "stroke-width": 2 }));
    if (state.line) {
      addDot(near, "var(--context)");
      if (mine) addDot(mine, "var(--series-1)");
      rows.push({ color: "var(--context)", value: fmtPct(near.v), name: "All lines" });
      if (mine) rows.push({ color: "var(--series-1)", value: fmtPct(mine.v), name: state.line });
    } else {
      addDot(near, "var(--series-1)");
      rows.push({ color: "var(--series-1)", value: fmtPct(near.v), name: "on time" });
    }
    dots.setAttribute("visibility", "visible");
    const note = state.line
      ? `${fmtInt(near.m)} measured stops on all lines${mine ? `, ${fmtInt(mine.m)} on ${state.line}` : ""}`
      : `${fmtInt(near.m)} measured stops · mean delay ${fmtMin(meanDelayMin(near.t))}`;
    showTip(evt, `${hourLabel(near.h)} to ${String(near.h).padStart(2, "0")}:59`, rows, note);
  });
  overlay.addEventListener("pointerleave", () => {
    cross.setAttribute("visibility", "hidden");
    dots.setAttribute("visibility", "hidden");
    hideTip();
  });
  root.append(overlay);
  body.append(root);
}

/* ---------- 2. least punctual lines (ranked bars) ---------- */

function rankedLines() {
  return LINES.filter(
    (r) =>
      r.event === state.event &&
      typeMatch(r.product) &&
      r.measured >= state.minStops,
  )
    .map((r) => ({ ...r, t: totals([r]), notOn: notOnTimePct(totals([r])) }))
    .sort((a, b) => b.notOn - a.notOn || b.measured - a.measured);
}

function selectLine(name) {
  state.line = name === state.line ? null : name;
  drawHours();
  drawLines();
  if (name) $("#card-hours").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function drawLines() {
  const body = $("#lines-body");
  body.replaceChildren();
  const list = rankedLines();
  $("#lines-sub").textContent =
    `${scopeText()} · share of stops ${META.on_time_minutes} min or more late · lines with at least ${fmtInt(state.minStops)} measured stops`;
  if (!list.length) {
    body.append(emptyState("No line has enough measured stops for this selection. Lower the minimum."));
    return;
  }

  if (state.table.lines) {
    const cols = [
      { label: "Line", render: (r) => {
          const b = html("button", { type: "button" }, r.line);
          b.addEventListener("click", () => selectLine(r.line));
          return b;
        } },
      { label: "Type", render: (r) => r.product },
      { label: "Measured stops", render: (r) => fmtInt(r.measured) },
      { label: "On time", render: (r) => fmtPct(onTimePct(r.t)) },
      { label: `Late (${META.late_minutes}+ min)`, render: (r) => fmtPct(latePct(r.t)) },
      { label: "Mean delay", render: (r) => fmtMin(meanDelayMin(r.t)) },
      { label: "Cancelled", render: (r) => fmtPct(cancelledPct(r.t)) },
    ];
    const shown = list.slice(0, 200);
    body.append(...tableView(cols, shown,
      `${fmtInt(list.length)} lines, least punctual first${list.length > shown.length ? `; first ${shown.length} shown` : ""}. Select a line to compare it with all lines by hour.`));
    return;
  }

  const rows = list.slice(0, TOP_N);
  const W = Math.max(280, body.clientWidth);
  const labelW = W < 480 ? 92 : 128;
  const rowH = 30;
  const barH = 20;
  const m = { l: labelW, r: 56, t: 4, b: 6 };
  const H = m.t + rows.length * rowH + m.b;
  const iw = W - m.l - m.r;
  const max = niceCeil(Math.max(...rows.map((r) => r.notOn)), 5);
  const X = (v) => (v / max) * iw;

  const root = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, height: H, role: "group",
    "aria-label": `The ${rows.length} least punctual lines, longest bar first. Select a line to compare it by hour.` });
  root.append(svg("line", { class: "axis", x1: m.l, x2: m.l, y1: m.t, y2: H - m.b }));

  rows.forEach((r, i) => {
    const y = m.t + i * rowH + (rowH - barH) / 2;
    const w = Math.max(2, X(r.notOn));
    const rad = Math.min(4, w);
    // square at the baseline, 4px rounded at the data end
    const d = `M${m.l},${y} h${w - rad} a${rad},${rad} 0 0 1 ${rad},${rad} v${barH - 2 * rad} a${rad},${rad} 0 0 1 ${-rad},${rad} h${-(w - rad)} z`;
    const g = svg("g", { class: `bar-row${r.line === state.line ? " is-selected" : ""}`, tabindex: 0,
      role: "button", "aria-pressed": String(r.line === state.line),
      "aria-label": `${r.line}: ${fmtPct(r.notOn)} of stops not on time. Compare by hour.` });
    const name = r.line.length > Math.floor(labelW / 7) ? `${r.line.slice(0, Math.floor(labelW / 7) - 1)}…` : r.line;
    g.append(
      svg("rect", { class: "hit", x: 0, y: m.t + i * rowH, width: W, height: rowH }),
      svg("text", { class: "name lbl-strong", x: m.l - 10, y: y + barH / 2 + 4, "text-anchor": "end" }, name),
      svg("path", { class: "bar", d }),
      svg("text", { class: "lbl-strong", x: m.l + w + 8, y: y + barH / 2 + 4 }, fmtPct(r.notOn)),
    );
    const tipRows = [{ value: fmtPct(r.notOn), name: `not on time (${META.on_time_minutes}+ min)` }];
    const detail = `${r.product} · ${fmtInt(r.measured)} measured stops · mean delay ${fmtMin(meanDelayMin(r.t))} · select to compare by hour`;
    g.addEventListener("pointermove", (evt) => showTip(evt, r.line, tipRows, detail));
    g.addEventListener("pointerleave", hideTip);
    g.addEventListener("click", () => selectLine(r.line));
    g.addEventListener("keydown", (evt) => {
      if (evt.key === "Enter" || evt.key === " ") { evt.preventDefault(); selectLine(r.line); }
    });
    root.append(g);
  });
  body.append(root);
  if (list.length > rows.length) {
    body.append(html("p", { class: "hint" }, `Showing ${rows.length} of ${fmtInt(list.length)} lines. The table view lists them all.`));
  }
}

/* ---------- 3. weekday x hour heatmap ---------- */

const weekdayOf = (day) => (new Date(`${day}T12:00:00Z`).getUTCDay() + 6) % 7; // Monday = 0

function heatColor(t) {
  // light: low values recede into the surface, high values are dark. dark mode: the reverse.
  const pos = (isDark() ? 1 - 0.85 * t : t) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(pos));
  const f = pos - i;
  const a = RAMP[i].match(/\w\w/g).map((h) => parseInt(h, 16));
  const b = RAMP[i + 1].match(/\w\w/g).map((h) => parseInt(h, 16));
  return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(",")})`;
}

function drawHeat() {
  const body = $("#heat-body");
  body.replaceChildren();
  $("#heat-sub").textContent =
    `${scopeText()} · share of stops ${META.on_time_minutes} min or more late · darker means more`;

  const cells = new Map();
  for (const [k, rows] of groupBy(filteredHourly(), (r) => `${weekdayOf(r.day)}|${r.hour}`)) {
    const t = totals(rows);
    if (t.measured >= MIN_CELL_STOPS) {
      const [wd, h] = k.split("|").map(Number);
      cells.set(k, { wd, h, t, v: notOnTimePct(t) });
    }
  }
  if (!cells.size) {
    body.append(emptyState("No measured stops for this selection."));
    return;
  }
  const hours = [...new Set([...cells.values()].map((c) => c.h))].sort((a, b) => a - b);
  const h0 = hours[0];
  const h1 = hours[hours.length - 1];
  const vmax = niceCeil(Math.max(...[...cells.values()].map((c) => c.v)), 5);

  if (state.table.heat) {
    const cols = [{ label: "Hour", render: (h) => hourLabel(h) }].concat(
      WEEKDAYS.map((d, wd) => ({ label: d, render: (h) => {
        const c = cells.get(`${wd}|${h}`);
        return c ? fmtPct(c.v) : "–";
      } })),
    );
    body.append(...tableView(cols, Array.from({ length: h1 - h0 + 1 }, (_, i) => h0 + i),
      "Share of stops not on time. A dash means fewer than 10 measured stops."));
    return;
  }

  const W = Math.max(280, body.clientWidth);
  const left = 40;
  const gap = 2;
  const n = h1 - h0 + 1;
  const cw = (W - left - 4) / n;
  const ch = 28;
  const top = 4;
  const H = top + 7 * ch + 22 + 34;
  const root = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, height: H, role: "group",
    "aria-label": `Share of stops not on time by weekday and hour. A table view is available.` });

  WEEKDAYS.forEach((d, wd) => root.append(svg("text", { x: left - 8, y: top + wd * ch + ch / 2 + 4, "text-anchor": "end" }, d)));
  const every = cw * 2 > 34 ? 2 : 4;
  for (let h = h0; h <= h1; h++) {
    if ((h - h0) % every === 0) {
      root.append(svg("text", { x: left + (h - h0) * cw + cw / 2, y: top + 7 * ch + 16, "text-anchor": "middle" },
        String(h).padStart(2, "0")));
    }
  }
  for (const c of cells.values()) {
    const rect = svg("rect", { class: "cell", x: left + (c.h - h0) * cw + gap / 2, y: top + c.wd * ch + gap / 2,
      width: Math.max(1, cw - gap), height: ch - gap, rx: 3, fill: heatColor(c.v / vmax) });
    rect.addEventListener("pointermove", (evt) =>
      showTip(evt, `${WEEKDAYS[c.wd]}, ${hourLabel(c.h)}`,
        [{ value: fmtPct(c.v), name: `not on time (${META.on_time_minutes}+ min)` }],
        `${fmtInt(c.t.measured)} measured stops · mean delay ${fmtMin(meanDelayMin(c.t))}`));
    rect.addEventListener("pointerleave", hideTip);
    root.append(rect);
  }

  // scale legend
  const ly = top + 7 * ch + 34;
  const lw = Math.min(220, W - left);
  const defs = svg("defs", {}, svg("linearGradient", { id: "heat-scale" },
    Array.from({ length: 8 }, (_, i) => svg("stop", { offset: `${(i / 7) * 100}%`, "stop-color": heatColor(i / 7) }))));
  root.append(defs,
    svg("rect", { x: left, y: ly - 8, width: lw, height: 8, rx: 4, fill: "url(#heat-scale)" }),
    svg("text", { x: left, y: ly + 12 }, "0%"),
    svg("text", { x: left + lw, y: ly + 12, "text-anchor": "end" }, `${vmax}% not on time`));
  body.append(root);
}

/* ---------- page wiring ---------- */

function drawAll() {
  drawKpis();
  drawTypes();
  drawHours();
  drawLines();
  drawHeat();
}

function fillMeta() {
  const fmtDay = (iso) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  $("#window").textContent =
    `${fmtDay(META.window_start)} to ${fmtDay(META.window_end)} · ${META.days_present} day${META.days_present === 1 ? "" : "s"} of data`;
  $("#banner").hidden = !META.demo;
  if (META.demo) document.title = `[Demo data] ${document.title}`;
  $("#source").textContent = `Source: ${META.source} Updated ${META.generated_at.slice(0, 10)}.`;
  const methods = [
    `A stop counts as on time when the vehicle arrives or departs less than ${META.on_time_minutes} minutes after schedule, and as late at ${META.late_minutes} minutes or more.`,
    "Only measured times count: cancelled journeys, forecasts without a recorded actual time, and stops the vehicle passes without halting are left out of the delay figures.",
    "Mean delay treats early arrivals as zero, so earliness does not offset lateness.",
    "Cancelled stops are counted per scheduled stop, not per journey. Hours are the scheduled hour in local time.",
    "Figures are per stop, not weighted by passengers: a delay at a quiet halt counts as much as one at a major station.",
  ];
  $("#method").replaceChildren(...methods.map((t) => html("li", {}, t)));
}

function initControls(products) {
  ALL_PRODUCTS = products;
  drawChips();
  for (const input of document.querySelectorAll('input[name="event"]')) {
    input.addEventListener("change", () => { state.event = input.value; drawAll(); });
  }
  const min = $("#f-min");
  const out = $("#f-min-out");
  const showMin = () => { out.textContent = fmtInt(+min.value); };
  min.min = String(META.min_line_measured);
  // the upper end follows the data: half of the busiest line, so the slider never runs out of range
  const busiest = Math.max(0, ...LINES.map((r) => r.measured));
  min.max = String(Math.max(200, niceCeil(busiest / 2, 100)));
  min.step = "10";
  min.value = String(Math.min(+min.max, Math.max(+min.min, state.minStops)));
  state.minStops = +min.value;
  showMin();
  min.addEventListener("input", () => { state.minStops = +min.value; showMin(); drawLines(); });
  for (const btn of document.querySelectorAll(".view-toggle")) {
    btn.addEventListener("click", () => {
      const card = btn.dataset.card;
      state.table[card] = !state.table[card];
      btn.setAttribute("aria-pressed", String(state.table[card]));
      btn.textContent = state.table[card] ? "View as chart" : "View as table";
      const redraw = { hours: drawHours, lines: drawLines, heat: drawHeat };
      redraw[card]();
    });
  }
}

async function main() {
  const errorBox = $("#error");
  try {
    const res = await fetch("data/dashboard.json", { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    META = data.meta;
    HOURLY = toObjects(data.hourly);
    LINES = toObjects(data.lines);
    LINE_HOURS = toObjects(data.line_hours);
  } catch (err) {
    errorBox.textContent = `Could not load the data (${err.message}).`;
    errorBox.hidden = false;
    return;
  }
  fillMeta();
  initControls([...new Set(HOURLY.map((r) => r.product))].sort());
  drawAll();

  let frame = 0;
  let lastWidth = $("main").clientWidth;
  new ResizeObserver(() => {
    const width = $("main").clientWidth;
    if (width === lastWidth) return; // only a change of width needs a redraw
    lastWidth = width;
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => { drawHours(); drawLines(); drawHeat(); });
  }).observe($("main"));
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawHeat);
}

main();
