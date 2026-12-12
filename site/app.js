/* Telefon app-ı. data.json-da yalnız bazar analizi var; mövqelər bu cihazdan kənara çıxmır.
   Plan və limitlər (analyze.py ilə eyni qayda) burada, cihazın özündə hesablanır. */
window.PORTFEL_APP = true;
let PUB = null, pubAt = 0;

const LIMITS = { crypto: 0.30, pos: 0.25, theme: 0.40, loss: 0.02, var95: 0.25 }, N_PLAN = 5;
const SEC = { "Technology": "Texnologiya", "Financial Services": "Maliyyə", "Industrials": "Sənaye", "Energy": "Enerji", "Healthcare": "Səhiyyə",
  "Basic Materials": "Xammal", "Consumer Cyclical": "İstehlak", "Consumer Defensive": "Gündəlik tələbat", "Communication Services": "Rabitə",
  "Utilities": "Kommunal", "Real Estate": "Daşınmaz əmlak" };
const rnd = v => v < 0.1 ? +v.toPrecision(4) : +v.toFixed(v < 2 ? 4 : v < 1000 ? 2 : 0);
const r2 = v => Math.round(v * 100) / 100;

const unpack = p => { for (const a of Object.values(p.assets)) if (a.q) { a.r = a.q.map(x => x / 1e4); delete a.q; } return p; };   // q: gündəlik gəlir, 0.01% vahidi
function rng(seed) { return () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }

/* Portfel Monte Carlo: eyni günlərin 5 günlük blokları bütün aktivlərə birlikdə tətbiq olunur (korrelyasiya saxlanır). */
function portfolioMC(A, pos, n = 5000) {
  const syms = Object.keys(pos).filter(s => A[s] && A[s].r && pos[s] > 0); if (!syms.length) return null;
  const L = Math.min(...syms.map(s => A[s].r.length)); if (L < 60) return null;
  const B = syms.map(s => { const r = A[s].r.slice(-L), m = r.reduce((a, b) => a + b, 0) / L, o = [];
    for (let i = 0; i < L - 4; i++) o.push(r[i] + r[i+1] + r[i+2] + r[i+3] + r[i+4] - 5 * m); return o; });
  const v = syms.map(s => pos[s]), tot = v.reduce((a, b) => a + b, 0), out = { total: r2(tot) };
  for (const [k, days] of [["m1", 21], ["m3", 63]]) {
    const R = rng(7), nb = Math.round(days / 5), sc = Math.sqrt(days / (5 * nb)), g1 = syms.map(s => 1 + A[s][k === "m1" ? "E1" : "E3"]), flat = new Float64Array(n), exp = new Float64Array(n), idx = new Array(nb);
    for (let p = 0; p < n; p++) {
      for (let j = 0; j < nb; j++) idx[j] = Math.floor(R() * (L - 4));
      let a = 0, b = 0;
      for (let s = 0; s < syms.length; s++) { let x = 0; for (let j = 0; j < nb; j++) x += B[s][idx[j]]; const g = v[s] * Math.exp(sc * x); a += g; b += g * g1[s]; }
      flat[p] = a; exp[p] = b;
    }
    const up = exp.reduce((c, x) => c + (x > tot), 0) / n; flat.sort(); exp.sort(); const q = (x, f) => x[Math.floor(f * (n - 1))];
    out[k] = { var95: r2(tot - q(flat, .05)), p5: r2(q(exp, .05)), p50: r2(q(exp, .5)), p95: r2(q(exp, .95)), up };
  }
  return out;
}

/* data.json + mövqelər → səhifənin gözlədiyi analiz obyekti (analyze.py run() ilə eyni quruluş) */
function planLocal(pub, list, cash) {
  const A = pub.assets, ai = new Set(pub.ai), hv = {}, held = {}, mine = new Set();
  for (const h of list) { if (!h.sym) continue; if (+h.qty > 0) { held[h.sym] = +h.qty; if (A[h.sym]) hv[h.sym] = h.qty * A[h.sym].p; } if (+h.qty > 0 || h.own) mine.add(h.sym); }
  const sum = o => o.reduce((a, b) => a + b, 0), hs = Object.keys(hv), total = sum(Object.values(hv)) + cash;
  const heldCrypto = sum(hs.filter(s => A[s].k === "crypto").map(s => hv[s]));
  const cb = Math.min(Math.max(LIMITS.crypto * total - heldCrypto, 0), cash), budgets = { stock: cash - cb, crypto: cb };
  const capT = LIMITS.theme * total, capP = LIMITS.pos * total, pc = v => total ? (v / total * 100).toFixed(1) + "%" : "0%";
  const pool = Object.keys(A).filter(s => !mine.has(s) && A[s].E1 > 0 && A[s].E3 > 0 && A[s].d.m1.up > .5 && A[s].d.m3.up > .5 && (A[s].k === "crypto" || (A[s].n || 0) >= 5));
  const rank = key => Object.fromEntries([...pool].sort((a, b) => A[b][key] - A[a][key]).map((s, i) => [s, i])), r1 = rank("E1"), r3 = rank("E3");
  pool.sort((a, b) => Math.max(r1[a], r3[a]) - Math.max(r1[b], r3[b]) || r3[a] - r3[b]);
  const order = Object.fromEntries(pool.map((s, i) => [s, i])), banned = new Set();

  function choose(quota) {
    const amt = { stock: quota.stock ? r2(budgets.stock / quota.stock) : 0, crypto: quota.crypto ? r2(budgets.crypto / quota.crypto) : 0 };
    const sector = {}, chosen = [], blocked = {}; let aiV = 0;
    for (const s of hs) { const c = A[s].s || "?"; sector[c] = (sector[c] || 0) + hv[s]; if (ai.has(s)) aiV += hv[s]; }
    for (const s of pool) {
      const k = A[s].k, c = A[s].s || "?", a = amt[k] || budgets[k] / N_PLAN, used = sector[c] || 0;
      const full = (name, u, same) => [`${name} ${pc(u + a)} > ${pc(capT)}`, `${name}: ${[...hs, ...chosen].filter(same).join(", ")} artıq ${pc(u)} tutur, +${pc(a)} ilə ${pc(u + a)} olur, limit ${pc(capT)}`];
      if (banned.has(s)) blocked[s] = ["VaR limiti", "Bu aktivlə portfelin 3 aylıq VaR95 riski limiti keçir"];
      else if (cash > 0 && budgets[k] <= 0) blocked[s] = ["pay dolub", `${k === "crypto" ? "Kripto" : "Səhm"} payı artıq hədəfdən çoxdur, yeni pul ayrılmır`];
      else if (a > capP) blocked[s] = [`mövqe ${pc(a)} > ${pc(capP)}`, "Bir aktiv üçün limit keçilir"];
      else if (ai.has(s) && aiV + a > capT) blocked[s] = full("AI çip", aiV, x => ai.has(x));
      else if (k === "stock" && used + a > capT) blocked[s] = full(SEC[c] || c, used, x => A[x].k === "stock" && (A[x].s || "?") === c);
      else if (chosen.length < N_PLAN && chosen.filter(x => A[x].k === k).length < quota[k]) { chosen.push(s); sector[c] = used + a; if (ai.has(s)) aiV += a; }
    }
    return { chosen, blocked, amt, score: sum(chosen.map(s => order[s])) };
  }
  function build() {
    let b = null;
    for (let n = 0; n <= N_PLAN; n++) { const t = choose({ stock: N_PLAN - n, crypto: n });
      if (!b || t.chosen.length > b.chosen.length || (t.chosen.length === b.chosen.length && t.score < b.score)) b = t; }
    const pos = { ...hv }; for (const s of b.chosen) pos[s] = (pos[s] || 0) + b.amt[A[s].k];
    return { ...b, mc: portfolioMC(A, pos) };
  }
  const varLim = LIMITS.var95 * total; let best = build();
  for (let i = 0; i < 4; i++) {
    if (!best.mc || best.mc.m3.var95 <= varLim || !best.chosen.length) break;
    const worst = best.chosen.reduce((a, s) => A[s].d.vol > A[a].d.vol ? s : a); banned.add(worst);
    const nw = build();
    if (!nw.mc || nw.mc.m3.var95 >= best.mc.m3.var95 || nw.chosen.length < best.chosen.length) { banned.delete(worst); best = build(); break; }
    best = nw;
  }
  const { chosen, blocked, amt } = best, maxLoss = LIMITS.loss * total, recommend = [], tickets = [], expect = {}, stops = {};
  for (const s of chosen) {
    const L = rnd(A[s].p), st = rnd(L - 2 * A[s].atr), t1 = rnd(2 * L - st), t2 = rnd(3 * L - 2 * st); let m = amt[A[s].k], q = m / L, loss = q * (L - st);
    if (loss > maxLoss) { m = r2(maxLoss / (L - st) * L); q = m / L; loss = q * (L - st); }
    stops[s] = st; recommend.push({ sym: s, buy: L, amt: m });
    tickets.push([s, "BUY", m, L, +q.toFixed(6), A[s].k === "stock" ? "day" : "GTC", st, `${t1} / ${t2}`, r2(loss)]);
  }
  for (const s of [...mine, ...chosen]) if (A[s]) expect[s] = { stop: stops[s] ?? null, m1: A[s].m1, m3: A[s].m3 };
  const ranking = [], shown = { stock: 0, crypto: 0 }, row = (s, ...x) => ranking.push([s, A[s].E1, A[s].E3, ...x]);
  [...chosen, ...pool.filter(s => !chosen.includes(s) && !blocked[s])].forEach((s, i) => {
    const pl = chosen.includes(s); if (!pl && shown[A[s].k]++ >= 5) return; row(s, pl ? "plan" : "sırada", null, i + 1); });
  const last = Math.max(0, ...chosen.map(s => order[s]));
  pool.slice(0, last).filter(s => blocked[s]).slice(0, 8).forEach(s => row(s, "limit", blocked[s]));
  [...mine].sort().forEach(s => A[s] && row(s, "mövcud"));
  const d = new Date(pub.generated), two = v => String(v).padStart(2, "0"), date = `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
  return { generated: `${date}T${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`, date, cash, total: r2(total), evaluated: Object.keys(A).length, held, recommend, expect, ranking, tickets,
    detail: Object.fromEntries(ranking.map(r => [r[0], { ...A[r[0]].d, kind: A[r[0]].k, sector: A[r[0]].s }])), market: pub.market, crypto: pub.crypto, portfolio: best.mc, var_limit: r2(varLim),
    unallocated: r2(cash - sum(recommend.map(x => x.amt))), lastKnown: {}, all: Object.fromEntries(Object.entries(A).map(([s, a]) => [s, { p: a.p, m1: a.m1, m3: a.m3 }])) };
}

/* "Analiz et" və app açılışı. Telefon özü bazar məlumatını yığa bilmir: analiz GitHub-da gedir, app ən son nəticəni götürüb planı mövqelərə görə qurur. */
const RUN_URL = "https://github.com/abulfazrs/portfel/actions/workflows/update.yml";
const when = () => { const d = new Date(PUB.generated), z = v => String(v).padStart(2, "0"); return `${z(d.getDate())}.${z(d.getMonth() + 1)} ${z(d.getHours())}:${z(d.getMinutes())}`; };
let waiting = 0;
function watchNew() {   // GitHub-da başladılan analizin nəticəsini 10 dəqiqəyə qədər gözlə
  const old = PUB && PUB.generated, st = document.getElementById("anStatus"), till = Date.now() + 6e5, me = ++waiting;
  st.textContent = "Yeni analizin nəticəsi gözlənilir…";
  const tick = async () => {
    if (me !== waiting) return;
    try { const r = await fetch("data.json?ts=" + Date.now(), { cache: "no-store" }), p = await r.json(); if (p.generated !== old) { waiting++; await appAnalyze(true); refresh(); return; } } catch (e) {}
    if (Date.now() < till) setTimeout(tick, 15000); else st.textContent = "Yeni nəticə hələ gəlməyib. Bir az sonra Analiz et basın.";
  };
  setTimeout(tick, 15000);
}
document.addEventListener("click", e => { if (e.target.closest("#runNew")) watchNew(); });
async function appAnalyze(say) {
  const st = document.getElementById("anStatus");
  try {
    const r = await fetch("data.json", { cache: "no-cache" }); if (!r.ok) throw 0;
    PUB = unpack(await r.json()); pubAt = Date.now();
  } catch (e) { if (!PUB) { st.innerHTML = `<span class="neg">Analiz yüklənmədi. İnterneti yoxlayın.</span>`; return; } }
  const cash = Math.max(0, parseFloat(document.getElementById("cash").value) || 0); localStorage.setItem(LSC, cash);
  const a = planLocal(PUB, holdings, cash); applyAnalysis(a);
  const age = Math.floor((Date.now() - Date.parse(PUB.generated)) / 864e5);
  st.innerHTML = age >= 3 ? `<b class="neg">Analiz ${age} gündür yenilənməyib.</b>` : say ? `<b>Hazırdır.</b> ${Object.keys(PUB.assets).length} aktivin ${when()} analizi ilə plan mövqelərinizə görə quruldu. <a id="runNew" href="${RUN_URL}" target="_blank" rel="noopener">Bazarı indi yenidən analiz et</a>` : "";
}
async function appStart() {
  if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  await appAnalyze(false); mode = "direct"; refresh();
  document.addEventListener("visibilitychange", async () => {   // app yenidən açılanda: 30 dəqiqədən köhnədirsə təzələ
    if (document.visibilityState === "visible" && Date.now() - pubAt > 18e5) { await appAnalyze(false); refresh(); } });
}
