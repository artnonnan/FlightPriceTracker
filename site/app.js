/* Flight Price Tracker dashboard: hash routing, reads data/*.json, Chart.js charts. */
"use strict";

const app = document.getElementById("app");
const TZ = "Asia/Bangkok";
const LOCALE = "th-TH-u-ca-gregory";
const STALE_HOURS = 14; // 3 runs/day -> a gap above this means a missed run

// ---------- formatting ----------------------------------------------------

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function money(n, currency = "THB") {
  if (n == null) return "–";
  const sym = currency === "THB" ? "฿" : currency + " ";
  return sym + Math.round(n).toLocaleString("en-US");
}

// Axis ticks: one style per axis - compact (฿10K) once the axis reaches 10,000.
function axisMoney(v, _i, ticks) {
  const max = Math.max(...ticks.map((t) => t.value));
  if (v === 0) return "฿0";
  if (max >= 10000) return "฿" + (v / 1000).toLocaleString("en-US", { maximumFractionDigits: 1 }) + "K";
  return "฿" + v.toLocaleString("en-US");
}

// "2027-03-12" -> "ศ. 12 มี.ค. 27"
function fmtDate(iso, opts = {}) {
  if (!iso) return "–";
  const d = new Date(iso + "T00:00:00+07:00");
  return new Intl.DateTimeFormat(LOCALE, {
    timeZone: TZ, weekday: "short", day: "numeric", month: "short", year: "2-digit", ...opts,
  }).format(d);
}
const fmtDateShort = (iso) => fmtDate(iso, { weekday: undefined, year: undefined });

function fmtDateTime(iso) {
  if (!iso) return "–";
  return new Intl.DateTimeFormat(LOCALE, {
    timeZone: TZ, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  }).format(new Date(iso));
}

function ago(iso) {
  if (!iso) return "";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 60) return `${Math.max(mins, 0)} นาทีที่แล้ว`;
  const h = Math.round(mins / 60);
  if (h < 48) return `${h} ชม.ที่แล้ว`;
  return `${Math.round(h / 24)} วันที่แล้ว`;
}

function fmtDuration(min) {
  if (min == null) return "–";
  const h = Math.floor(min / 60), m = min % 60;
  return m ? `${h} ชม. ${m} น.` : `${h} ชม.`;
}

const stopsText = (n) => (n == null ? "–" : n === 0 ? "บินตรง" : `${n} stop`);
const TIER = { cheap: "ถูก", normal: "ปกติ", expensive: "แพง" };
const GOOGLE_LEVEL = { low: "ต่ำกว่าปกติ", typical: "ปกติ", high: "สูงกว่าปกติ" };

// ---------- data ----------------------------------------------------------

const cache = new Map();
async function getJSON(path) {
  if (!cache.has(path)) {
    cache.set(path, fetch(path, { cache: "no-cache" }).then((r) => {
      if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
      return r.json();
    }));
  }
  return cache.get(path);
}

// ---------- charts --------------------------------------------------------

const charts = [];
function destroyCharts() { while (charts.length) charts.pop().destroy(); }

function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

function baseOptions() {
  const grid = css("--grid"), ink2 = css("--text-secondary"), axis = css("--axis");
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: css("--surface-1"), titleColor: css("--text-primary"),
        bodyColor: css("--text-primary"), borderColor: axis, borderWidth: 1,
        padding: 10, displayColors: false, titleFont: { weight: "600" },
      },
    },
    scales: {
      x: { grid: { display: false }, border: { color: axis }, ticks: { color: ink2, maxRotation: 0, autoSkipPadding: 12 } },
      y: {
        grid: { color: grid }, border: { display: false },
        ticks: { color: ink2, callback: axisMoney, maxTicksLimit: 6 },
      },
    },
  };
}

// Dashed horizontal reference line (target price).
const refLinePlugin = {
  id: "refLine",
  afterDatasetsDraw(chart, _args, opts) {
    const { ctx, chartArea, scales } = chart;
    if (opts.value != null) {
      const y = scales.y.getPixelForValue(opts.value);
      if (y >= chartArea.top && y <= chartArea.bottom) {
        ctx.save();
        ctx.strokeStyle = css("--text-secondary");
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 4]);
        ctx.beginPath(); ctx.moveTo(chartArea.left, y); ctx.lineTo(chartArea.right, y); ctx.stroke();
        ctx.restore();
      }
    }
  },
};

function sparkline(canvas, days) {
  const accent = css("--accent");
  charts.push(new Chart(canvas, {
    type: "line",
    data: {
      labels: days.map((d) => d.day),
      datasets: [{
        data: days.map((d) => d.price), borderColor: accent, borderWidth: 2, pointRadius: 0,
        tension: 0, fill: true, backgroundColor: accent + "1a",
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, events: [],
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      scales: { x: { display: false }, y: { display: false, grace: "10%" } },
    },
  }));
}

function lineChart(canvas, labels, values, tooltipTitle, tooltipExtra) {
  const accent = css("--accent"), surface = css("--surface-1");
  const opts = baseOptions();
  opts.plugins.tooltip.callbacks = {
    title: (items) => tooltipTitle(items[0].dataIndex),
    label: (item) => money(item.raw),
    afterLabel: tooltipExtra ? (item) => tooltipExtra(item.dataIndex) : undefined,
  };
  opts.scales.y.grace = "10%";
  charts.push(new Chart(canvas, {
    type: "line",
    data: {
      labels,
      datasets: [{
        data: values, borderColor: accent, borderWidth: 2, borderJoinStyle: "round", borderCapStyle: "round",
        backgroundColor: accent, pointRadius: values.length > 40 ? 0 : 4, pointHoverRadius: 5,
        pointBorderColor: surface, pointBorderWidth: 2, pointHitRadius: 12, spanGaps: true, tension: 0,
      }],
    },
    options: opts,
  }));
}

// ---------- views ---------------------------------------------------------

function statusBanner(index) {
  const run = index.last_run;
  if (!run) return `<div class="status idle"><span class="dot"></span><strong>ยังไม่มีข้อมูล</strong></div>`;
  const hours = (Date.now() - new Date(run.finished_at || run.started_at).getTime()) / 3.6e6;
  let cls = run.health, label;
  if (hours > STALE_HOURS) {
    cls = "stale";
    label = `ไม่ได้เช็คมา ${Math.round(hours)} ชม. (workflow อาจไม่ได้รัน)`;
  } else {
    label = { ok: "scraper ปกติ", partial: "พังบางส่วน", down: "scraper พัง", idle: "ไม่มีวันให้ค้น" }[run.health] || run.health;
  }
  return `<div class="status ${esc(cls)}" role="status">
    <span class="dot" aria-hidden="true"></span><strong>${esc(label)}</strong>
    <span class="muted small">รอบล่าสุด ${esc(fmtDateTime(run.started_at))} · ค้นสำเร็จ ${run.succeeded}/${run.planned} วัน${run.error ? ` · error ${run.error}` : ""}${run.mismatch ? ` · ราคาไม่ตรงกับที่ Google บอก ${run.mismatch} วัน` : ""}</span>
  </div>`;
}

async function viewOverview() {
  const index = await getJSON("data/index.json");
  document.title = "Flight Price Tracker";
  const cards = index.routes.map((r) => {
    const cur = r.current_min, low = r.all_time_low;
    return `<a class="panel card" href="#/${esc(r.key)}">
      <h2>${esc(r.name)}${r.active ? "" : `<span class="badge">หมดช่วงแล้ว</span>`}</h2>
      <div class="route">${esc(r.from)} → ${esc(r.to)} · ออก ${esc(fmtDateShort(r.depart_from))} – ${esc(fmtDate(r.depart_to, { weekday: undefined }))}</div>
      <div class="hero">${money(cur?.price, r.currency)}</div>
      <div class="when">${cur ? `ถูกสุดตอนนี้ · ${esc(fmtDate(cur.date))} · ${esc(cur.airlines.join(" + "))}` : "ยังไม่มีราคา"}</div>
      <dl class="kv">
        <dt>ต่ำสุดที่เคยเจอ</dt>
        <dd>${low ? `${money(low.price, r.currency)} <span class="muted">(${esc(fmtDateShort(low.depart_date))}, เจอ ${esc(fmtDateTime(low.observed_at))})</span>` : "–"}</dd>
        <dt>เช็คล่าสุด</dt>
        <dd>${r.last_checked ? `${esc(fmtDateTime(r.last_checked))} <span class="muted">(${esc(ago(r.last_checked))})</span>` : "–"}</dd>
        <dt>วันที่มีราคา</dt><dd>${r.n_priced}/${r.n_dates} วัน</dd>
      </dl>
      ${r.sparkline.length > 1 ? `<div class="spark" aria-label="ราคาต่ำสุดของเส้นทาง ${r.sparkline.length} วันล่าสุด"><canvas data-spark="${esc(r.key)}"></canvas></div>
      <div class="muted small">ราคาต่ำสุดของเส้นทาง ${r.sparkline.length} วันล่าสุด</div>` : ""}
    </a>`;
  }).join("");
  app.innerHTML = statusBanner(index) +
    (index.routes.length ? `<div class="cards">${cards}</div>` : `<div class="panel empty">ยังไม่มีเส้นทาง</div>`);
  for (const r of index.routes) {
    const c = app.querySelector(`canvas[data-spark="${CSS.escape(r.key)}"]`);
    if (c) sparkline(c, r.sparkline);
  }
}

async function viewRoute(key) {
  const [index, cal, trend] = await Promise.all([
    getJSON("data/index.json"),
    getJSON(`data/${key}/calendar.json`),
    getJSON(`data/${key}/trend.json`),
  ]);
  const r = index.routes.find((x) => x.key === key);
  if (!r) return notFound();
  document.title = `${r.name} · Flight Price Tracker`;
  const priced = cal.dates.filter((d) => d.price != null);
  const cheapest10 = [...priced].sort((a, b) => a.price - b.price).slice(0, 10);
  const cur = r.current_min, low = r.all_time_low;
  const median = priced.length ? [...priced].map((d) => d.price).sort((a, b) => a - b)[Math.floor(priced.length / 2)] : null;
  const t = cal.tiers;

  app.innerHTML = `
    <a class="back" href="#/">← ทุกเส้นทาง</a>
    <h1>${esc(r.name)}</h1>
    <p class="sub muted">${esc(r.from)} → ${esc(r.to)} · เที่ยวเดียว · ผู้ใหญ่ ${r.adults} คน · ออก ${esc(fmtDateShort(r.depart_from))} – ${esc(fmtDate(r.depart_to, { weekday: undefined }))}</p>
    <div class="tiles">
      <div class="tile"><div class="label">ถูกสุดตอนนี้</div><div class="value">${money(cur?.price)}</div>
        <div class="note">${cur ? `<a href="#/${esc(key)}/${esc(cur.date)}">${esc(fmtDate(cur.date))}</a>` : "–"}</div></div>
      <div class="tile"><div class="label">ต่ำสุดที่เคยเจอ</div><div class="value">${money(low?.price)}</div>
        <div class="note">${low ? `${esc(fmtDateShort(low.depart_date))} · เจอ ${esc(fmtDateTime(low.observed_at))}` : "–"}</div></div>
      <div class="tile"><div class="label">ราคากลาง (median)</div><div class="value">${money(median)}</div>
        <div class="note">จาก ${priced.length} วันที่มีราคา</div></div>
    </div>

    <section class="panel">
      <h2>ราคาล่าสุดต่อวันออกเดินทาง</h2>
      <p class="hint">กดที่แท่งเพื่อดูเที่ยวบินของวันนั้น · สีเทียบกับทุกวันในช่วงของเส้นทางนี้</p>
      <div class="legend">
        <span><span class="key" style="background:var(--tier-cheap)"></span>ถูก (≤ ${money(t.cheap_max)})</span>
        <span><span class="key" style="background:var(--tier-normal)"></span>ปกติ</span>
        <span><span class="key" style="background:var(--tier-expensive)"></span>แพง (≥ ${money(t.expensive_min)})</span>
        ${cal.target_price ? `<span><span class="line-key"></span>ราคาเป้า ${money(cal.target_price)}</span>` : ""}
      </div>
      ${cal.dates.length ? `<div class="scroll-x"><div class="chart-box" style="min-width:${Math.max(cal.dates.length * 7, 300)}px"><canvas id="cal"></canvas></div></div>` : `<div class="empty">ยังไม่มีข้อมูล</div>`}
      <details><summary>ดูเป็นตาราง (ทุกวัน)</summary>${dateTable(key, cal.dates, true)}</details>
    </section>

    <section class="panel">
      <h2>ราคาต่ำสุดของเส้นทาง ตามวันที่เก็บข้อมูล</h2>
      <p class="hint">ราคาที่ถูกที่สุดในบรรดาทุกวันออกเดินทาง ในแต่ละวันที่ระบบไปเช็ค</p>
      ${trend.days.length ? `<div class="chart-box short"><canvas id="trend"></canvas></div>` : `<div class="empty">ยังไม่มีข้อมูล</div>`}
    </section>

    <section class="panel">
      <h2>10 วันที่ถูกที่สุดตอนนี้</h2>
      ${dateTable(key, cheapest10, false)}
    </section>`;

  bindRowLinks();
  if (cal.dates.length) calendarChart(key, cal);
  if (trend.days.length) {
    lineChart(document.getElementById("trend"), trend.days.map((d) => fmtDateShort(d.day)), trend.days.map((d) => d.price),
      (i) => `เก็บ ${fmtDate(trend.days[i].day)}`,
      (i) => `วันออกเดินทาง ${fmtDate(trend.days[i].depart_date)}`);
  }
}

function dateTable(key, rows, withStatus) {
  if (!rows.length) return `<div class="empty">ยังไม่มีข้อมูล</div>`;
  const body = rows.map((d) => `<tr class="link" data-href="#/${esc(key)}/${esc(d.date)}">
      <td><a href="#/${esc(key)}/${esc(d.date)}">${esc(fmtDate(d.date))}</a></td>
      <td>${esc(d.airlines.join(" + ") || "–")}</td>
      <td>${esc(stopsText(d.stops))}</td>
      ${withStatus ? `<td>${esc(d.tier ? TIER[d.tier] : d.status === "filtered" ? "ถูกกรองออกหมด" : d.status === "empty" ? "ไม่มีเที่ยวบิน" : "–")}</td>` : ""}
      <td class="num">${money(d.price)}</td>
    </tr>`).join("");
  return `<div class="table-wrap"><table>
    <thead><tr><th>วันออกเดินทาง</th><th>สายการบิน</th><th>Stops</th>${withStatus ? "<th>ระดับราคา</th>" : ""}<th class="num">ราคา</th></tr></thead>
    <tbody>${body}</tbody></table></div>`;
}

function bindRowLinks() {
  app.querySelectorAll("tr[data-href]").forEach((tr) =>
    tr.addEventListener("click", (e) => { if (e.target.tagName !== "A") location.hash = tr.dataset.href; }));
}

function calendarChart(key, cal) {
  const color = { cheap: css("--tier-cheap"), normal: css("--tier-normal"), expensive: css("--tier-expensive") };
  const dates = cal.dates;
  const opts = baseOptions();
  opts.interaction = { mode: "nearest", axis: "x", intersect: false };
  // month name where the month changes, otherwise every 7th day of the month
  opts.scales.x.ticks.callback = (_v, i) => {
    const d = dates[i].date;
    if (i === 0 || dates[i - 1].date.slice(0, 7) !== d.slice(0, 7)) return fmtDateShort(d);
    const day = Number(d.slice(8));
    return day % 7 === 1 && day > 3 && day < 27 ? day : null; // keep clear of month labels
  };
  opts.scales.x.ticks.autoSkip = false;
  opts.scales.y.beginAtZero = true;
  opts.plugins.tooltip.callbacks = {
    title: (items) => fmtDate(dates[items[0].dataIndex].date),
    label: (item) => {
      const d = dates[item.dataIndex];
      return d.price == null ? (d.status === "filtered" ? "ถูกกรองออกหมด" : "ไม่มีราคา") : `${money(d.price)} · ${TIER[d.tier]}`;
    },
    afterLabel: (item) => {
      const d = dates[item.dataIndex];
      return d.price == null ? "" : `${d.airlines.join(" + ")} · ${stopsText(d.stops)}\nเช็ค ${fmtDateTime(d.checked_at)}`;
    },
  };
  opts.plugins.refLine = { value: cal.target_price };
  opts.onClick = (_e, els, chart) => {
    const hit = els[0] || chart.getElementsAtEventForMode(_e, "nearest", { axis: "x", intersect: false }, false)[0];
    if (hit) location.hash = `#/${key}/${dates[hit.index].date}`;
  };
  opts.onHover = (e, els) => { e.native.target.style.cursor = els.length ? "pointer" : "default"; };
  charts.push(new Chart(document.getElementById("cal"), {
    type: "bar",
    data: {
      labels: dates.map((d) => d.date),
      datasets: [{
        data: dates.map((d) => d.price),
        backgroundColor: dates.map((d) => color[d.tier] || css("--axis")),
        borderRadius: { topLeft: 4, topRight: 4 }, borderSkipped: "start",
        maxBarThickness: 24, categoryPercentage: 1, barPercentage: 0.8,
      }],
    },
    options: opts,
    plugins: [refLinePlugin],
  }));
}

async function viewDate(key, date) {
  const [index, data] = await Promise.all([
    getJSON("data/index.json"),
    getJSON(`data/${key}/dates/${date}.json`).catch(() => null),
  ]);
  const r = index.routes.find((x) => x.key === key);
  if (!r || !data) return notFound();
  document.title = `${fmtDate(date)} · ${r.name}`;
  const latest = data.latest;
  const flights = latest?.flights || [];
  // Google's "Cheapest from" price, stored only when it is below every listed flight
  const tabPrice = latest?.tab_price != null && flights.length && latest.tab_price < flights[0].price ? latest.tab_price : null;
  const hist = data.history.filter((h) => h.price != null);
  const prices = hist.map((h) => h.price);
  const lowest = prices.length ? Math.min(...prices) : null;
  const url = latest?.booking_url ||
    `https://www.google.com/travel/flights?q=${encodeURIComponent(`Flights from ${r.from.split("/")[0]} to ${r.to.split("/")[0]} on ${date} oneway`)}`;

  const multiAirport = r.from.includes("/") || r.to.includes("/");
  const rows = flights.map((f) => `<tr>
      <td>${esc(f.airlines.join(" + ") || "–")}</td>
      ${multiAirport ? `<td>${esc(f.segments[0]?.from_airport || "–")} → ${esc(f.segments.at(-1)?.to_airport || "–")}</td>` : ""}
      <td class="num">${esc(f.dep_time || "–")}</td>
      <td class="num">${esc(f.arr_time || "–")}${f.arr_day_offset ? `<sup>+${f.arr_day_offset}</sup>` : ""}</td>
      <td>${esc(stopsText(f.stops))}${f.layovers.length ? ` <span class="muted">(${esc(f.layovers.join(", "))})</span>` : ""}</td>
      <td class="num">${esc(fmtDuration(f.duration_min))}</td>
      <td class="num">${money(f.price, f.currency)}</td>
    </tr>`).join("");

  app.innerHTML = `
    <a class="back" href="#/${esc(key)}">← ${esc(r.name)}</a>
    <h1>${esc(fmtDate(date, { weekday: "long", year: "numeric", month: "long" }))}</h1>
    <p class="sub muted">${esc(r.from)} → ${esc(r.to)} · เที่ยวเดียว · ผู้ใหญ่ ${r.adults} คน</p>
    <div class="tiles">
      <div class="tile"><div class="label">ถูกสุดล่าสุด</div><div class="value">${money(tabPrice ?? flights[0]?.price)}</div>
        <div class="note">${tabPrice != null ? `ตามแท็บ Cheapest ของ Google (ในรายการด้านล่างเริ่มที่ ${money(flights[0]?.price)}) · ` : ""}เช็ค ${esc(fmtDateTime(latest?.checked_at))}</div></div>
      <div class="tile"><div class="label">ต่ำสุดที่เคยเจอของวันนี้</div><div class="value">${money(lowest)}</div>
        <div class="note">จาก ${hist.length} ครั้งที่เช็ค</div></div>
      <div class="tile"><div class="label">Google บอกว่าราคาตอนนี้</div>
        <div class="value">${esc(GOOGLE_LEVEL[latest?.insight?.level] || "–")}</div>
        <div class="note">${latest?.insight?.typical_low != null ? `ช่วงปกติ ${money(latest.insight.typical_low)}–${money(latest.insight.typical_high)}` : ""}</div></div>
      <div class="tile" style="display:flex;align-items:center"><a class="button" href="${esc(url)}" target="_blank" rel="noopener">เปิดใน Google Flights ↗</a></div>
    </div>

    <section class="panel">
      <h2>ราคาของวันนี้ ตามเวลาที่เก็บ</h2>
      ${hist.length > 1 ? `<div class="chart-box short"><canvas id="hist"></canvas></div>` :
        `<div class="empty">${hist.length ? "เพิ่งเช็คได้ 1 ครั้ง กราฟจะขึ้นเมื่อมีข้อมูลมากกว่านี้" : "ยังไม่มีข้อมูล"}</div>`}
    </section>

    <section class="panel">
      <h2>เที่ยวบินล่าสุด</h2>
      <p class="hint">${latest ? `${flights.length} เที่ยวที่ถูกที่สุดที่ผ่านตัวกรอง · เวลาเป็นเวลาท้องถิ่น` : ""}</p>
      ${flights.length ? `<div class="table-wrap"><table>
        <thead><tr><th>สายการบิน</th>${multiAirport ? "<th>สนามบิน</th>" : ""}<th class="num">ออก</th><th class="num">ถึง</th><th>Stops</th><th class="num">เวลาเดินทาง</th><th class="num">ราคา</th></tr></thead>
        <tbody>${rows}</tbody></table></div>` :
        `<div class="empty">${latest?.status === "filtered" ? "มีเที่ยวบิน แต่ถูกตัวกรองตัดออกหมด" : latest?.status === "empty" ? "Google ไม่มีเที่ยวบินในวันนี้" : "ยังไม่มีข้อมูล"}</div>`}
    </section>`;

  if (hist.length > 1) {
    lineChart(document.getElementById("hist"), hist.map((h) => fmtDateTime(h.observed_at)), prices,
      (i) => `เช็ค ${fmtDateTime(hist[i].observed_at)}`, (i) => hist[i].airline || "");
  }
}

function notFound() {
  app.innerHTML = `<a class="back" href="#/">← ทุกเส้นทาง</a><div class="panel empty">ไม่พบหน้านี้</div>`;
}

// ---------- router --------------------------------------------------------

async function render() {
  destroyCharts();
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  try {
    if (parts.length === 0) await viewOverview();
    else if (parts.length === 1) await viewRoute(parts[0]);
    else await viewDate(parts[0], parts[1]);
  } catch (err) {
    console.error(err);
    app.innerHTML = `<div class="panel empty">โหลดข้อมูลไม่ได้: ${esc(err.message)}</div>`;
  }
  window.scrollTo(0, 0);
  getJSON("data/index.json").then((i) => {
    document.getElementById("generated").textContent = `อัปเดต ${fmtDateTime(i.generated_at)}`;
  }).catch(() => {});
}

window.addEventListener("hashchange", render);
render();
