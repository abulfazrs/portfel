"""Portfel analizi — "Analiz et" düyməsi bunu işə salır (serve.py → /api/analyze).

Agentlərin 11.12.2026-da istifadə etdiyi üsulu avtomatik təkrarlayır:
  1. Gözlənti (1 və 3 ay, median):
       səhm   = orta( analitik orta hədəfinin drifti , tarixi şərti gəlir )
       kripto = tarixi şərti gəlir (analitik hədəfi yoxdur)
     Tarixi şərti gəlir: son 5 ildə qiymətin MA200-dən sapması (z) indikinə ±0.5 yaxın olan günlərdən
     sonrakı 21/63 (kripto 30/90) günün median log gəliri.
     Üstünə kiçik düzəliş (factors.py): IC × σ√t × bal. Bal = qiymət multiplləri, maliyyə əmsalları, artım,
     xəbərlər, analitik dəyişiklikləri (səhm); xəbərlər (kripto); hər ikisində bazar sentimenti.
     Monte Carlo (5 günlük bloklar): artım ehtimalı, ~50% aralıq, pis/yaxşı ssenari.
  2. Plan (istifadəçinin qaydası): yalnız həm 1, həm 3 ayda gözləntisi ən yüksək olanlar —
     iki sıranın pisinə görə (maximin) sıralanır; hər iki gözlənti > 0 və Monte Carlo artım ehtimalı > 50% olmalıdır;
     portfelin 3 aylıq VaR95-i limiti keçirsə, ən riskli plan aktivi növbəti ilə əvəz olunur;
     təsdiqlənmiş limitlər (trader/portfolio-limits.json) mövcud mövqelər daxil yoxlanır.
  3. Stop = limit − 2×ATR(14), hədəflər +1R / +2R; hər bilet maks. itki və R/R ≥ 2 yoxlanır.
Nəticə: reports/analysis.json və trader/orders-plan-<tarix>.json (PAPER, göndərilmir).
"""
import concurrent.futures as cf, datetime, glob, http.cookiejar, json, math, os, statistics, sys, threading, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import factors as fx  # noqa: E402
import onchain as oc, ownership as ow, technical as ta  # noqa: E402
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
CRYPTO = ["BTC", "ETH", "SOL", "XRP", "BNB", "ADA", "DOGE", "AVAX", "DOT", "LINK", "TRX", "LTC", "BCH", "XLM", "SUI",
          "APT", "NEAR", "ATOM", "HBAR", "TON", "SHIB", "UNI", "ICP", "ETC", "FIL", "AAVE"]
# Yahoo-da adı fərqli olan kriptolar (sadə adla ya tapılmır, ya da başqa koinin qiyməti gəlir)
YAHOO_ALIAS = {"UNI-USD": "UNI7083-USD", "TON-USD": "TON11419-USD", "SUI-USD": "SUI20947-USD", "APT-USD": "APT21794-USD",
               "PEPE-USD": "PEPE24478-USD", "ARB-USD": "ARB11841-USD", "POL-USD": "POL28321-USD"}
EXTRA_STOCKS = ["BG", "LPLA", "MPC", "AA", "LVS", "TSM", "ASML", "MU", "NVDA", "AVGO"]

def base_stocks():
    """Yoxlanan səhmlər: S&P 500 (sp500.json, update_sp500.py yeniləyir) + əvvəlki siyahı (ips.json) + əlavələr."""
    rd = lambda f: json.load(open(os.path.join(HERE, f), encoding="utf-8"))
    return set(rd("sp500.json")["symbols"]) | {r["sym"] for r in rd("ips.json")} | set(EXTRA_STOCKS)

N_PLAN = 5   # istifadəçi qaydası (12.12.2026): plan = ən yaxşı 5 namizəd (səhm + kripto birgə), artıq yox

STATUS = {"state": "idle", "done": 0, "total": 0, "msg": "", "error": None}


class Yahoo:
    def __init__(self):
        cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        self.op.addheaders = [("User-Agent", UA)]
        try: self.op.open("https://fc.yahoo.com", timeout=10)
        except Exception: pass
        try: self.crumb = self.op.open("https://query2.finance.yahoo.com/v1/test/getcrumb", timeout=10).read().decode()
        except Exception: self.crumb = None

    def get(self, url):
        err = None
        for k in range(3):
            try: return json.loads(self.op.open(url, timeout=25).read())
            except Exception as e:
                err = e; time.sleep(1 + k)
        raise err

    def chart(self, sym, rng="5y"):
        r = self.get(f"https://query2.finance.yahoo.com/v8/finance/chart/{YAHOO_ALIAS.get(sym, sym)}?range={rng}&interval=1d")["chart"]["result"][0]
        return r

    def analyst(self, sym):
        if not self.crumb: return {}
        q = self.get(f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{sym}?modules={fx.MODULES},{','.join(ow.EXTRA_MODULES)}&crumb={self.crumb}")
        q = q["quoteSummary"]["result"][0]; fd = q.get("financialData", {})
        g = lambda k: fd.get(k, {}).get("raw") if isinstance(fd.get(k), dict) else fd.get(k)
        return dict(tgt=g("targetMeanPrice"), n=g("numberOfAnalystOpinions"), sector=q.get("assetProfile", {}).get("sector"), f=fx.fundamentals(q), own=ownership(q))


def ownership(q):
    """İnsayder, institusional və proqnoz dəyişmələri; biri alınmasa qalanları işləyir."""
    out = {}
    for k, fn in (("insider", ow.insider), ("inst", ow.institutional), ("research", ow.research)):
        try: out[k] = fn(q)
        except Exception: out[k] = None
    return out


def tech(q):
    """Boş günləri bütün sıralardan birlikdə çıxarıb texniki göstəriciləri hesablayır."""
    d = [x for x in zip(q["close"], q["high"], q["low"], q["volume"]) if x[0]]
    try: return ta.technical(*map(list, zip(*d)))
    except Exception: return None


def cond_hist(c, h):
    if len(c) < 200 + h + 100: return None, 0
    dev = [math.log(c[i] / (sum(c[i-199:i+1]) / 200)) for i in range(199, len(c))]
    mu, sd = statistics.mean(dev), statistics.pstdev(dev); z = (dev[-1] - mu) / sd
    fw = [math.log(c[j+199+h] / c[j+199]) for j, d in enumerate(dev) if j + 199 + h < len(c) and abs((d - mu) / sd - z) <= 0.5]
    return (statistics.median(fw) if len(fw) >= 30 else None), len(fw)


def evaluate(y, sym, kind):
    r = y.chart(sym + "-USD" if kind == "crypto" else sym)
    cl = r["indicators"]["quote"][0]["close"]; c = [x for x in cl if x]; p = r["meta"]["regularMarketPrice"]
    per = 365 if kind == "crypto" else 252
    if len(c) < per + 1: return None
    lr = [math.log(c[i] / c[i-1]) for i in range(len(c) - per, len(c))]
    sig = statistics.stdev(lr) * math.sqrt(per)
    a = {}
    if kind == "stock":
        try: a = y.analyst(sym)
        except Exception: a = {}
    out = dict(sym=sym, kind=kind, price=p, vol=sig, atr=atr(r["indicators"]["quote"][0]), sector=a.get("sector") or ("Crypto" if kind == "crypto" else None),
               tgt=a.get("tgt"), nan=a.get("n"), f=a.get("f"), own=a.get("own"), tech=tech(r["indicators"]["quote"][0]), lr=lr, closes=c[-200:],
               ser={datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date(): x for t, x in zip(r["timestamp"][-400:], cl[-400:]) if x})
    try: out["news"] = fx.news(y, sym, kind)
    except Exception: out["news"] = None
    for k, (t, d) in {"m1": (1/12, 30 if kind == "crypto" else 21), "m3": (0.25, 90 if kind == "crypto" else 63)}.items():
        hm, n = cond_hist(c, d)
        an = (math.log(a["tgt"] / p) - sig * sig / 2) * t if a.get("tgt") and (a.get("n") or 0) >= 5 else None
        parts = [x for x in (an, hm) if x is not None]
        if not parts:   # nə analitik, nə kifayət qədər tarix: yön fərziyyəsi olmadan
            parts = [-sig * sig / 2 * t]
        out[k] = dict(base=sum(parts) / len(parts), s=sig * math.sqrt(t), days=d, an=None if an is None else math.exp(an) - 1, hist=None if hm is None else math.exp(hm) - 1)
    return out


def finish(res, mkt):
    """Ballar → gözləntiyə düzəliş → Monte Carlo."""
    fx.score_all(res, mkt)
    for r in res.values():
        for k in ("m1", "m3"):
            m = r[k]; m["adj"] = fx.IC * m["s"] * r["ztot"]; e = m["base"] + m["adj"]
            m["E"] = math.exp(e) - 1; m["mc"] = mc = fx.monte_carlo(r["sym"], r["lr"], m["days"], e)
            m["med"] = r["price"] * (1 + m["E"]); m["lo"] = r["price"] * (1 + mc["p25"]); m["hi"] = r["price"] * (1 + mc["p75"])


def atr(q):
    h, l, c = (q[k][-60:] for k in ("high", "low", "close"))
    tr = [max(h[i] - l[i], abs(h[i] - c[i-1]), abs(l[i] - c[i-1])) for i in range(1, len(c)) if None not in (h[i], l[i], c[i-1])]
    return sum(tr[-14:]) / 14


def rnd(v): return float(f"{v:.4g}") if v < 0.1 else round(v, 4 if v < 2 else 2 if v < 1000 else 0)


def crypto_extra(cryptos, box):
    """On-chain, dövr, mayner və likvidasiya təxmini. TVL rəqəmləri çıxarılır: DefiLlama yenidən dərcə icazə vermir."""
    try:
        raw = oc.fetch(); rep = oc.crypto_report(raw); z = oc.crypto_z(raw, cryptos); coins = rep.pop("coins")
        if isinstance(rep.get("eth"), dict): rep["eth"] = {k: v for k, v in rep["eth"].items() if not k.startswith("tvl")}
        for c in rep["liq"]["coins"].values():
            if isinstance(c, dict): c.pop("actual_okx", None)
        box.update(rep=rep, z=z, coins=coins)
    except Exception as e: box["err"] = str(e)[:200]


def collect(stocks, cryptos):
    """Bütün aktivləri yüklə və qiymətləndir → (nəticələr, bazar sentimenti)."""
    jobs = [(s, "stock") for s in stocks] + [(s, "crypto") for s in cryptos]
    STATUS.update(state="running", done=0, total=len(jobs), msg="Bazar məlumatları yüklənir…", error=None)
    y = Yahoo(); res = {}; box = {}
    th = threading.Thread(target=crypto_extra, args=(cryptos, box), daemon=True); th.start()      # on-chain mənbələri paralel gedir
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(evaluate, y, s, k): s for s, k in jobs}
        for f in cf.as_completed(futs):
            try:
                r = f.result()
                if r: res[r["sym"]] = r
            except Exception:
                pass
            STATUS["done"] += 1
    STATUS.update(msg="Sentiment, ballar və Monte Carlo hesablanır…", total=0)
    if len(res) < 50: raise RuntimeError(f"Yahoo-dan yalnız {len(res)} aktiv gəldi, bir az sonra yenidən yoxlayın")
    mkt = fx.market(y, res["BTC"]["closes"] if "BTC" in res else None)
    try:      # alfa: son 252 gündə S&P 500-ə nisbətən (beta çıxılmış)
        g = y.chart("%5EGSPC", "2y"); spx = {datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date(): x for t, x in zip(g["timestamp"], g["indicators"]["quote"][0]["close"]) if x}
        for r in res.values():
            if r["kind"] == "stock": r["alpha"] = ta.alpha(*ta.align_lr(r["ser"], spx))
    except Exception: pass
    th.join(150); mkt["cx"] = box.get("rep")      # alınmasa analiz əvvəlki kimi, on-chain-siz davam edir
    for s, r in res.items():
        if r["kind"] == "crypto": r["cx"] = {**(box.get("z") or {}).get(s, {}), **{k: (box.get("coins") or {}).get(s, {}).get(k) for k in ("f", "oi")}}
    finish(res, mkt)
    return res, mkt


r4 = lambda v: round(v, 4) if isinstance(v, float) else v
f3 = lambda m: [rnd(m["med"]), rnd(m["lo"]), rnd(m["hi"])]

def pick(d, keys): return {k: r4(d[k]) for k in keys.split() if d and d.get(k) is not None}

def detail_of(r):
    o = r.get("own") or {}
    return dict(t={**pick(r.get("tech"), "rsi14 macd macd_sig macd_hist macd_rising d_sma20 d_sma50 d_sma200 cross cross_days d_high52 mom12_1"), **pick(r.get("alpha"), "beta alpha alpha_t")},
                o={**pick(o.get("insider"), "buyers sellers buy_usd sell_usd"), **pick(o.get("inst"), "inst_pct insider_pct top_chg_q holders_age_days short_pct_float days_to_cover"),
                   **pick(o.get("research"), "rev30_ny rev90_ny up30_ny down30_ny surprise_avg4 beats4 n_surprises")},
                **({"c": {k: r4(v) for k, v in r["cx"].items() if v is not None}} if r.get("cx") else {}),
                kind=r["kind"], sector=r["sector"], score=r["score"], parts=r["parts"], news=r.get("news"),
                f={k: r4(v) for k, v in (r.get("f") or {}).items()}, vol=r4(r["vol"]),
                **{k: dict(base=r4(math.exp(r[k]["base"]) - 1), adj=r4(r[k]["adj"]), **{a: r4(b) for a, b in r[k]["mc"].items()}) for k in ("m1", "m3")})


def run(holdings, cash):
    lim = json.load(open(os.path.join(ROOT, "trader", "portfolio-limits.json"), encoding="utf-8"))
    ai_set = set(lim["themes"]["ai_chips"])
    held = [h for h in holdings if h.get("sym") and float(h.get("qty") or 0) > 0]
    held_syms = {h["sym"].upper() for h in held} | {h["sym"].upper() for h in holdings if h.get("sym") and h.get("own")}
    stocks = sorted(base_stocks()
                    | {h["sym"].upper() for h in holdings if h.get("sym") and not h.get("crypto") and h["sym"].upper() not in set(CRYPTO)})
    cryptos = sorted(set(CRYPTO) | {h["sym"].upper() for h in holdings if h.get("crypto") and h["sym"].upper() not in set(CRYPTO)})
    res, mkt = collect(stocks, cryptos); cx = mkt.pop("cx")
    STATUS["msg"] = "Plan seçilir…"
    # mövcud mövqelər
    hv = {}
    for h in held:
        s = h["sym"].upper(); r = res.get(s)
        if r: hv[s] = float(h["qty"]) * r["price"]
    held_total = sum(hv.values()); held_crypto = sum(v for s, v in hv.items() if res[s]["kind"] == "crypto")
    total = held_total + cash
    tc = lim["allocation"]["crypto"]
    crypto_budget = min(max(tc * total - held_crypto, 0), cash); stock_budget = cash - crypto_budget
    cap_theme = lim["max_sector_or_theme_pct"] / 100 * total; cap_pos = lim["max_position_pct"] / 100 * total
    banned = {}

    # vahid sıra: bütün namizədlər (səhm + kripto) 1 və 3 aylıq yerlərinin pisinə görə
    pool = [r for r in res.values() if r["sym"] not in held_syms and r["m1"]["E"] > 0 and r["m3"]["E"] > 0
            and r["m1"]["mc"]["up"] > .5 and r["m3"]["mc"]["up"] > .5 and (r["kind"] == "crypto" or (r["nan"] or 0) >= 5)]
    r1 = {r["sym"]: i for i, r in enumerate(sorted(pool, key=lambda r: -r["m1"]["E"]))}
    r3 = {r["sym"]: i for i, r in enumerate(sorted(pool, key=lambda r: -r["m3"]["E"]))}
    pool.sort(key=lambda r: (max(r1[r["sym"]], r3[r["sym"]]), r3[r["sym"]]))
    order = {r["sym"]: i for i, r in enumerate(pool)}
    budgets = dict(stock=stock_budget, crypto=crypto_budget)
    pc = lambda v: f"{v / total * 100:.1f}%" if total else "0%"
    SEC = {"Technology": "Texnologiya", "Financial Services": "Maliyyə", "Industrials": "Sənaye", "Energy": "Enerji", "Healthcare": "Səhiyyə",
           "Basic Materials": "Xammal", "Consumer Cyclical": "İstehlak", "Consumer Defensive": "Gündəlik tələbat", "Communication Services": "Rabitə",
           "Utilities": "Kommunal", "Real Estate": "Daşınmaz əmlak"}

    def choose(quota):
        """Sıranın yuxarısından seçir; quota = {kind: say}. Limitə sığmayan ötürülür (qısa səbəb, tam izah)."""
        amt = {k: round(budgets[k] / quota[k], 2) if quota[k] else 0 for k in quota}
        sector, ai, chosen, blocked = {}, 0.0, [], {}
        for s, v in hv.items():
            sec = res[s]["sector"] or "?"; sector[sec] = sector.get(sec, 0) + v
            if s in ai_set: ai += v
        for r in pool:
            s, k, sec = r["sym"], r["kind"], r["sector"] or "?"
            a = amt[k] or budgets[k] / N_PLAN
            def full(name, used, same):
                names = [x for x in hv if same(res[x])] + [x["sym"] for x in chosen if same(x)]
                return (f"{name} {pc(used + a)} > {pc(cap_theme)}", f"{name}: {', '.join(names)} artıq {pc(used)} tutur, +{pc(a)} ilə {pc(used + a)} olur, limit {pc(cap_theme)}")
            if s in banned: blocked[s] = ("VaR limiti", "Bu aktivlə portfelin 3 aylıq VaR95 riski limiti keçir")
            elif cash > 0 and budgets[k] <= 0: blocked[s] = ("pay dolub", f"{'Kripto' if k == 'crypto' else 'Səhm'} payı artıq hədəfdən çoxdur, yeni pul ayrılmır")
            elif a > cap_pos: blocked[s] = (f"mövqe {pc(a)} > {pc(cap_pos)}", "Bir aktiv üçün limit keçilir")
            elif s in ai_set and ai + a > cap_theme: blocked[s] = full("AI çip", ai, lambda x: x["sym"] in ai_set)
            elif k == "stock" and sector.get(sec, 0) + a > cap_theme: blocked[s] = full(SEC.get(sec, sec), sector.get(sec, 0), lambda x, sec=sec: x["kind"] == "stock" and (x["sector"] or "?") == sec)
            elif len(chosen) < N_PLAN and sum(x["kind"] == k for x in chosen) < quota[k]:
                chosen.append(r); sector[sec] = sector.get(sec, 0) + a
                if s in ai_set: ai += a
        return chosen, blocked, amt

    def build():
        # səhm/kripto sayının bütün bölgüləri yoxlanır; ümumi sıraya ən yaxın olan götürülür
        c, b, amt = min((choose(dict(stock=N_PLAN - n, crypto=n)) for n in range(N_PLAN + 1)),
                        key=lambda t: (-len(t[0]), sum(order[r["sym"]] for r in t[0])))
        pos = dict(hv)
        for r in c: pos[r["sym"]] = pos.get(r["sym"], 0) + amt[r["kind"]]
        return c, b, amt, fx.portfolio_mc(res, pos)

    var_lim = lim["max_var95_3m_pct_of_portfolio"] / 100 * total
    best = build()
    for _ in range(4):      # VaR limiti keçilirsə ən dəyişkən plan aktivini növbəti ilə əvəz et; yaxşılaşma yoxdursa dayan
        ch, _, _, pmc = best
        if not pmc or pmc["m3"]["var95"] <= var_lim or not ch: break
        worst = max(ch, key=lambda r: r["vol"]); banned[worst["sym"]] = 1
        new = build()
        if not new[3] or new[3]["m3"]["var95"] >= pmc["m3"]["var95"] or len(new[0]) < len(ch):
            del banned[worst["sym"]]; best = build(); break
        best = new
    chosen, blocked, amts, pmc = best
    STATUS["msg"] = "Stop və biletlər hesablanır…"
    max_loss = lim["max_loss_per_trade_pct_of_portfolio"] / 100 * total
    recommend, tickets, orders = [], [], []
    for r in chosen:
            kind = r["kind"]; amt = amts[kind]
            ysym = r["sym"] + "-USD" if kind == "crypto" else r["sym"]
            A = r["atr"]
            L = rnd(r["price"]); st = rnd(L - 2 * A); t1, t2 = rnd(2 * L - st), rnd(3 * L - 2 * st)
            q = amt / L; loss = q * (L - st)
            if loss > max_loss:  # məbləği limitə sığdır
                amt_r = round(max_loss / (L - st) * L, 2); q = amt_r / L; loss = q * (L - st)
            else: amt_r = amt
            r["stop"] = st
            recommend.append(dict(sym=r["sym"], buy=L, amt=amt_r))
            tickets.append([r["sym"], "BUY", amt_r, L, round(q, 6), "day" if kind == "stock" else "GTC", st, f"{t1} / {t2}", round(loss, 2)])
            orders.append(dict(symbol=ysym, kind=kind, side="buy", order_type="limit", notional=amt_r, limit=L, qty=round(q, 6),
                               stop=st, t1=t1, t2=t2, max_loss_at_stop=round(loss, 2), rr_t2=2.0,
                               tif="day" if kind == "stock" else "gtc", paper=True, status="not_sent"))
    expect = {}
    for s in held_syms | {r["sym"] for r in chosen}:
        r = res.get(s)
        if r: expect[s] = dict(stop=r.get("stop"), m1=f3(r["m1"]), m3=f3(r["m3"]), E1=r["m1"]["E"], E3=r["m3"]["E"])
    ranking, detail = [], {}
    def det(r): detail[r["sym"]] = detail_of(r)
    # namizədlər: 1–5 plan, sonra növbədə olanlar; limitə görə ötürülənlər ayrıca (yalnız plandakılardan yuxarı sırada olanlar)
    waiting = [r for r in pool if r not in chosen and r["sym"] not in blocked]
    shown = {k: 0 for k in budgets}
    for i, r in enumerate(chosen + waiting, 1):
        if r not in chosen:
            if shown[r["kind"]] >= 5: continue
            shown[r["kind"]] += 1
        det(r); ranking.append([r["sym"], r["m1"]["E"], r["m3"]["E"], "plan" if r in chosen else "sırada", None, i])
    last = max([order[r["sym"]] for r in chosen], default=0)
    for r in [r for r in pool[:last] if r["sym"] in blocked][:8]:
        det(r); ranking.append([r["sym"], r["m1"]["E"], r["m3"]["E"], "limit", list(blocked[r["sym"]])])
    for s in sorted(held_syms):
        if s in res: det(res[s]); ranking.append([s, res[s]["m1"]["E"], res[s]["m3"]["E"], "mövcud"])
    today = datetime.date.today().isoformat()
    out = dict(generated=datetime.datetime.now().isoformat(timespec="seconds"), date=today, cash=cash, total=round(total, 2),
               budgets=dict(stock=round(stock_budget, 2), crypto=round(crypto_budget, 2)), evaluated=len(res),
               held={h["sym"].upper(): float(h["qty"]) for h in held},
               recommend=recommend, expect=expect, ranking=ranking, tickets=tickets, detail=detail,
               market={k: r4(v) for k, v in mkt.items()}, crypto=cx, portfolio=pmc, var_limit=round(var_lim, 2),
               unallocated=round(cash - sum(x["amt"] for x in recommend), 2),
               lastKnown={s: rnd(r["price"]) for s, r in res.items() if s in expect},
               all={s: dict(p=rnd(r["price"]), m1=f3(r["m1"]), m3=f3(r["m3"])) for s, r in sorted(res.items())})
    json.dump(out, open(os.path.join(ROOT, "reports", "analysis.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    # eyni nəticə .js kimi: səhifə serversiz (fayl kimi) açılanda da oxunur
    with open(os.path.join(ROOT, "reports", "analysis.js"), "w", encoding="utf-8") as f:
        f.write("window.ANALYSIS = " + json.dumps(out, ensure_ascii=False) + ";\n")
    # paper bilet faylı: köhnə plan biletləri bununla əvəz olunur
    for old in glob.glob(os.path.join(ROOT, "trader", "orders-plan-*.json")):
        os.remove(old)
    json.dump(dict(created=today, plan="1 və 3 aylıq gözlənilən gəlirə görə (Analiz et)", paper=True, sent_to_broker=False,
                   note="Hər əmr: Risk Manager PASS + istifadəçinin həmin əmrə 'bəli' cavabı + Allow once. Kripto əmrlərini istifadəçi öz birjasında qoyur.",
                   total_notional=round(sum(o["notional"] for o in orders), 2),
                   total_max_loss=round(sum(o["max_loss_at_stop"] for o in orders), 2), orders=orders),
              open(os.path.join(ROOT, "trader", f"orders-plan-{today}.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    STATUS.update(state="done", msg=f"Hazırdır: {len(res)} aktiv yoxlandı")
    return out


def run_safe(holdings, cash):
    try: run(holdings, cash)
    except Exception as e:
        STATUS.update(state="error", error=str(e)[:200], msg="Xəta")


if __name__ == "__main__":
    # son analizdəki mövqelər və nağd pulla təkrar hesabla
    last = json.load(open(os.path.join(ROOT, "reports", "analysis.json"), encoding="utf-8"))
    o = run([dict(sym=s, qty=q, crypto=last["detail"].get(s, {}).get("kind") == "crypto") for s, q in last["held"].items()], last["cash"])
    print(json.dumps({k: o[k] for k in ("total", "budgets", "evaluated", "recommend", "market", "portfolio", "var_limit", "unallocated")}))
