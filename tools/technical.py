"""Texniki göstəricilər və alfa (yalnız standart kitabxana, şəbəkə yoxdur, qlobal vəziyyət yoxdur).

technical(closes, highs, lows, volumes) -> dict | None
alpha(stock_lr, market_lr)              -> dict | None
align_lr(stock_ser, market_ser)         -> (stock_lr, market_lr)   tarix üzrə uyğunlaşdırma köməkçisi

Tarix qısadırsa sahə buraxılır (və ya None qaytarılır); NaN/inf heç vaxt qaytarılmır.

z-lər 1–3 aylıq üfüq üçündür:
  technical z = .50*momentum 12-1 + .20*52 həftəlik zirvəyə yaxınlıq + .10*MA50/MA200 + .20*(−son 1 ay), hamısı volatilliyə bölünüb.
  RSI, MACD və MA200-dən məsafə z-ə DAXİL DEYİL: ilk ikisinin ayrıca sübutu zəifdir, üçüncüsü analyze.cond_hist-də artıq var.
  alpha z = .40*t(alfa) + .60*qalıq momentum (6 ay, son ay xaric, standart xətaya bölünüb). Hər ikisi səs-küyə görə kiçilir.
"""
import math

YEAR, MONTH = 252, 21
W_TECH = {"mom": .50, "high": .20, "trend": .10, "rev": .20}
W_ALPHA = {"t": .40, "rmom": .60}
ALPHA_PRIOR_SD = .10      # illik həqiqi alfaların ehtimal olunan yayılması: alpha_shrunk = alfa * τ²/(τ²+se²)
MIN_VOL = 1e-4            # gündəlik volatillik bundan azdırsa (dayanmış səhm) z hesablanmır


def _clip(v, a=2.0): return max(-a, min(a, v))

def _ok(v): return isinstance(v, (int, float)) and math.isfinite(v)

def _r(v, n=4): return round(v, n) + 0.0      # +0.0: "-0.0" olmasın

def _mean(x): return math.fsum(x) / len(x)

def _sd(x):
    m = _mean(x)
    return math.sqrt(math.fsum((v - m) ** 2 for v in x) / (len(x) - 1))


def ema(x, n):
    """EMA, ilk dəyər = ilk n-in sadə ortası. Nəticə x[n-1]-dən başlayır (uzunluq len(x)-n+1)."""
    if len(x) < n: return []
    k, out = 2 / (n + 1), [sum(x[:n]) / n]
    for v in x[n:]: out.append(out[-1] + k * (v - out[-1]))
    return out


def rsi(c, n=14):
    """Wilder RSI: ilk orta sadə, sonra (əvvəlki*(n-1)+yeni)/n."""
    if len(c) < n + 1: return None
    d = [b - a for a, b in zip(c, c[1:])]
    g, l = sum(max(v, 0) for v in d[:n]) / n, sum(max(-v, 0) for v in d[:n]) / n
    for v in d[n:]: g, l = (g * (n - 1) + max(v, 0)) / n, (l * (n - 1) + max(-v, 0)) / n
    return 100 * g / (g + l) if g + l > 0 else 50.0


def macd(c, fast=12, slow=26, sig=9):
    """(xətt, siqnal, histogram, əvvəlki histogram) qiymət vahidində; tarix < slow+sig olarsa None."""
    if len(c) < slow + sig: return None
    line = [a - b for a, b in zip(ema(c, fast)[slow - fast:], ema(c, slow))]
    s = ema(line, sig); h = [a - b for a, b in zip(line[sig - 1:], s)]
    return line[-1], s[-1], h[-1], h[-2]


def _sma_series(c, n, last):
    """Son `last` günün SMA(n) dəyərləri (mövcud olduğu qədər), köhnədən yeniyə."""
    i0 = max(n, len(c) - last + 1); s = math.fsum(c[i0 - n:i0]); out = [s / n]
    for i in range(i0, len(c)):
        s += c[i] - c[i - n]; out.append(s / n)
    return out


def technical(closes, highs=None, lows=None, volumes=None):
    """closes: gündəlik bağlanışlar, köhnədən yeniyə. highs/lows/volumes yalnız eyni uzunluqda olanda istifadə olunur
    (içindəki None-lar ötürülür). macd* sahələri qiymətin faizi, d_* sahələri kəsrdir (0.05 = 5%)."""
    c = [v for v in closes or [] if _ok(v) and v > 0]
    if len(c) < 35: return None
    same = lambda a: a is not None and len(a) == len(closes)
    n, p = len(c), c[-1]
    line, sig, h, h0 = macd(c)
    out = dict(rsi14=_r(rsi(c), 1), macd=_r(100 * line / p, 3), macd_sig=_r(100 * sig / p, 3), macd_hist=_r(100 * h / p, 3), macd_rising=h > h0)
    for k in (20, 50, 200):
        if n >= k: out[f"d_sma{k}"] = _r(p / _mean(c[-k:]) - 1)
    if n >= 200:
        s50, s200 = _sma_series(c, 50, 251), _sma_series(c, 200, 251)
        up = [a > b for a, b in zip(s50[-len(s200):], s200)]
        out["cross"] = "golden" if up[-1] else "death"
        j = next((i for i in range(1, len(up)) if up[-1 - i] != up[-1]), None)
        if j is not None: out["cross_days"] = j - 1       # 0 = kəsişmə son bar-da olub
    if n >= YEAR:
        hi = max([p] + ([v for v in highs[-YEAR:] if _ok(v) and v > 0] if same(highs) else c[-YEAR:]))
        out["d_high52"] = _r(p / hi - 1)
        if same(lows):
            lo = min([p] + [v for v in lows[-YEAR:] if _ok(v) and v > 0]); out["d_low52"] = _r(p / lo - 1)
    if same(volumes):
        v = [x for x in volumes[-90:] if _ok(x) and x >= 0]
        if len(v) >= 80 and sum(v) > 0: out["vol_ratio"] = _r(_mean(v[-20:]) / _mean(v), 2)
    if n >= YEAR + 1:
        ln = math.log; sd = _sd([ln(b / a) for a, b in zip(c[-YEAR - 1:], c[-YEAR:])])
        out["mom12_1"] = _r(c[-1 - MONTH] / c[-1 - YEAR] - 1)
        out["ret1m"] = _r(p / c[-1 - MONTH] - 1)
        if sd > MIN_VOL:
            q = dict(mom=_clip(ln(c[-1 - MONTH] / c[-1 - YEAR]) / (sd * math.sqrt(YEAR - MONTH))),
                     high=_clip(1.5 + 2.5 * ln(p / max(c[-YEAR:])) / (sd * math.sqrt(YEAR))),     # yalnız bağlanışlar: highs verilməsə də z eynidir
                     trend=_clip(ln(_mean(c[-50:]) / _mean(c[-200:])) / (sd * math.sqrt(60))),
                     rev=-_clip(ln(p / c[-1 - MONTH]) / (sd * math.sqrt(MONTH))))
            out["zp"] = {k: _r(v, 2) for k, v in q.items()}
            out["z"] = _r(_clip(sum(W_TECH[k] * v for k, v in q.items())), 3)
    return out


def alpha(stock_lr, market_lr, rf=0.0):
    """Eyni günlərin log gəlirləri (köhnədən yeniyə); son 252 gün götürülür. rf: illik risksiz faiz (kəsr, seçimlik).
    alpha illikdir (log), alpha_t OLS t-statistikası, rmom = son 126…22 günün beta çıxılmış gəliri."""
    if not stock_lr or not market_lr or len(stock_lr) != len(market_lr): return None
    f = rf / YEAR
    xy = [(m - f, s - f) for s, m in zip(stock_lr, market_lr) if _ok(s) and _ok(m)][-YEAR:]
    n = len(xy)
    if n < 120: return None
    x, y = [a for a, _ in xy], [b for _, b in xy]
    mx, my = _mean(x), _mean(y); sxx = math.fsum((v - mx) ** 2 for v in x)
    if sxx / n < MIN_VOL ** 2: return None
    beta = math.fsum((a - mx) * (b - my) for a, b in xy) / sxx
    a = my - beta * mx
    s2 = math.fsum((yy - a - beta * xx) ** 2 for xx, yy in xy) / (n - 2)
    if s2 <= MIN_VOL ** 2: return None                 # indeksin özü və ya dayanmış səhm
    se = math.sqrt(s2 * (1 / n + mx * mx / sxx)); t = a / se
    ann, ase, tau2 = a * YEAR, se * YEAR, ALPHA_PRIOR_SD ** 2
    out = dict(beta=_r(beta, 3), alpha=_r(ann), alpha_t=_r(t, 2), alpha_shrunk=_r(ann * tau2 / (tau2 + ase * ase)), r2=_r(1 - s2 * (n - 2) / max(math.fsum((v - my) ** 2 for v in y), 1e-12), 3), n=n)
    if n >= 126:
        w = xy[-126:-MONTH]; rm = math.fsum(yy - beta * xx for xx, yy in w)
        out["rmom6_1"] = _r(rm)
        out["z"] = _r(_clip(W_ALPHA["t"] * _clip(t) + W_ALPHA["rmom"] * _clip(rm / math.sqrt(s2 * len(w)))), 3)
    return out


def align_lr(stock_ser, market_ser, n=YEAR):
    """{tarix: qiymət} lüğətlərindən ortaq günlərin log gəlirləri: (səhm, bazar), son n gün."""
    d = sorted(k for k in stock_ser.keys() & market_ser.keys() if _ok(stock_ser[k]) and _ok(market_ser[k]) and stock_ser[k] > 0 and market_ser[k] > 0)[-n - 1:]
    f = lambda s: [math.log(s[b] / s[a]) for a, b in zip(d, d[1:])]
    return f(stock_ser), f(market_ser)
