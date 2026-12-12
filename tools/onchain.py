"""Kripto göstəriciləri: on-chain, BTC tsikli, BTC/ETH blokları, mayner fəaliyyəti, likvidasiya TƏXMİNİ.

    raw = fetch(); rep = crypto_report(raw); z = crypto_z(raw, CRYPTO)

Yalnız standart kitabxana, açarsız mənbələr. Hər mənbə ayrıca sıradan çıxa bilər (raw["src"]), qalanları işləyir.
Bütün sıralar yalnız keçmişə baxır: eyni funksiyalar backtest.py-da da istifadə olunur.
Tədqiqat məqsədlidir, investisiya məsləhəti deyil. Keçmiş nəticə gələcəyə zəmanət vermir.
"""
import concurrent.futures as cf, datetime as dt, gzip, json, math, threading, time, urllib.error, urllib.request

UA = "Mozilla/5.0 (compatible; daily-research-script/1.0)"
TIMEOUT, RETRIES, STALE = 20, 2, 5        # saniyə; əlavə cəhd; neçə gündən köhnə məlumat sayılmır
W4 = 1460                                 # 4 il: sürüşən z pəncərəsi (təxminən bir halvinq dövrü)
HALVING = dt.date(2024, 4, 20)            # blok 840 000; növbəti 1 050 000
CM = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
CM_ALT = ["xrp", "doge", "ltc", "bch", "xlm", "etc", "ada", "link", "uni", "aave", "icp"]      # ünvan + kapital pulsuz və cari
TVL = {"ETH": "Ethereum", "SOL": "Solana", "BNB": "BSC", "AVAX": "Avalanche", "SUI": "Sui", "NEAR": "Near"}
PERP = ["BTC", "ETH", "SOL", "XRP", "BNB", "ADA", "DOGE", "AVAX", "DOT", "LINK", "TRX", "LTC", "BCH", "XLM", "SUI", "APT",
        "NEAR", "ATOM", "HBAR", "SHIB", "UNI", "ICP", "ETC", "FIL", "AAVE"]                    # TON: OKX-də USDT perp yoxdur
LIQ = ["BTC", "ETH", "SOL", "XRP"]
CTVAL = {"BTC": .01, "ETH": .1}           # OKX kontrakt ölçüsü (USDT perp)

clip = lambda v, a: max(-a, min(a, v))


def num(v):
    try: v = float(v)
    except (TypeError, ValueError): return None
    return v if math.isfinite(v) else None


def clean(o):
    """NaN/inf heç vaxt çıxışa düşmür."""
    if isinstance(o, float): return o if math.isfinite(o) else None
    if isinstance(o, dict): return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    return o


def sig(v, n=4):
    v = num(v)
    return None if v is None else float(f"{v:.{n}g}")


# ---------- şəbəkə ----------
class Net:
    """GET/POST JSON. 4xx təkrarlanmır (429 istisna); geo-blok verən host bir daha çağırılmır."""
    def __init__(self): self.dead, self.fails, self.n, self.lock = {}, {}, 0, threading.Lock()

    def get(self, url, body=None):
        host = url.split("/")[2]; err = None
        if host in self.dead: raise RuntimeError(self.dead[host])
        for k in range(RETRIES + 1):
            with self.lock: self.n += 1
            try:
                h = {"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip"}
                if body is not None: h["Content-Type"] = "application/json"
                r = urllib.request.urlopen(urllib.request.Request(url, None if body is None else json.dumps(body).encode(), h), timeout=TIMEOUT)
                b = r.read()
                return json.loads(gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)
            except urllib.error.HTTPError as e:
                err = RuntimeError(f"HTTP {e.code} {host}")
                if e.code in (401, 403, 451): self.dead[host] = str(err); break
                if e.code < 500 and e.code != 429: break
                time.sleep(6 if e.code == 429 else 1 + k)
            except Exception as e:
                err = RuntimeError(f"{type(e).__name__} {host}"); time.sleep(1 + k)
        with self.lock:         # cavab verməyən host 2 uğursuz sorğudan sonra ötürülür (gözləmə uzanmasın)
            if not str(err).startswith("HTTP 4"):
                self.fails[host] = self.fails.get(host, 0) + 1
                if self.fails[host] >= 2: self.dead[host] = str(err)
        raise err


def day(ts): return dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat()


def coinmetrics(net, assets, metrics, start):
    """{asset: {metric: {gün: dəyər}}}"""
    url = f"{CM}?frequency=1d&page_size=10000&start_time={start}&assets={','.join(assets)}&metrics={','.join(metrics)}"; out = {}
    for _ in range(8):
        r = net.get(url)
        for x in r["data"]:
            for m in metrics:
                v = num(x.get(m))
                if v is not None: out.setdefault(x["asset"].upper(), {}).setdefault(m, {})[x["time"][:10]] = v
        url = r.get("next_page_url")
        if not url: break
        time.sleep(.7)          # limit: 10 sorğu / 6 san
    if not out: raise RuntimeError("empty")
    return out


def blockchain_info(net):
    """Coin Metrics işləməyəndə BTC üçün ehtiyat (MVRV yoxdur)."""
    out = {}
    for m, c in {"PriceUSD": "market-price", "HashRate": "hash-rate", "MinerRevUSD": "miners-revenue", "AdrActCnt": "n-unique-addresses", "CapMrktCurUSD": "market-cap"}.items():
        out[m] = {day(p["x"]): p["y"] for p in net.get(f"https://api.blockchain.info/charts/{c}?timespan=8years&sampled=false&format=json")["values"] if p["y"]}
        time.sleep(.3)
    return out


def okx(net, path):
    """www.okx.com, alınmasa OKX-in ABŞ üçün sənədləşdirilmiş domeni us.okx.com."""
    err = None
    for h in ("www.okx.com", "us.okx.com"):
        try:
            r = net.get(f"https://{h}/api/v5/{path}")
            if r.get("code") == "0" and r.get("data"): return r["data"]
            err = RuntimeError(f"OKX code {r.get('code')} empty")
        except Exception as e: err = e
    raise err


def hyperliquid(net):
    u, c = net.get("https://api.hyperliquid.xyz/info", {"type": "metaAndAssetCtxs"}); out = {}
    for a, x in zip(u["universe"], c):
        s = "SHIB" if a["name"] == "kSHIB" else a["name"]; p, oi, f = num(x.get("markPx")), num(x.get("openInterest")), num(x.get("funding"))
        if s in PERP and p and oi and not a.get("isDelisted"): out[s] = dict(px=p / (1000 if s == "SHIB" else 1), oi=oi * p, f=f * 8760 if f is not None else None)
    return out


def kraken(net):
    out = {}
    for t in net.get("https://futures.kraken.com/derivatives/api/v3/tickers")["tickers"]:
        s = t.get("symbol", "")
        if not (s.startswith("PF_") and s.endswith("USD")): continue
        s = s[3:-3].replace("XBT", "BTC").replace("XDG", "DOGE"); p, oi, f = num(t.get("markPrice")), num(t.get("openInterest")), num(t.get("fundingRate"))
        if s in PERP and p and oi: out[s] = dict(px=p, oi=oi * p, f=f / p * 8760 if f is not None else None)   # fundingRate = USD/saat, 1 vahid üçün
    return out


def okx_all(net):
    out = {}
    for x in okx(net, "public/open-interest?instType=SWAP"):
        s = x["instId"].split("-")
        if s[1] == "USDT" and s[0] in PERP and num(x.get("oiUsd")): out[s[0]] = dict(oi=num(x["oiUsd"]), px=num(x["oiUsd"]) / num(x["oiCcy"]) if num(x.get("oiCcy")) else None)
    return out


def okx_funding7(net):
    """Son 7 günün ödənilmiş funding-i, illik. Hər koin üçün 1 kiçik sorğu."""
    out = {}
    def one(s):
        r = okx(net, f"public/funding-rate-history?instId={s}-USDT-SWAP&limit=42"); time.sleep(.2)
        t = [(int(x["fundingTime"]) / 1000, num(x["realizedRate"])) for x in r]; end = max(a for a, _ in t)
        t = [(a, v) for a, v in t if v is not None and a > end - 7 * 86400 - 60]; span = (t[0][0] - t[-1][0]) / 86400
        return sum(v for _, v in t[:-1]) / span * 365 if span >= 3 else None
    out["BTC"] = one("BTC")                 # blokdursa burada dayanır, 25 boş sorğu getmir
    with cf.ThreadPoolExecutor(3) as ex:
        for s, f in {s: ex.submit(one, s) for s in PERP[1:]}.items():
            try: out[s] = f.result()
            except Exception: pass
    return {k: v for k, v in out.items() if v is not None}


def candles(net, s):
    """4 saatlıq şamlar, 30 gün: [ts, high, low, close, həcm$]; OKX → Hyperliquid → Kraken Futures."""
    try:
        r = [[int(x[0]) / 1000] + [num(v) for v in (x[2], x[3], x[4], x[7])] for x in reversed(okx(net, f"market/candles?instId={s}-USDT-SWAP&bar=4H&limit=180"))]; src = "OKX"
    except Exception:
        now = int(time.time() * 1000)
        try:
            r = [[x["t"] / 1000] + [num(x[k]) for k in "hlc"] + [num(x["v"]) * num(x["c"])] for x in
                 net.get("https://api.hyperliquid.xyz/info", {"type": "candleSnapshot", "req": {"coin": s, "interval": "4h", "startTime": now - 30 * 86400000, "endTime": now}})]; src = "Hyperliquid"
        except Exception:
            k = net.get(f"https://futures.kraken.com/api/charts/v1/trade/PF_{'XBT' if s == 'BTC' else s}USD/4h?from={now // 1000 - 30 * 86400}&to={now // 1000}")["candles"]
            r = [[x["time"] / 1000, num(x["high"]), num(x["low"]), num(x["close"]), num(x["volume"]) * num(x["close"])] for x in k]; src = "Kraken Futures"
    if len(r) < 60: raise RuntimeError("few candles")
    return dict(src=src, rows=r)


def gate(net, s):
    """30 gün, 4 saatlıq: OI, hesab long/short nisbəti və birjanın FAKTİKİ likvidasiyaları (yalnız Gate)."""
    r = net.get(f"https://api.gateio.ws/api/v4/futures/usdt/contract_stats?contract={s}_USDT&interval=4h&limit=180")
    return [dict(t=x["time"], oi=num(x.get("open_interest_usd")), ls=num(x.get("lsr_account")), px=num(x.get("mark_price")),
                 L=(num(x.get("long_liq_amount")) or 0) * (num(x.get("mark_price")) or 0), S=(num(x.get("short_liq_amount")) or 0) * (num(x.get("mark_price")) or 0)) for x in r]


def okx_liq(net, s):
    o = [(int(d["ts"]) / 1000, d["posSide"], num(d["sz"]) * CTVAL[s] * num(d["bkPx"])) for x in okx(net, f"public/liquidation-orders?instType=SWAP&uly={s}-USDT&state=filled&limit=100") for d in x["details"]]
    return dict(hours=round((max(a for a, *_ in o) - min(a for a, *_ in o)) / 3600, 1), n=len(o), long=sum(v for _, p, v in o if p == "long"), short=sum(v for _, p, v in o if p == "short"))


def fetch(now=None):
    now = now or dt.datetime.now(dt.timezone.utc); today = now.date(); net = Net(); raw = dict(now=now.isoformat(), src={}); t0 = time.time()
    ago = lambda n: (today - dt.timedelta(n)).isoformat()

    def job(name, key, fn):
        try:
            v = fn()
            if not v: raise RuntimeError("empty")
            raw[key] = v; raw["src"][name] = "ok"
        except Exception as e: raw[key] = None; raw["src"][name] = "failed: " + str(e)[:80]

    def chain_cm():     # bir host = ardıcıl sorğular (nəzakət)
        job("coinmetrics BTC", "cm_btc", lambda: coinmetrics(net, ["btc"], ["PriceUSD", "CapMVRVCur", "CapMrktCurUSD", "AdrActCnt", "TxCnt", "FeeTotNtv", "HashRate", "IssTotUSD", "FlowInExNtv", "FlowOutExNtv", "SplyCur"], ago(W4 + 1450))["BTC"])
        job("coinmetrics ETH", "cm_eth", lambda: coinmetrics(net, ["eth"], ["PriceUSD", "CapMVRVCur", "CapMrktCurUSD", "AdrActCnt", "TxCnt", "FeeTotNtv", "FlowInExNtv", "FlowOutExNtv", "SplyCur"], ago(W4 + 120))["ETH"])
        job("coinmetrics alts", "cm_alt", lambda: coinmetrics(net, CM_ALT, ["AdrActCnt", "CapMrktCurUSD"], ago(W4 + 120)))
        job("coinmetrics TRX+prices", "cm_px", lambda: coinmetrics(net, ["trx"], ["AdrActCnt", "PriceUSD"], ago(W4 + 120)) | coinmetrics(net, ["sol", "bnb", "avax", "sui", "near"], ["PriceUSD"], ago(W4 + 120)))
        if not raw["cm_btc"]: job("blockchain.info (fallback)", "bci", lambda: blockchain_info(net))

    def chain_llama():
        out = {}
        for s, c in TVL.items():
            try: out[s] = {day(p["date"]): p["tvl"] for p in net.get("https://api.llama.fi/v2/historicalChainTvl/" + c) if p["tvl"]}
            except Exception: pass
            time.sleep(.25)
        raw["tvl"] = out; raw["src"]["DefiLlama"] = "ok" if len(out) == len(TVL) else f"partial {len(out)}/{len(TVL)}" if out else "failed"

    def chain_mempool():
        job("mempool.space hashrate", "mp_hash", lambda: net.get("https://mempool.space/api/v1/mining/hashrate/3m"))
        job("mempool.space difficulty", "mp_diff", lambda: net.get("https://mempool.space/api/v1/difficulty-adjustment"))

    def chain_ultra():
        job("ultrasound.money staking", "us_stake", lambda: net.get("https://ultrasound.money/api/v2/fees/effective-balance-sum"))
        job("ultrasound.money supply", "us_rate", lambda: net.get("https://ultrasound.money/api/v2/fees/gauge-rates"))

    def chain_deriv():
        job("OKX open interest", "okx", lambda: okx_all(net)); job("Hyperliquid", "hl", lambda: hyperliquid(net)); job("Kraken Futures", "kr", lambda: kraken(net))
        job("OKX funding 7d", "fund7", lambda: okx_funding7(net))
        raw["cndl"], raw["gate"], raw["okxliq"] = {}, {}, {}
        for lab, key, fn, ss in (("candles 4h (OKX/Hyperliquid/Kraken)", "cndl", candles, LIQ), ("Gate stats+liquidations", "gate", gate, ["BTC", "ETH"]), ("OKX liquidations", "okxliq", okx_liq, ["BTC", "ETH"])):
            e = ""
            for s in ss:
                try: raw[key][s] = fn(net, s)
                except Exception as x: e = str(x)[:80]
            raw["src"][lab] = "ok" if len(raw[key]) == len(ss) else f"partial {len(raw[key])}/{len(ss)}" if raw[key] else "failed: " + e

    with cf.ThreadPoolExecutor(5) as ex:
        for f in [ex.submit(c) for c in (chain_cm, chain_llama, chain_mempool, chain_ultra, chain_deriv)]:
            try: f.result()
            except Exception as e: raw["src"]["internal"] = "failed: " + str(e)[:80]
    raw["requests"], raw["seconds"] = net.n, round(time.time() - t0, 1)
    return raw


# ---------- sıralar (yalnız keçmişə baxan) ----------
def grid(*maps):
    ds = [d for m in maps if m for d in (min(m), max(m))]
    if not ds: return []
    a, b = dt.date.fromisoformat(min(ds)), dt.date.fromisoformat(max(ds)); return [(a + dt.timedelta(i)).isoformat() for i in range((b - a).days + 1)]

def fill(m, ds, gap=STALE):
    """Boşluğu ən çox `gap` gün əvvəlki dəyərlə doldurur."""
    o, last, k = [], None, 0
    for d in ds:
        v = (m or {}).get(d)
        if v is not None: last, k = v, 0
        else: k += 1
        o.append(last if k <= gap else None)
    return o

def ma(x, n):
    o, s, c = [None] * len(x), 0.0, 0
    for i, v in enumerate(x):
        if v is not None: s += v; c += 1
        if i >= n and x[i - n] is not None: s -= x[i - n]; c -= 1
        if i >= n - 1 and c >= .9 * n: o[i] = s / c
    return o

def lr(a, b): return [math.log(p / q) if p and q and p > 0 and q > 0 else None for p, q in zip(a, b)]

def rz(x, n=W4, mn=365, last=False):
    """Sürüşən z (son n gün, ən azı mn müşahidə), ±3."""
    o = [None] * len(x)
    if last:
        w = [v for v in x[-n:] if v is not None]
        if not x or x[-1] is None or len(w) < mn: return None
        m = sum(w) / len(w); sd = math.sqrt(sum((v - m) ** 2 for v in w) / len(w)); return clip((x[-1] - m) / sd, 3) if sd > 1e-9 else None
    s = q = 0.0; c = 0
    for i, v in enumerate(x):
        if v is not None: s += v; q += v * v; c += 1
        if i >= n and x[i - n] is not None: s -= x[i - n]; q -= x[i - n] ** 2; c -= 1
        if v is not None and c >= mn:
            m = s / c; sd = math.sqrt(max(q / c - m * m, 0))
            if sd > 1e-9: o[i] = clip((v - m) / sd, 3)
    return o

def growth(a): return lr(ma(a, 30), ma(a, 90))                          # aktiv ünvan: 30g / 90g
def value(cap, a): return lr(ma(cap, 30), ma(a, 30))                    # kapital / aktiv ünvan (NVT-yə bənzər)
def tvl_growth(t, p):
    """TVL-in 90 günlük dəyişməsi minus qiymət dəyişməsinin yarısı (TVL-in bir hissəsi elə koinin qiymətidir)."""
    l = [math.log(a) - .5 * math.log(b) if a and b else None for a, b in zip(t, p)]
    return [None if i < 90 or v is None or l[i - 90] is None else v - l[i - 90] for i, v in enumerate(l)]

CYC = ("mvrv", "puell", "p200w")

def cycle_parts(px, mvrv, rev):
    """ln sıraları: MVRV, Puell (gündəlik mayner emissiyası, 7g / 365g), qiymət / 200 həftə."""
    return dict(mvrv=[math.log(v) if v and v > 0 else None for v in mvrv], puell=lr(ma(rev, 7), ma(rev, 365)), p200w=lr(px, ma(px, 1400)))


# ---------- oxuma ----------
def get(raw, k): return raw.get(k) or {}

def fresh(raw, m):
    """Son tarix köhnədirsə sıra istifadə olunmur (Coin Metrics-də DOT 2022-də, BNB 2019-da dayanıb)."""
    return bool(m) and (dt.date.fromisoformat(raw["now"][:10]) - dt.date.fromisoformat(max(m))).days <= STALE

def btc_series(raw):
    """BTC sıraları: Coin Metrics, yoxsa blockchain.info. → (tarixlər, {metrik: siyahı}, mənbə)"""
    b = get(raw, "cm_btc"); src = "Coin Metrics"
    if not fresh(raw, b.get("PriceUSD")): b, src = get(raw, "bci"), "blockchain.info"
    if not fresh(raw, b.get("PriceUSD")): return [], {}, None
    ds = grid(b["PriceUSD"]); s = {k: fill(v, ds) for k, v in b.items()}
    if "IssTotUSD" in s: s["rev"] = [i + (f or 0) * p if i and p else None for i, f, p in zip(s["IssTotUSD"], s.get("FeeTotNtv") or [0] * len(ds), s["PriceUSD"])]; s["iss"] = s["IssTotUSD"]
    elif "MinerRevUSD" in s: s["rev"] = s["iss"] = s["MinerRevUSD"]
    return ds, s, src

def cycle_calc(raw):
    ds, s, src = btc_series(raw)
    if not ds: return None
    none = [None] * len(ds); p = cycle_parts(s["PriceUSD"], s.get("CapMVRVCur", none), s.get("iss", none))
    z = {k: rz(p[k], last=True) for k in CYC}; v = [x for x in z.values() if x is not None]
    return dict(ds=ds, s=s, src=src, parts=p, z=z, comp=clip(-sum(v) / len(v), 2) if len(v) >= 2 else None)

def onchain_calc(raw):
    """{sym: dict(z, growth %, n…)} — yalnız həqiqi və təzə məlumatı olanlar."""
    out, adr = {}, {}
    ds, s, src = btc_series(raw)
    if ds and fresh(raw, (raw.get("cm_btc") or raw.get("bci") or {}).get("AdrActCnt")): adr["BTC"] = (s["AdrActCnt"], s.get("CapMrktCurUSD"))
    for k, m in [("ETH", get(raw, "cm_eth"))] + sorted(get(raw, "cm_alt").items()) + [("TRX", get(raw, "cm_px").get("TRX", {}))]:
        if fresh(raw, m.get("AdrActCnt")):
            d = grid(m["AdrActCnt"], m.get("CapMrktCurUSD")); adr[k] = (fill(m["AdrActCnt"], d), fill(m["CapMrktCurUSD"], d) if m.get("CapMrktCurUSD") else None)
    for k, (a, c) in adr.items():
        g = growth(a); zg = rz(g, last=True); zv = rz(value(c, a), last=True) if c else None; v = [x for x in (zg, None if zv is None else -zv) if x is not None]
        if v: out[k] = dict(z=clip(sum(v) / len(v), 2), basis="addr", g=g[-1], adr7=ma(a, 7)[-1])
    for k, t in get(raw, "tvl").items():
        p = (get(raw, "cm_eth") if k == "ETH" else get(raw, "cm_px").get(k, {})).get("PriceUSD")
        if not fresh(raw, t) or not fresh(raw, p): continue
        d = grid(p); T = fill(t, d); g = tvl_growth(T, fill(p, d)); z = rz(g, last=True)
        if z is None or not T[-1] or T[-1] < 5e7: continue
        if k in out: out[k]["tvl"] = T[-1]; out[k]["z"] = clip((2 * out[k]["z"] + z) / 3, 2); out[k]["basis"] = "addr+tvl"
        else: out[k] = dict(z=clip(z, 2), basis="tvl", g=g[-1], tvl=T[-1])
    return out

F_MID, F_SD = .10, .19     # BTC 7 günlük funding-in (illik) tipik səviyyəsi və yayılması; Hyperliquid 2023–2026, backtest.py

def deriv_calc(raw):
    """{sym: dict(z, f=illik funding, oi=$, …)}. Yüksək funding + artan OI = long tərəf sıx = mənfi z."""
    o, h, k, f7 = (get(raw, x) for x in ("okx", "hl", "kr", "fund7")); out = {}
    for s in PERP:
        snap = [x[s]["f"] for x in (h, k) if x.get(s) and x[s].get("f") is not None]; f = f7.get(s); w = 1.0
        if f is None:
            if not snap: continue
            f, w = sum(snap) / len(snap), .5       # ani funding səs-küylüdür: bal yarıya endirilir
        zf = clip((f - F_MID) / (F_SD if s in ("BTC", "ETH") else 1.5 * F_SD), 2); r = dict(f=f, avg7=s in f7, oi=sum(x[s]["oi"] for x in (o, h, k) if x.get(s) and x[s].get("oi")) or None)
        g = [x for x in get(raw, "gate").get(s, []) if x["oi"] and x["px"]]; zc = zf
        if len(g) >= 150:
            r["oi30"] = (g[-1]["oi"] / g[-1]["px"]) / (g[0]["oi"] / g[0]["px"]) - 1       # koinlə, qiymət təsiri çıxılıb
            zc = .7 * zf + .3 * clip(r["oi30"] / .20, 2) * (1 if zf > 0 else -1)
        r["z"] = clip(-w * zc, 2); out[s] = r
    return out


def crypto_z(raw, symbols):
    """1–3 aylıq üfüq. Hər bal [−2, 2] və ya None. cycle hamı üçün eynidir (bazar səviyyəli)."""
    def safe(fn, d):
        try: return fn(raw) or d
        except Exception: return d
    c, o, d = safe(cycle_calc, {}), safe(onchain_calc, {}), safe(deriv_calc, {}); r3 = lambda v: None if num(v) is None else round(clip(v, 2), 3)
    return {s: dict(onchain=r3((o.get(s) or {}).get("z")), cycle=r3(c.get("comp")), deriv=r3((d.get(s) or {}).get("z"))) for s in symbols}


# ---------- likvidasiya təxmini ----------
TIERS = [(5, .35), (10, .25), (25, .20), (50, .13), (100, .07)]     # (leverage, OI payı) — FƏRZİYYƏ, ölçülməyib
HALF_D, BINS, SPAN = 5.0, 24, .15                                    # mövqelərin yarı ömrü (gün) — fərziyyə; ±15%, hər biri 1.25%

def liq_map(rows, spot, tilt=0.0, half=HALF_D, mmr=.005, tiers=TIERS):
    """Giriş qiymətləri = son 30 günün həcmi (yarı ömürlə sönür); hər leverage üçün likvidasiya qiyməti;
    sonrakı şamların artıq toxunduğu səviyyələr silinir. tilt (−.25…+.25): sıx tərəfdə ≥25x payı artır, qarşı tərəfdə azalır."""
    n = len(rows); lo, hi = [math.inf] * (n + 1), [0.0] * (n + 1)
    lo[n], hi[n] = spot, spot
    for i in range(n - 1, -1, -1): lo[i], hi[i] = min(lo[i + 1], rows[i][2]), max(hi[i + 1], rows[i][1])
    B = [[0.0, 0.0] for _ in range(BINS)]; w = 2 * SPAN / BINS; tot = [0.0, 0.0]; end = rows[-1][0]
    for i, (t, h, l, c, v) in enumerate(rows):
        m = (v or 0) * .5 ** ((end - t) / 86400 / half) / 5
        for e in (l, l + .25 * (h - l), (h + l) / 2, l + .75 * (h - l), h):
            for L, sh in tiers:
                for k, sgn in ((0, 1), (1, -1)):
                    a = m * sh * (1 + sgn * tilt if L >= 25 else 1); q = e * (1 - sgn * (1 / L - mmr))
                    if (q >= lo[i + 1]) if k == 0 else (q <= hi[i + 1]): continue      # artıq likvidasiya olunub
                    tot[k] += a; j = math.floor((q / spot - 1 + SPAN) / w)
                    if 0 <= j < BINS: B[j][k] += a
    mx = max(max(b) for b in B) or 1.0
    bins = [[sig(spot * (1 - SPAN + (j + .5) * w), 5), round(b[0] / mx, 3), round(b[1] / mx, 3)] for j, b in enumerate(B)]
    near = [sum(b[k] for b in B) / tot[k] if tot[k] else None for k in (0, 1)]
    return bins, near

def liq_block(raw):
    out = {}; der = deriv_calc(raw)
    for s, c in get(raw, "cndl").items():
        rows = [r for r in c["rows"] if None not in r]
        if len(rows) < 60: continue
        spot = rows[-1][3]; d = der.get(s, {}); g = get(raw, "gate").get(s) or []; ls = g[-1]["ls"] if g else None
        tilt = .15 * clip(((d.get("f") or F_MID) - F_MID) / F_SD, 1) + (.10 * clip(math.log(ls) / math.log(2), 1) if ls else 0)
        bins, near = liq_map(rows, spot, tilt, mmr=.004 if s in ("BTC", "ETH") else .0065)
        up = max((b for b in bins if b[0] > spot), key=lambda b: b[2]); dn = max((b for b in bins if b[0] < spot), key=lambda b: b[1])
        pk = lambda b, k: dict(p=b[0], dist=round(b[0] / spot - 1, 4), size=b[k]) if b[k] > 0 else None
        o = dict(spot=sig(spot, 6), t=dt.datetime.fromtimestamp(rows[-1][0], dt.timezone.utc).isoformat(timespec="minutes")[:16], bins=bins, above=pk(up, 2), below=pk(dn, 1),
                 oi_usd=sig(d.get("oi")), funding_apr=sig(d.get("f"), 3), ls_accounts=sig(ls, 3), tilt=round(tilt, 3), src=c["src"],
                 in_range=[None if x is None else round(x, 2) for x in near])
        if g:
            a = lambda n: dict(long=sig(sum(x["L"] for x in g[-n:])), short=sig(sum(x["S"] for x in g[-n:])))
            o["actual_gate"] = {"d1": a(6), "d7": a(42)}
        q = get(raw, "okxliq").get(s)
        if q: o["actual_okx"] = dict(hours=q["hours"], n=q["n"], long=sig(q["long"]), short=sig(q["short"]))
        out[s] = o
    return out


# ---------- hesabat ----------
def phase(mvrv, mayer, p200w, dd, z):
    """Qaydalar əvvəlcədən yazılıb, tarixə uyğunlaşdırılmayıb. İlk uyğun gələn götürülür."""
    if mayer is None: return "unknown", "məlumat yoxdur"
    hot = (mvrv or 0) >= 3 or mayer >= 2 or (z is not None and z <= -1.75)
    if hot: return "overheated", "həddən artıq qızma"
    if mayer >= 1: return ("recovery", "bərpa") if dd <= -.35 else ("bull", "yüksəliş")
    if (mvrv is not None and mvrv < 1) or (p200w is not None and p200w < 1): return "deep_bear", "dərin düşüş (dib zonası ola bilər, dibin vaxtını göstərmir)"
    return ("bear", "düşüş") if dd <= -.25 else ("correction", "korreksiya")

def ex(a): return [None if v is None else math.exp(v) for v in a]
def at(x, n=0): return x[-1 - n] if x and len(x) > n else None
def chg(x, n): return x[-1] / x[-1 - n] - 1 if x and len(x) > n and x[-1] and x[-1 - n] else None
def tail(x, n):
    v = [a for a in (x or [])[-n:] if a is not None]; return sum(v) / len(v) if len(v) >= .7 * n else None
def total(x, n):
    v = tail(x, n); return None if v is None else v * n

def _cycle(raw, c):
    s = c["s"]; p = s["PriceUSD"]; m200 = at(ma(p, 200)); m200w = at(ma(p, 1400)); today = dt.date.fromisoformat(raw["now"][:10])
    pk = max(range(len(p)), key=lambda i: p[i] or 0); mv = at(s.get("CapMVRVCur")); mayer = p[-1] / m200 if m200 else None; r200 = p[-1] / m200w if m200w else None
    dd = p[-1] / p[pk] - 1; pu = at(ex(c["parts"]["puell"])); code, label = phase(mv, mayer, r200, dd, c["comp"]); f = lambda v, t: None if v is None else t
    df = get(raw, "mp_diff"); left = None
    if df.get("nextRetargetHeight"): left = round((1050000 - (df["nextRetargetHeight"] - df["remainingBlocks"])) / 144)
    ev = [f(mv, f"MVRV {mv or 0:.2f} ({'orta sahib zərərdə' if (mv or 9) < 1 else 'orta sahib mənfəətdə'})"), f(mayer, f"qiymət / 200 gün = {mayer or 0:.2f}"), f(r200, f"qiymət / 200 həftə = {r200 or 0:.2f}"),
          f"zirvədən {dd * 100:.0f}% ({c['ds'][pk]})", f(pu, f"Puell {pu or 0:.2f}"), f"halvinqdən {(today - HALVING).days} gün"]
    return dict(date=c["ds"][-1], src=c["src"], phase=code, label=label, evidence=[e for e in ev if e], price=sig(p[-1], 6), mvrv=sig(mv), mvrv_z4y=sig(c["z"]["mvrv"], 3), mayer=sig(mayer), ma200=sig(m200, 5),
                ma200w=sig(m200w, 5), p_200w=sig(r200), puell=sig(pu), ath=sig(p[pk], 6), ath_date=c["ds"][pk], dd=sig(dd), halving_days=(today - HALVING).days, next_halving_days=left,
                z=None if c["comp"] is None else round(c["comp"], 2), note="3–4 tsikl var: faza təsvirdir, proqnoz deyil")

def _chain(s, ds, oc):
    """BTC və ETH üçün ümumi ədədlər."""
    p = s["PriceUSD"]; a = s.get("AdrActCnt"); nf = [i - o if i is not None and o is not None else None for i, o in zip(s.get("FlowInExNtv") or [], s.get("FlowOutExNtv") or [])]
    fee = [x * y if x is not None and y else None for x, y in zip(s.get("FeeTotNtv") or [], p)]; n30 = total(nf, 30); sp = at(s.get("SplyCur"))
    return dict(date=ds[-1], price=sig(p[-1], 6), chg30=sig(chg(p, 30)), chg90=sig(chg(p, 90)), mvrv=sig(at(s.get("CapMVRVCur"))), addr7=sig(tail(a, 7)), addr_30v90=sig(math.exp(growth(a)[-1]) - 1) if a and growth(a)[-1] is not None else None,
                tx7=sig(tail(s.get("TxCnt"), 7)), fees7_usd=sig(tail(fee, 7)), exch_net30=sig(n30), exch_net30_pct=sig(n30 / sp) if n30 is not None and sp else None, exch_outlier=bool(n30) and max((abs(v) for v in nf[-30:] if v is not None), default=0) > .3 * abs(n30), supply=sig(sp, 6),
                cap_per_addr=sig(math.exp(value(s["CapMrktCurUSD"], a)[-1])) if a and s.get("CapMrktCurUSD") and value(s["CapMrktCurUSD"], a)[-1] is not None else None, onchain_z=None if not oc else round(oc["z"], 2))

def _miners(raw, ds, s):
    hr = s.get("HashRate"); rev = s.get("rev"); o = {}
    if hr:     # TH/s
        h30, h60 = ma(hr, 30), ma(hr, 60); r = lr(h30, h60); st = None
        if r[-1] is not None:
            cross = next((i for i in range(1, len(r)) if r[-1 - i] is None or (r[-1 - i] > 0) != (r[-1] > 0)), None)
            st = "capitulation" if r[-1] < 0 else "recovery" if cross and cross <= 60 else "expansion"
        o = dict(date=ds[-1], hash7_eh=sig(tail(hr, 7) / 1e6) if tail(hr, 7) else None, hash30_eh=sig(h30[-1] / 1e6) if h30[-1] else None, hash60_eh=sig(h60[-1] / 1e6) if h60[-1] else None,
                 ribbon=sig(r[-1]), ribbon_state=st, ribbon_days=cross if r[-1] is not None else None, hash_chg90=sig(chg(h30, 90)))
    if rev:
        r7, h7 = tail(rev, 7), tail(hr, 7); fee = [a * b if a is not None and b else None for a, b in zip(s.get("FeeTotNtv") or [], s["PriceUSD"])]; f7 = tail(fee, 7)
        hp = lr(ma(rev, 7), ma(hr, 7)) if hr else None
        o.update(rev7_usd=sig(r7), fee_share=sig(f7 / r7) if f7 is not None and r7 else None, puell=sig(at(ex(lr(ma(s["iss"], 7), ma(s["iss"], 365))))),
                 hashprice_usd_ph_day=sig(r7 / h7 * 1000) if r7 and h7 else None, hashprice_chg90=sig(math.exp(hp[-1] - hp[-91]) - 1) if hp and len(hp) > 91 and hp[-1] is not None and hp[-91] is not None else None)
    d, m = get(raw, "mp_diff"), get(raw, "mp_hash")
    if d: o.update(diff_next_est=sig(num(d.get("difficultyChange")) / 100, 3) if num(d.get("difficultyChange")) is not None else None, diff_prev=sig(num(d.get("previousRetarget")) / 100, 3) if num(d.get("previousRetarget")) is not None else None,
                   diff_next_date=day(d["estimatedRetargetDate"] / 1000) if d.get("estimatedRetargetDate") else None)
    if m.get("currentDifficulty"): o["difficulty_t"] = sig(m["currentDifficulty"] / 1e12)
    if m.get("currentHashrate"): o["hash_now_eh"] = sig(m["currentHashrate"] / 1e18)
    return o

def crypto_report(raw):
    def block(fn):
        try: return fn()
        except Exception as e: return {"error": f"{type(e).__name__}: {str(e)[:80]}"}
    c = block(lambda: cycle_calc(raw)); ok = isinstance(c, dict) and "ds" in c; oc = block(lambda: onchain_calc(raw)); oc = {} if "error" in oc else oc; de = block(lambda: deriv_calc(raw)); de = {} if "error" in de else de

    def btc():
        ds, s = c["ds"], c["s"]; o = _chain(s, ds, oc.get("BTC")); hr = tail(s.get("HashRate"), 7); o["hash7_eh"] = sig(hr / 1e6) if hr else None
        d = de.get("BTC") or {}; o.update(funding_apr=sig(d.get("f"), 3), oi_usd=sig(d.get("oi")), oi30=sig(d.get("oi30"), 3)); return o

    def eth():
        m = get(raw, "cm_eth"); o = {}
        if fresh(raw, m.get("PriceUSD")):
            ds = grid(m["PriceUSD"]); s = {k: fill(v, ds) for k, v in m.items()}; o = _chain(s, ds, oc.get("ETH")); o["supply_chg365"] = sig(chg(s.get("SplyCur"), 365))
            if ok:
                b = dict(zip(c["ds"], c["s"]["PriceUSD"])); r = [x / b[d] if x and b.get(d) else None for d, x in zip(ds, s["PriceUSD"])]
                m2 = at(ma(r, 200)); o.update(ethbtc=sig(r[-1]), ethbtc_chg90=sig(chg(r, 90)), ethbtc_vs200=sig(r[-1] / m2 - 1) if r[-1] and m2 else None)
        st, g = num(get(raw, "us_stake").get("sum")), get(raw, "us_rate").get("d30") or {}
        if st: o["staked_eth"] = sig(st / 1e9); o["staked_share"] = sig(st / 1e9 / o["supply"]) if o.get("supply") else None
        if g: o.update(supply_growth_yr=sig(g.get("supply_growth_rate_yearly")), burn_yr_eth=sig((g.get("burn_rate_yearly") or {}).get("eth")), issue_yr_eth=sig((g.get("issuance_rate_yearly") or {}).get("eth")))
        t = get(raw, "tvl").get("ETH")
        if fresh(raw, t): T = fill(t, grid(t)); o.update(tvl_usd=sig(T[-1]), tvl_chg30=sig(chg(T, 30)), tvl_chg90=sig(chg(T, 90)))
        d = de.get("ETH") or {}; o.update(funding_apr=sig(d.get("f"), 3), oi_usd=sig(d.get("oi")), oi30=sig(d.get("oi30"), 3)); return o

    coins = {s: dict(onchain=round(oc[s]["z"], 2) if s in oc else None, basis=oc.get(s, {}).get("basis"), tvl=sig(oc.get(s, {}).get("tvl"), 3),
                     deriv=round(de[s]["z"], 2) if s in de else None, f=sig(de.get(s, {}).get("f"), 3), oi=sig(de.get(s, {}).get("oi"), 3)) for s in sorted(set(oc) | set(de))}
    return clean(dict(generated=raw["now"][:16], cycle=block(lambda: _cycle(raw, c)) if ok else None, btc=block(btc) if ok else None, eth=block(eth), miners=block(lambda: _miners(raw, c["ds"], c["s"]) if ok else _miners(raw, [], {})),
                      liq=dict(estimate=True, note="TƏXMİN: OI, funding və həcm tarixçəsindən model; birja məlumatı deyil. long/short = maksimuma nisbətən ölçü", coins=block(lambda: liq_block(raw))),
                      coins=coins, src=raw["src"], requests=raw.get("requests")))


if __name__ == "__main__":
    R = fetch(); print(json.dumps(crypto_report(R), ensure_ascii=False, allow_nan=False)); print(json.dumps(crypto_z(R, PERP + ["TON"])))
