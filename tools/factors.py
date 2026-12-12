"""Analizin əlavə parametrləri: multipllər, maliyyə əmsalları, artım, analitik sentimenti, xəbərlər,
bazar sentimenti və Monte Carlo. analyze.py istifadə edir. Yalnız standart kitabxana."""
import email.utils, json, math, random, re, statistics, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

clip = lambda v, a: max(-a, min(a, v))
raw = lambda d, k: d.get(k, {}).get("raw") if isinstance(d.get(k), dict) else d.get(k)
num = lambda v: v if isinstance(v, (int, float)) and math.isfinite(v) else None

# Çəkilər (səhm). Məlumatı olmayan komponent çıxarılır, qalanların çəkisi yenidən 100%-ə gətirilir.
# Yeni komponentlər (12.12.2026): research = proqnoz dəyişmələri, insider, inst = institusional + short, tech = trend/momentum + alfa.
# tech-in çəkisi qəsdən kiçikdir: 220 səhm × 10 illik yoxlamada əlaqə statistik əhəmiyyətli çıxmadı. insider/inst/research tarixi yoxlanmayıb.
WEIGHTS = {"multiples": .20, "ratios": .20, "growth": .15, "research": .13, "news": .10, "analyst": .08, "insider": .05, "inst": .04, "tech": .05}
CWEIGHTS = {"news": .50, "onchain": .15, "deriv": .05}; CYCLE_W = .10      # kripto; sübut zəifdir, ona görə kiçikdir
IC = 0.05            # siqnalın gücü (Grinold: düzəliş = IC × volatillik × √t × bal); qəsdən kiçikdir
MC_PATHS = 4000


# ---------- fundamental ----------
MODULES = "financialData,assetProfile,defaultKeyStatistics,summaryDetail,calendarEvents,upgradeDowngradeHistory"

def fundamentals(q):
    """quoteSummary cavabından multipllər, əmsallar, artım və analitik məlumatı."""
    fd, ks, sd = (q.get(k) or {} for k in ("financialData", "defaultKeyStatistics", "summaryDetail"))
    sector = (q.get("assetProfile") or {}).get("sector")
    same = fd.get("financialCurrency") == sd.get("currency")     # hesabat və səhm valyutası fərqlidirsə multipl qarışıq olur (TSM, ASML)
    bank = sector == "Financial Services"                        # borc/EV göstəriciləri bank və brokerlərdə müqayisəli deyil
    cap = num(raw(sd, "marketCap")); fcf = num(raw(fd, "freeCashflow"))
    f = dict(
        fpe=num(raw(sd, "forwardPE") or raw(ks, "forwardPE")), pe=num(raw(sd, "trailingPE")), peg=num(raw(ks, "pegRatio")),
        pb=num(raw(ks, "priceToBook")) if same else None,
        ps=num(raw(sd, "priceToSalesTrailing12Months")) if same else None,
        evebitda=num(raw(ks, "enterpriseToEbitda")) if same and not bank else None,
        fcfy=fcf / cap if same and not bank and fcf is not None and cap else None,
        roe=num(raw(fd, "returnOnEquity")), roa=num(raw(fd, "returnOnAssets")),
        opm=num(raw(fd, "operatingMargins")), npm=num(raw(fd, "profitMargins")),
        de=num(raw(fd, "debtToEquity")) if not bank else None, cr=num(raw(fd, "currentRatio")) if not bank else None,
        revg=num(raw(fd, "revenueGrowth")), epsg=num(raw(fd, "earningsGrowth")), rec=num(raw(fd, "recommendationMean")))
    now = time.time(); up = dn = 0
    for h in (q.get("upgradeDowngradeHistory") or {}).get("history", []):
        if now - (h.get("epochGradeDate") or 0) > 45 * 86400: continue
        a, t = h.get("action"), h.get("priceTargetAction")
        if a == "up" or (a != "down" and t == "Raises"): up += 1
        elif a == "down" or t == "Lowers": dn += 1
    f.update(tup=up, tdn=dn)
    dates = ((q.get("calendarEvents") or {}).get("earnings") or {}).get("earningsDate") or []
    f["earn"] = dates[0].get("fmt") if dates and isinstance(dates[0], dict) else None
    return f


# ---------- xəbərlər ----------
POS = r"beats?|beat|tops?|topped|surges?|surged|soars?|soared|jumps?|jumped|rall(?:y|ies|ied)|gains?|gained|rises?|rose|climbs?|climbed|upgrades?|upgraded|raises?|raised|record|strong|stronger|growth|outperforms?|bullish|rebounds?|wins?|won|approv(?:es|al|ed)|expands?|boosts?|boosted|buyback|profits?|optimis\w+|breakthrough|upside|undervalued|inflows?|adoption|partnership"
NEG = r"miss(?:es|ed)?|falls?|fell|drops?|dropped|plunges?|plunged|sinks?|sank|slumps?|slumped|tumbles?|tumbled|slides?|slid|declines?|declined|loss(?:es)?|lost|downgrades?|downgraded|cuts?|lowers?|lowered|weak|weaker|bearish|lawsuits?|sued?|probes?|investigat\w+|recalls?|warns?|warned|warning|fears?|risks?|layoffs?|fraud|bankrupt\w*|crash(?:es|ed)?|selloff|sell-off|hack(?:ed)?|outflows?|overvalued|halts?|delays?|delayed|fines?|fined|bailout|bruising|damaged"
RP, RN = (re.compile(rf"\b(?:{p})\b", re.I) for p in (POS, NEG))
COIN = dict(BTC="Bitcoin", ETH="Ethereum", SOL="Solana", XRP="XRP", BNB="BNB", ADA="Cardano", DOGE="Dogecoin", AVAX="Avalanche AVAX", DOT="Polkadot",
            LINK="Chainlink", TRX="TRON TRX", LTC="Litecoin", BCH="Bitcoin Cash", XLM="Stellar XLM", SUI="SUI blockchain", APT="Aptos", NEAR="NEAR Protocol",
            ATOM="Cosmos ATOM", HBAR="Hedera HBAR", TON="Toncoin", SHIB="Shiba Inu", UNI="Uniswap", ICP="Internet Computer ICP", ETC="Ethereum Classic",
            FIL="Filecoin", AAVE="Aave")

def title_sign(t):
    p, n = len(RP.findall(t)), len(RN.findall(t))
    return (p > n) - (n > p)

def news(y, sym, kind):
    """Son 10 günün başlıqları → müsbət/mənfi say. Sadə lüğət üsuludur, mətni oxumur."""
    items = []
    if kind == "stock":
        for x in y.get(f"https://query2.finance.yahoo.com/v1/finance/search?q={urllib.parse.quote(sym)}&newsCount=20&quotesCount=0").get("news", []):
            rel = x.get("relatedTickers") or []
            if sym in rel and len(rel) <= 6: items.append((x.get("providerPublishTime") or 0, x.get("title") or "", x.get("link") or ""))
    else:
        q = urllib.parse.quote(f'"{COIN.get(sym, sym)}" crypto when:10d')
        root = ET.fromstring(y.op.open(f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en", timeout=20).read())
        for it in list(root.iter("item"))[:25]:
            d = email.utils.parsedate_to_datetime(it.findtext("pubDate")).timestamp()
            items.append((d, re.sub(r"\s+-\s+[^-]+$", "", it.findtext("title") or ""), it.findtext("link") or ""))
    seen, out = set(), []
    for t, title, link in sorted(items, reverse=True):
        k = title.lower()[:60]
        if not title or k in seen or time.time() - t > 10 * 86400: continue
        seen.add(k); out.append((title_sign(title), title, link))
    if len(out) < 3: return None
    pos, neg = sum(s > 0 for s, *_ in out), sum(s < 0 for s, *_ in out)
    top = sorted(out, key=lambda o: -abs(o[0]))[:3]
    return dict(n=len(out), pos=pos, neg=neg, z=clip(3 * (pos - neg) / (len(out) + 3), 2), top=[dict(s=s, t=t[:140], u=u) for s, t, u in top])


# ---------- bazar sentimenti ----------
def market(y, btc_closes):
    """−1 (risk-off) … +1 (risk-on). Səhm: S&P 500 / MA200 + VIX. Kripto: BTC / MA200 + Fear & Greed."""
    m = dict(stock=0.0, crypto=0.0)
    try:
        c = [x for x in y.chart("%5EGSPC", "2y")["indicators"]["quote"][0]["close"] if x]; m["spx"] = c[-1]; m["spx200"] = c[-1] / (sum(c[-200:]) / 200) - 1
        m["stock"] += .5 * clip(m["spx200"] / .05, 1)
    except Exception: pass
    try:
        m["vix"] = y.chart("%5EVIX", "5d")["meta"]["regularMarketPrice"]; m["stock"] += .5 * clip((20 - m["vix"]) / 10, 1)
    except Exception: pass
    if btc_closes and len(btc_closes) >= 200:
        m["btc200"] = btc_closes[-1] / (sum(btc_closes[-200:]) / 200) - 1; m["crypto"] += .5 * clip(m["btc200"] / .20, 1)
    try:
        d = json.loads(y.op.open("https://api.alternative.me/fng/?limit=1", timeout=15).read())["data"][0]
        m["fng"] = int(d["value"]); m["crypto"] += .5 * (m["fng"] - 50) / 50
    except Exception: pass
    return m


# ---------- ballar ----------
def pct_rank(v, pool): return (sum(x < v for x in pool) + .5 * sum(x == v for x in pool)) / len(pool)

def score_all(res, mkt):
    """Hər aktivə z (−2.5…+2.5) və 0–100 ballar verir. Multipl və əmsallar eyni sektorla müqayisə olunur (≥6 ad), yoxsa bütün səhmlərlə."""
    inv = lambda k: lambda f: 1 / f[k] if f.get(k) else None               # 1/multipl: mənfi P/E avtomatik ən pis olur
    plain, minus = (lambda k: lambda f: f.get(k)), (lambda k: lambda f: None if f.get(k) is None else -f[k])
    groups = {"multiples": [inv("fpe"), inv("pe"), inv("pb"), inv("ps"), inv("evebitda"), plain("fcfy")],
              "ratios": [plain("roe"), plain("roa"), plain("opm"), plain("npm"), minus("de"), plain("cr")],
              "growth": [plain("revg"), plain("epsg")]}
    st = [r for r in res.values() if r["kind"] == "stock" and r.get("f")]
    def traw(r):      # texniki + alfa bir yerdə (bir-biri ilə 0.86 korrelyasiyadadır, iki dəfə sayılmasın)
        v = [x["z"] for x in (r.get("tech"), r.get("alpha")) if x and x.get("z") is not None]
        return sum(v) / len(v) if v else None
    tp = [v for v in map(traw, st) if v is not None]
    for r in st:
        peers = [x for x in st if x["sector"] == r["sector"]]
        if len(peers) < 6: peers = st
        z = {}
        for g, fs in groups.items():
            ps = []
            for fn in fs:
                v = fn(r["f"])
                if v is not None: ps.append(pct_rank(v, [w for w in (fn(x["f"]) for x in peers) if w is not None]))
            if len(ps) >= 2 or (g == "growth" and ps): z[g] = (sum(ps) / len(ps) - .5) * 4
        f = r["f"]
        if f["rec"] is not None:   # reytinq (1 = güclü al … 5 = sat) + son 45 gündə hədəf qaldıran/endirənlər
            z["analyst"] = clip(.5 * (2.2 - f["rec"]) / .4 + .5 * 2 * (f["tup"] - f["tdn"]) / (f["tup"] + f["tdn"] + 2), 2)
        if r.get("news"): z["news"] = r["news"]["z"]
        for k in ("research", "insider", "inst"):
            o = (r.get("own") or {}).get(k)
            if o and o.get("z") is not None: z[k] = o["z"]
        if traw(r) is not None: z["tech"] = (pct_rank(traw(r), tp) - .5) * 4
        r["z"] = z; w = sum(WEIGHTS[k] for k in z)
        r["zraw"] = sum(WEIGHTS[k] * v for k, v in z.items()) / w if w else 0.0
    if len(st) > 2:
        mu, sd = statistics.mean(r["zraw"] for r in st), statistics.pstdev([r["zraw"] for r in st]) or 1
    for r in res.values():
        if r["kind"] == "stock": own = clip((r["zraw"] - mu) / sd, 2) if r.get("f") and len(st) > 2 else 0.0
        else:
            cx = r.get("cx") or {}; r["z"] = {"news": r["news"]["z"]} if r.get("news") else {}
            r["z"].update({k: cx[k] for k in ("onchain", "deriv") if cx.get(k) is not None})
            own = sum(w * r["z"].get(k, 0) for k, w in CWEIGHTS.items())
        # kripto dövrü (MVRV, Puell, 200 həftə) bütün koinlərə eynidir: bala yox, bazar hissəsinə kiçik çəki ilə düşür
        r["zown"] = own; r["ztot"] = clip(own + .5 * mkt[r["kind"]] + (CYCLE_W * ((r.get("cx") or {}).get("cycle") or 0) if r["kind"] == "crypto" else 0), 2.5)
        r["score"] = round(50 * (1 + math.erf(own / math.sqrt(2))))
        r["parts"] = {k: round((v + 2) * 25) for k, v in r["z"].items()}


# ---------- Monte Carlo ----------
def monte_carlo(sym, lr, days, drift, n=MC_PATHS):
    """Real gündəlik gəlirlərin 5 günlük bloklarından n yol (qalın quyruqlar saxlanılır), mərkəzi = gözlənti."""
    rng = random.Random(f"{sym}{days}"); m = sum(lr) / len(lr)
    blocks = [sum(lr[i:i+5]) - 5 * m for i in range(len(lr) - 4)]
    k = round(days / 5); sc = math.sqrt(days / (5 * k))
    x = sorted(math.exp(drift + sc * sum(rng.choices(blocks, k=k))) - 1 for _ in range(n)); q = lambda p: x[int(p * (n - 1))]
    return dict(up=sum(v > 0 for v in x) / n, up10=sum(v >= .10 for v in x) / n, dn15=sum(v <= -.15 for v in x) / n,
                p5=q(.05), p25=q(.25), p75=q(.75), p95=q(.95))

def portfolio_mc(res, pos, n=5000):
    """pos: {sym: $}. Bütün aktivlər eyni günlərin blokları ilə birlikdə simulyasiya olunur (korrelyasiya saxlanılır).
    VaR95 yön fərziyyəsi olmadan (ehtiyatlı), P5/P50/P95 gözləntilərlə."""
    pos = {s: v for s, v in pos.items() if s in res and v > 0}
    if not pos: return None
    stk = [s for s in pos if res[s]["kind"] == "stock"]; base = stk or list(pos)
    dates = sorted(set.intersection(*(set(res[s]["ser"]) for s in base)))[-253:]
    R = {}
    for s in pos:
        ser = res[s]["ser"]; ds = sorted(ser); j = 0; px = []
        for d in dates:
            while j + 1 < len(ds) and ds[j+1] <= d: j += 1
            px.append(ser[ds[j]])
        lr = [math.log(b / a) for a, b in zip(px, px[1:])]; m = sum(lr) / len(lr); R[s] = [v - m for v in lr]
    L = len(dates) - 1
    if L < 60: return None
    B = {s: [sum(r[i:i+5]) for i in range(L - 4)] for s, r in R.items()}; tot = sum(pos.values()); out = {"total": round(tot, 2)}
    for k, days in (("m1", 21), ("m3", 63)) if stk else (("m1", 30), ("m3", 90)):
        rng = random.Random(7); nb = round(days / 5); sc = math.sqrt(days / (5 * nb)); flat, exp = [], []
        for _ in range(n):
            idx = rng.choices(range(L - 4), k=nb); a = b = 0.0
            for s, v in pos.items():
                g = v * math.exp(sc * sum(B[s][i] for i in idx)); a += g; b += g * (1 + res[s][k]["E"])
            flat.append(a); exp.append(b)
        flat.sort(); exp.sort(); q = lambda x, p: x[int(p * (n - 1))]
        out[k] = dict(var95=round(tot - q(flat, .05), 2), p5=round(q(exp, .05), 2), p50=round(q(exp, .5), 2), p95=round(q(exp, .95), 2),
                      up=sum(v > tot for v in exp) / n)
    return out
