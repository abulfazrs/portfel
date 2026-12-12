/* Telefon app-ı: yalnız mövqelərə baxış. Analiz yoxdur, o, kompüterdə işləyir. Mövqelər bu cihazdan kənara çıxmır.
   data.json: səhmlərin gündəlik qiyməti (brauzer Yahoo-ya birbaşa qoşula bilmir). Kripto qiyməti canlıdır, buradakı qiymət yalnız ehtiyatdır. */
window.PORTFEL_APP = true;
let pricesAt = 0;

function setTheme(t) {
  if (t === "dark") document.documentElement.dataset.theme = "dark"; else delete document.documentElement.dataset.theme;
  document.querySelector("meta[name=theme-color]").content = t === "dark" ? "#000000" : "#ffffff";
  document.querySelector("meta[name=color-scheme]").content = t === "dark" ? "dark" : "light only";
  document.getElementById("dark").checked = t === "dark"; document.getElementById("ttl").textContent = t === "dark" ? "Tünd" : "İşıqlı";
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
  if (noWidget || editing()) return; const code = packCode(); if (code === localStorage.getItem(WL) && !force) return;
  if (/^t=[\d.]+$/.test(code) && !localStorage.getItem(WL)) return;   // bu cihazda hələ mövqe olmayıb: vidcetin siyahısı boşaldılmasın
  if (navigator.userActivation && !navigator.userActivation.isActive) return;
  localStorage.setItem(WL, code); force = false;
  const back = encodeURIComponent(location.origin + location.pathname + "#novidget");
  openWidget(`intent://sync?code=${encodeURIComponent(code)}#Intent;scheme=portfelvidcet;package=az.portfel.widget;S.browser_fallback_url=${back};end`);
}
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
  mode = "direct"; await loadDaily(); await refresh(); setInterval(autoRefresh, 15000);
  document.addEventListener("visibilitychange", async () => {   // app yenidən açılanda: 30 dəqiqədən köhnədirsə təzələ
    if (document.visibilityState === "visible" && Date.now() - pricesAt > 18e5) { await loadDaily(); refresh(); } });
}
