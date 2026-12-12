"""Insider, institutional/short-interest and estimate-revision signals from one Yahoo quoteSummary result.

Pure parsing: no network. Add EXTRA_MODULES to the existing quoteSummary call, then
    insider(q), institutional(q), research(q)   -> dict with "z" in [-2, 2], or None.
A missing field is None; NaN/inf are never returned. "z" itself is None when its inputs are missing.
The constants are judgement calls based on published research, NOT fitted or backtested here.
"""
import math, time

EXTRA_MODULES = ["insiderTransactions", "majorHoldersBreakdown", "institutionOwnership", "earningsTrend", "earningsHistory"]

DAY = 86400
WINDOW = 182          # insider window, days
MIN_BUY = 50_000      # $ per person in the window; drops dividend reinvestment and token purchases
ROW_CAP = 150         # Yahoo returns at most 150 insider rows


# ---------- helpers ----------
def _num(v):
    if isinstance(v, dict): v = v.get("raw")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None

def _get(d, k): return _num(d.get(k)) if isinstance(d, dict) else None
def _mod(q, k): return (q.get(k) if isinstance(q, dict) else None) or {}
def _rows(m, k): return [x for x in (m.get(k) or []) if isinstance(x, dict)] if isinstance(m, dict) else []
def _clip(v, lo, hi): return max(lo, min(hi, v))
def _mean(x): return sum(x) / len(x) if x else None
def _rnd(d): return {k: round(v, 6) if isinstance(v, float) else v for k, v in d.items()}

def _split_since(q, t):
    """True if the last stock split is after time t (share counts across it are not comparable)."""
    s = _get(_mod(q, "defaultKeyStatistics"), "lastSplitDate")
    return s is not None and s >= t


# ---------- insiders ----------
def _kind(text):
    t = (text or "").strip().lower()
    if not t: return "unknown"                # Yahoo leaves many exercises / grants unlabelled
    if t.startswith(("purchase", "acquisition in the public market")): return "buy"
    if t.startswith(("sale", "disposition in the public market")): return "sell"
    if t.startswith(("conversion", "exercise")): return "exercise"
    return "other"                            # awards, gifts, redemptions, plan dispositions

def _same_party(a, b):
    """Two filers reporting one identical trade: joint filing if one is a 10% owner/entity or they share a family name."""
    if "10%" in a["rel"] or "10%" in b["rel"]: return True
    f = lambda n: (n.replace(",", " ").split() or [""])[0]
    return f(a["who"]) == f(b["who"])

def insider(q, now=None):
    """Open-market purchases and sales in the last 6 months (Form 4 rows as relayed by Yahoo)."""
    now = now or time.time(); tx = []
    for t in _rows(_mod(q, "insiderTransactions"), "transactions"):
        d = _get(t, "startDate")
        if d is None or d > now + 2 * DAY: continue
        tx.append(dict(t=d, who=(t.get("filerName") or "?").strip().upper(), rel=t.get("filerRelation") or "", sh=_get(t, "shares") or 0.0,
                       v=_get(t, "value") or 0.0, k=_kind(t.get("transactionText")), text=t.get("transactionText") or ""))
    if not tx: return None
    trades, seen = [], {}
    for t in tx:                              # joint filings (trusts, holding companies) must count once
        if t["k"] not in ("buy", "sell") or t["v"] <= 0: continue
        same = seen.setdefault((t["t"], t["sh"], t["text"]), [])
        if any(o["who"] != t["who"] and _same_party(o, t) for o in same): continue
        same.append(t); trades.append(t)
    since = now - WINDOW * DAY
    recent = [t for t in trades if t["t"] >= since]
    oldest = (now - min(t["t"] for t in tx)) / DAY
    big = lambda t: "10%" in t["rel"] and not any(w in t["rel"] for w in ("Director", "Officer"))   # pure 10% owner

    def routine(s):     # same person also sold about a year earlier, or the sale sits next to an option exercise / vesting row
        for o in tx:
            if o["who"] != s["who"]: continue
            if o["k"] == "sell" and 335 <= (s["t"] - o["t"]) / DAY <= 395: return True
            if o["k"] in ("exercise", "unknown") and abs(s["t"] - o["t"]) <= 3 * DAY and o["sh"] >= .5 * s["sh"]: return True
        return False

    buys, sells = [t for t in recent if t["k"] == "buy"], [t for t in recent if t["k"] == "sell"]
    disc = [t for t in sells if not big(t) and not routine(t)]
    net, last, rel = {}, {}, {}
    for t in recent:
        if big(t): continue
        net[t["who"]] = net.get(t["who"], 0.0) + (t["v"] if t["k"] == "buy" else -t["v"])
        if t["k"] == "buy": last[t["who"]] = max(last.get(t["who"], 0), t["t"]); rel[t["who"]] = t["rel"]
    who = [w for w in last if net[w] >= MIN_BUY]                       # net buyers only
    buy_core = sum(net[w] for w in who)
    buy_10 = sum(t["v"] if t["k"] == "buy" else -t["v"] for t in recent if big(t))
    days = sorted(last[w] for w in who)
    cluster = max((sum(0 <= e - d <= 30 * DAY for e in days) for d in days), default=0)   # most buyers whose last buys fall in 30 days
    chief = any("Chief Executive" in rel[w] or "Chief Financial" in rel[w] for w in who)
    cap = _get(_mod(q, "summaryDetail"), "marketCap"); cap = cap if cap and cap > 0 else None
    bv, sv, dv = (sum(t["v"] for t in x) for x in (buys, sells, disc))
    dsellers = len({t["who"] for t in disc if net.get(t["who"], 0) < 0})

    up = 0.0
    if who:
        n = sum(1.0 if now - last[w] <= 90 * DAY else .5 for w in who)
        up = 1.5 * (1 - math.exp(-.5 * n)) + .5 * _clip(math.log10(buy_core / 1e5) / 2, 0, 1) + .3 * chief + .2 * (cluster >= 3)
        up *= len(who) / (len(who) + .5 * dsellers)                    # other insiders selling at their discretion weakens the signal
    if buy_10 >= 1e6: up += .25
    down = .3 * _clip((dsellers - 3) / 5, 0, 1) + (.3 * _clip(dv / cap / .002, 0, 1) if cap else 0.0)
    return _rnd(dict(z=_clip(up - down, -2, 2), buyers=len(who), buyers_any=len({t["who"] for t in buys}), sellers=len({t["who"] for t in sells}),
                     sellers_disc=dsellers, buy_usd=bv, sell_usd=sv, sell_disc_usd=dv, net_usd=bv - sv, net_pct_cap=(bv - sv) / cap if cap else None,
                     buy_10pct_net_usd=buy_10, cluster30=cluster, chief_buy=chief,
                     days_covered=round(min(oldest, WINDOW)) if len(tx) >= ROW_CAP else WINDOW))


# ---------- institutions and short interest ----------
def institutional(q, now=None):
    now = now or time.time()
    mh, ks, sd = _mod(q, "majorHoldersBreakdown"), _mod(q, "defaultKeyStatistics"), _mod(q, "summaryDetail")
    rows = [(_get(x, "reportDate"), _get(x, "pctChange")) for x in _rows(_mod(q, "institutionOwnership"), "ownershipList")]
    rows = [(d, c) for d, c in rows if d is not None and c is not None]
    chg = age = None; n = 0
    if rows:
        rep = max(d for d, _ in rows); age = round((now - rep) / DAY)
        cs = [c for d, c in rows if d == rep]; n = len(cs)              # holders still showing the previous quarter are skipped
        med = sorted(cs)[n // 2]
        if n >= 5 and age <= 200 and not _split_since(q, rep - 95 * DAY) and abs(med) < .45:   # a split looks like +100% or +300%
            chg = _mean([_clip(c, -.25, .25) for c in cs])              # winsorised, equal weight
    # short interest; for some tickers Yahoo returns the count of another share class (a few thousand shares): rejected
    ss, so, fl, si, dtc = (_get(ks, k) for k in ("sharesShort", "sharesOutstanding", "floatShares", "shortPercentOfFloat", "shortRatio"))
    prior = _get(ks, "sharesShortPriorMonth"); sdt = _get(ks, "dateShortInterest"); schg = None
    if ss is None or (so and ss < .001 * so) or (sdt and now - sdt > 100 * DAY): si = dtc = None
    else:
        if fl and so and .1 * so < fl <= so:                            # plausible float: use it if Yahoo's ratio disagrees by over 1.5x
            own = ss / fl
            if si is None or not own / 1.5 <= si <= own * 1.5: si = own
        if prior and .4 < ss / prior < 2.5 and not _split_since(q, (sdt or now) - 45 * DAY): schg = ss / prior - 1
    if si is not None and not 0 < si < 1.5: si = None
    z = None
    if chg is not None or si is not None:
        z = 0.0
        if chg is not None: z += .6 * _clip((chg - .01) / .08, -1, 1)
        if si is not None: z -= .9 * _clip((si - .03) / .10, -.2, 1)
        if dtc is not None: z -= .3 * _clip((dtc - 3) / 7, -.2, 1)
        if schg is not None: z -= .2 * _clip(schg / .30, -1, 1)
        z = _clip(z, -2, 2)
    inst, ins, cnt = _get(mh, "institutionsPercentHeld"), _get(mh, "insidersPercentHeld"), _get(mh, "institutionsCount")
    if z is None and inst is None and ins is None: return None
    return _rnd(dict(z=z, inst_pct=inst, insider_pct=ins, inst_count=None if cnt is None else int(cnt), top_chg_q=chg, top_n=n, holders_age_days=age,
                     short_pct_float=si, days_to_cover=dtc, short_chg_m=schg))


# ---------- estimate revisions and surprises ----------
def research(q, now=None):
    now = now or time.time()
    sd, fd = _mod(q, "summaryDetail"), _mod(q, "financialData")
    price, cur = _get(fd, "currentPrice") or _get(sd, "previousClose"), sd.get("currency")
    split = _split_since(q, now - 95 * DAY)
    out = dict(z=None); mags, brs = [], []
    for t in _rows(_mod(q, "earningsTrend"), "trend"):
        y = {"0y": "cy", "+1y": "ny"}.get(t.get("period"))
        if not y: continue
        e, v = t.get("epsTrend") or {}, t.get("epsRevisions") or {}
        na = _get(t.get("earningsEstimate") or {}, "numberOfAnalysts") or 0
        c = _get(e, "current"); floor = .02 * price if price and e.get("epsTrendCurrency") == cur else 0.0
        def rev(k):                                                     # change relative to EPS, floored at 2% of price (EPS near zero)
            o = _get(e, k)
            if c is None or o is None or na < 3 or split: return None
            d = max(abs(o), floor); return (c - o) / d if d > 0 else None
        r30, r90 = rev("30daysAgo"), rev("90daysAgo")
        u, d = _get(v, "upLast30days"), _get(v, "downLast30days")
        out.update({f"eps_{y}": c, f"rev30_{y}": r30, f"rev90_{y}": r90, f"up30_{y}": None if u is None else int(u), f"down30_{y}": None if d is None else int(d)})
        w = .4 if y == "cy" else .6
        if r30 is not None and r90 is not None: mags.append((w, .5 * math.tanh(r30 / .03) + .5 * math.tanh(r90 / .06)))
        if u is not None and d is not None and na >= 3: brs.append((w, _clip((u - d) / (u + d + 2 + .1 * na), -1, 1)))
    wavg = lambda x: sum(w * v for w, v in x) / sum(w for w, _ in x) if x else None
    mag, br = wavg(mags), wavg(brs)
    hist = []
    for h in _rows(_mod(q, "earningsHistory"), "history"):
        a, e, d = _get(h, "epsActual"), _get(h, "epsEstimate"), _get(h, "quarter")
        if a is None or e is None or d is None or now - d > 500 * DAY: continue
        den = max(abs(e), .005 * price if price and h.get("currency") == cur else 0.0)
        if den > 0: hist.append((d, (a - e) / den))
    hist = [s for _, s in sorted(hist)][-4:]
    avg = _mean([_clip(s, -.2, .2) for s in hist]) if len(hist) >= 2 else None
    # S&P companies beat by a few % on average, so +3% is neutral
    sup = None if avg is None else .5 * _clip((hist[-1] - .03) / .10, -1, 1) + .5 * _clip((avg - .03) / .10, -1, 1)
    out.update(rev_score=mag, breadth=br, surprise_last=hist[-1] if hist else None, surprise_avg4=avg, beats4=sum(s > 0 for s in hist) if hist else None, n_surprises=len(hist))
    if mag is None and br is None and sup is None: return None
    if mag is not None or br is not None:                               # missing parts count as 0, not rescaled
        out["z"] = _clip(2 * (.45 * (mag or 0) + .35 * (br or 0) + .20 * (sup or 0)), -2, 2)
    return _rnd(out)
