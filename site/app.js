/* Telefon app-ı: yalnız mövqelərə baxış. Analiz yoxdur, o, kompüterdə işləyir. Mövqelər bu cihazdan kənara çıxmır.
   data.json: səhmlərin gündəlik qiyməti (brauzer Yahoo-ya birbaşa qoşula bilmir). Kripto qiyməti canlıdır, buradakı qiymət yalnız ehtiyatdır. */
window.PORTFEL_APP = true;
let pricesAt = 0;
const NATIVE = window.PortfelNative || null;   // Android "Portfel" tətbiqinin içində açılıb (vidcet də orada)

function setTheme(t) {
  if (t === "dark") document.documentElement.dataset.theme = "dark"; else delete document.documentElement.dataset.theme;
  document.querySelector("meta[name=theme-color]").content = t === "dark" ? "#000000" : "#ffffff";
  document.querySelector("meta[name=color-scheme]").content = t === "dark" ? "dark" : "light only";
  document.getElementById("dark").checked = t === "dark";
  if (NATIVE) try { NATIVE.theme(t === "dark"); } catch (e) {}
}
setTheme(document.documentElement.dataset.theme || "light");
document.getElementById("dark").onchange = e => { const t = e.target.checked ? "dark" : "light"; localStorage.setItem("portfolio.theme.v1", t); setTheme(t); };

/* Ana ekran vidceti ("Portfel vidceti" app-ı, yalnız Android): dəyişiklik bitəndə mövqelər ona telefonun içində ötürülür, internetə çıxmır.
   Brauzer başqa app-ı yalnız toxunuşdan sonra açmağa icazə verir; alınmasa növbəti toxunuşda göndərilir. "Qiymətləri yenilə" hər dəfə göndərir.
   Vidcet quraşdırılmayıbsa brauzer #novidget ünvanına qayıdır və app yenidən açılana qədər cəhd edilmir. */
const WL = "portfolio.widgetSent.v1"; let noWidget = false, force = false;
const editing = window.appEditing = () => !!(document.activeElement?.matches("#holdings input, #holdings select, dialog *") || document.querySelector("dialog[open]")
  || (document.getElementById("mwrap").offsetParent && document.querySelector("#holdings tr.open")));
function openWidget(url) { location.href = url; }
function syncWidget() {
  if (noWidget || editing()) return; const code = widgetCode(); if (code === localStorage.getItem(WL) && !force) return;
  if (/^t=[\d.]+$/.test(code) && !localStorage.getItem(WL)) return;   // bu cihazda hələ mövqe olmayıb: vidcetin siyahısı boşaldılmasın
  if (NATIVE) { localStorage.setItem(WL, code); force = false; try { NATIVE.sync(code); } catch (e) {} return; }   // eyni tətbiq: birbaşa, toxunuş lazım deyil
  if (navigator.userActivation && !navigator.userActivation.isActive) return;
  localStorage.setItem(WL, code); force = false;
  const back = encodeURIComponent(location.origin + location.pathname + "#novidget");
  openWidget(`intent://sync?code=${encodeURIComponent(code)}#Intent;scheme=portfelvidcet;package=az.portfel.widget;S.browser_fallback_url=${back};end`);
}
/* Telefonun brauzerində kompüterdəki QR linki açılıbsa: "Portfel" tətbiqində açmaq düyməsi (mövqelər tətbiqin öz yaddaşına yazılır). */
if (!NATIVE && /Android/i.test(navigator.userAgent) && /^#t=/.test(location.hash)) {
  const code = location.hash.slice(1), a = document.createElement("a");
  a.href = `intent://open?code=${encodeURIComponent(code)}#Intent;scheme=portfelvidcet;package=az.portfel.widget;end`;
  a.className = "btn primary"; a.textContent = "Portfel tətbiqində aç"; a.style.cssText = "display:block;text-align:center;margin:0 0 12px;padding:14px;font-size:17px;font-weight:600;background:#2f5bd3;color:#fff;border-radius:10px;text-decoration:none";
  document.querySelector("main").prepend(a);
}
if (NATIVE) setInterval(syncWidget, 5000);   // tətbiqin içində toxunuş gözlənilmir: dəyişiklik az sonra vidcetə keçir
if (/Android/i.test(navigator.userAgent)) {
  const gone = () => { if (location.hash !== "#novidget") return; noWidget = true; localStorage.removeItem(WL); history.replaceState(null, "", location.pathname); };
  gone(); addEventListener("hashchange", gone);
  document.getElementById("refresh").addEventListener("click", () => { force = true; });
  let t; for (const e of ["click", "change", "focusout"]) document.addEventListener(e, () => { clearTimeout(t); t = setTimeout(syncWidget, 350); });
}

/* Hər 15 saniyədən bir (kripto canlıdır, səhm qiyməti gündə bir dəfə dəyişir). App arxa fonda olanda və mövqe redaktə ediləndə dayanır. */
let busy = false;
async function autoRefresh() {
  if (busy || document.visibilityState !== "visible" || editing()) return;
  busy = true; try { await refresh(true); } finally { busy = false; }
}

/* "Kompüterdən köçür": kamera açılır, kompüterdəki QR oxunan kimi mövqelər yenilənir. Görüntü cihazdan çıxmır, heç yerdə saxlanılmır.
   QR-ı brauzerin öz oxuyucusu oxuyur (Android: Chrome, Samsung Internet). O və ya kamera yoxdursa, əl ilə köçürmə qalır. */
let camStop = () => {};
async function scanQr() {
  camStop(); const D = document.getElementById("xfer"); let stream = null, live = true;
  D.onclick = null;
  D.innerHTML = `<form method="dialog"><h2>Kompüterdən köçür</h2><p>Kompüterdə "Telefona köçür" basın və kameranı oradakı QR koda tutun.</p>
    <video id="cam" playsinline muted autoplay style="display:block;width:100%;aspect-ratio:1;object-fit:cover;background:#000;border-radius:8px"></video>
    <p class="small" id="camMsg" role="status">Kamera açılır…</p><div class="toolbar"><button type="button" id="camHand">Kodu əl ilə köçür</button><button>Bağla</button></div></form>`;
  const v = D.querySelector("#cam"), say = (s, bad) => { const m = D.querySelector("#camMsg"); m.textContent = s; m.classList.toggle("neg", !!bad); };
  const stop = () => { live = false; if (stream) stream.getTracks().forEach(x => x.stop()); stream = null; document.removeEventListener("visibilitychange", hide); D.removeEventListener("close", closed); };
  const closed = () => { if (!D.open) stop(); };   // gecikmiş köhnə "close" yeni açılmış kameranı söndürməsin
  const hide = () => { if (stream && document.visibilityState === "hidden") D.close(); };   // app arxa fona keçəndə kamera açıq qalmasın
  const fail = s => { stop(); v.style.display = "none"; say(s, true); };
  D.querySelector("#camHand").onclick = () => { stop(); openXfer(); };
  camStop = stop; D.addEventListener("close", closed); document.addEventListener("visibilitychange", hide);
  if (!D.open) D.showModal();
  let det = null; try { if ((await BarcodeDetector.getSupportedFormats()).includes("qr_code")) det = new BarcodeDetector({ formats: ["qr_code"] }); } catch (e) { /* oxuyucu yoxdur */ }
  if (!live) return;
  if (!det || !navigator.mediaDevices) return fail("Bu brauzer QR kodu app-ın içində oxuya bilmir. Telefonun öz kamerası ilə oxudub açılan linkə basın.");
  try {
    const s = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } } });
    if (!live) { s.getTracks().forEach(x => x.stop()); return; }
    stream = s; v.srcObject = s; await v.play();
  } catch (e) {
    if (live) fail(e.name === "NotAllowedError" ? "Kameraya icazə verilməyib. Brauzerin sayt ayarlarında bu sayt üçün kameranı açın və yenidən cəhd edin." : "Kamera açılmadı. Başqa app kameranı işlədirsə, onu bağlayıb yenidən cəhd edin."); return;
  }
  say("QR kod axtarılır…"); let errs = 0; const part = {};
  const qrPart = cs => { for (const c of cs) { const r = qrCollect(part, c.rawValue); if (r && r.code) return unpackCode(r.code); } return null; };
  while (live) {
    let codes = []; try { codes = await det.detect(v); errs = 0; } catch (e) { if (++errs > 20 && live) return fail("QR oxuyucu işləmədi. Telefonun öz kamerası ilə oxudub açılan linkə basın."); }
    if (!live) return;
    const p = codes.map(c => c.rawValue).filter(x => x.startsWith(APP_URL + "#t=")).map(unpackCode).find(Boolean) || qrPart(codes);
    if (p) { stop(); const gone = holdings.filter(h => +h.qty > 0 && !p.h.some(x => x.sym === h.sym)).map(h => h.sym); applyXfer(p); scanDone(p, gone); return; }
    if (codes.some(c => c.rawValue.startsWith("PF1."))) say(`Oxunur: ${part.p ? part.p.size : 0} / ${part.n || "?"} hissə. Kameranı tərpətməyin.`);
    else if (codes.length) say("Bu QR kod Portfelin deyil. Kompüterdə \"Telefona köçür\" basanda çıxan kodu göstərin.", true);
    await new Promise(r => setTimeout(r, 80));
  }
}
function scanDone(p, gone) {
  if (navigator.vibrate && navigator.userActivation?.hasBeenActive) navigator.vibrate(60);
  document.getElementById("xfer").innerHTML = `<form method="dialog"><h2>Mövqelər yeniləndi</h2><ul>${p.h.map(x => `<li><b>${esc(x.sym)}</b>: ${x.qty} ədəd, alış ${px(x.buy)}</li>`).join("")}</ul>`
    + (gone.length ? `<p>Kompüterdə olmadığı üçün silindi: <b>${gone.map(esc).join(", ")}</b>.</p>` : "") + `<div class="toolbar"><button class="primary">Bağla</button></div></form>`;
}

async function loadDaily() {
  const st = document.getElementById("anStatus");
  try {
    const r = await fetch("data.json", { cache: "no-cache" }); if (!r.ok) throw 0;
    const p = await r.json(), d = new Date(p.generated), z = v => String(v).padStart(2, "0");
    ALL = p.assets; allTime = +d; allLabel = `${z(d.getDate())}.${z(d.getMonth() + 1)}`; pricesAt = Date.now();
    const age = Math.floor((Date.now() - d) / 864e5);
    st.innerHTML = age >= 3 ? `<b class="neg">Səhm qiymətləri ${age} gündür yenilənməyib.</b>` : "";
  } catch (e) { if (!pricesAt) st.innerHTML = `<span class="neg">Səhm qiymətləri yüklənmədi. İnterneti yoxlayın.</span>`; }
}
async function appStart() {
  if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  document.getElementById("xferBtn").onclick = scanQr;
  mode = "direct"; await loadDaily(); await refresh(); setInterval(autoRefresh, 15000);
  // səhifənin yeni versiyası dərc olunubsa (app arxa fonda açıq qalsa da) yenidən yüklə: ETag / Last-Modified müqayisəsi
  const ver = async () => { try { const r = await fetch("index.html", { method: "HEAD", cache: "no-store" }); return r.ok ? (r.headers.get("ETag") || r.headers.get("Last-Modified") || "") : ""; } catch (e) { return ""; } };
  const v0 = await ver();
  document.addEventListener("visibilitychange", async () => {   // app yenidən açılanda: yeni versiya varsa yüklə; 30 dəqiqədən köhnə qiymətləri təzələ
    if (document.visibilityState !== "visible") return;
    const v = await ver(); if (v0 && v && v !== v0) { location.reload(); return; }
    if (Date.now() - pricesAt > 18e5) { await loadDaily(); refresh(); } });
}
