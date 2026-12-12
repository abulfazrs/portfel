/* Telefon app-ı: yalnız mövqelərə baxış. Analiz yoxdur, o, kompüterdə işləyir. Mövqelər bu cihazdan kənara çıxmır.
   data.json: səhmlərin gündəlik qiyməti (brauzer Yahoo-ya birbaşa qoşula bilmir). Kripto qiyməti canlıdır, buradakı qiymət yalnız ehtiyatdır. */
window.PORTFEL_APP = true;
let pricesAt = 0;

function setTheme(t) {
  if (t === "dark") document.documentElement.dataset.theme = "dark"; else delete document.documentElement.dataset.theme;
  document.querySelector("meta[name=theme-color]").content = t === "dark" ? "#000000" : "#ffffff";
  document.querySelector("meta[name=color-scheme]").content = t === "dark" ? "dark" : "light only";
  document.getElementById("dark").checked = t === "dark";
}
setTheme(document.documentElement.dataset.theme || "light");
document.getElementById("dark").onchange = e => { const t = e.target.checked ? "dark" : "light"; localStorage.setItem("portfolio.theme.v1", t); setTheme(t); };

/* Ana ekran vidceti ("Portfel vidceti" app-ı, yalnız Android): dəyişiklik bitəndə mövqelər ona telefonun içində ötürülür, internetə çıxmır.
   Brauzer başqa app-ı yalnız toxunuşdan sonra açmağa icazə verir; alınmasa növbəti toxunuşda göndərilir. */
const WS = "portfolio.widget.v1", WL = "portfolio.widgetSent.v1";
const wOn = () => localStorage.getItem(WS) === "1";
const editing = () => document.activeElement?.matches("#holdings input, #holdings select, dialog *") || document.querySelector("dialog[open]")
  || (document.getElementById("mwrap").offsetParent && document.querySelector("#holdings tr.open"));
function openWidget(url) { location.href = url; }
function syncWidget() {
  if (!wOn() || editing()) return; const code = packCode(); if (code === localStorage.getItem(WL)) return;
  if (navigator.userActivation && !navigator.userActivation.isActive) return;
  localStorage.setItem(WL, code); document.getElementById("wNote").textContent = "";
  openWidget(`intent://sync?code=${encodeURIComponent(code)}#Intent;scheme=portfelvidcet;package=az.portfel.widget;end`);
}
if (/Android/i.test(navigator.userAgent)) {
  const b = document.getElementById("wSync"); document.getElementById("wBox").hidden = false; b.checked = wOn();
  b.onchange = () => { localStorage.setItem(WS, b.checked ? "1" : "0"); localStorage.removeItem(WL);
    document.getElementById("wNote").textContent = b.checked ? "" : "Sinxron söndürüldü, vidcetdə son siyahı qalır."; };
  let t; for (const e of ["click", "change", "focusout"]) document.addEventListener(e, () => { clearTimeout(t); t = setTimeout(syncWidget, 350); });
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
  mode = "direct"; await loadDaily(); refresh();
  document.addEventListener("visibilitychange", async () => {   // app yenidən açılanda: 30 dəqiqədən köhnədirsə təzələ
    if (document.visibilityState === "visible" && Date.now() - pricesAt > 18e5) { await loadDaily(); refresh(); } });
}
