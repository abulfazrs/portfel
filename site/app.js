/* Telefon app-ı: yalnız mövqelərə baxış. Analiz yoxdur, o, kompüterdə işləyir. Mövqelər bu cihazdan kənara çıxmır.
   data.json: səhmlərin gündəlik qiyməti (brauzer Yahoo-ya birbaşa qoşula bilmir). Kripto qiyməti canlıdır, buradakı qiymət yalnız ehtiyatdır. */
window.PORTFEL_APP = true;
let pricesAt = 0;

function setTheme(t) {
  if (t === "dark") document.documentElement.dataset.theme = "dark"; else delete document.documentElement.dataset.theme;
  document.querySelector("meta[name=theme-color]").content = t === "dark" ? "#000000" : "#ffffff";
  document.querySelector("meta[name=color-scheme]").content = t === "dark" ? "dark" : "light only";
  document.querySelectorAll("[data-theme-set]").forEach(b => b.setAttribute("aria-pressed", b.dataset.themeSet === t));
}
setTheme(document.documentElement.dataset.theme || "light");
document.addEventListener("click", e => { const b = e.target.closest("[data-theme-set]"); if (b) { localStorage.setItem("portfolio.theme.v1", b.dataset.themeSet); setTheme(b.dataset.themeSet); } });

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
