"""Son bazar qiymətlərini site/data.json-a, həftədə bir dəfə 1 illik günlük gəlirləri site/hist.js-ə yazır (korrelyasiya üçün). Analiz, mövqe və şəxsi məlumat yoxdur.
GitHub Actions gündə bir dəfə işlədir (.github/workflows/update.yml)."""
import concurrent.futures as cf, datetime, json, os, re, time, urllib.parse, urllib.request
import hist

HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.join(os.path.dirname(HERE), "site", "data.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"

def price(sym):
    for k in range(4):
        try:
            u = f"https://query{1 + k % 2}.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=1d&interval=1d"
            r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=20)
            p = json.load(r)["chart"]["result"][0]["meta"]["regularMarketPrice"]
            if p > 0: return float(f"{p:.6g}")
        except Exception: time.sleep(1 + 2 * k)

def closes(sym, kind, yahoo):
    """1 illik tarixçə. Çox ucuz koinlərin qiymətini Yahoo kobud yuvarlaqlaşdırır: onlar Binance-dən götürülür."""
    def get(u): return json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=25))
    for k in range(4):
        try:
            r = get(f"https://query{1 + k % 2}.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yahoo)}?range=2y&interval=1d")["chart"]["result"][0]
            s = hist.series(r["timestamp"], r["indicators"]["quote"][0]["close"])
            if kind == "crypto" and r["meta"]["regularMarketPrice"] < 1e-3:
                try: s = hist.series(*zip(*((x[0] // 1000, float(x[4])) for x in get(f"https://data-api.binance.vision/api/v3/klines?symbol={sym}USDT&interval=1d&limit=400"))))
                except Exception: pass
            return s
        except Exception: time.sleep(1 + 2 * k)

def history(jobs):
    f = os.path.join(os.path.dirname(OUT), "hist.js")
    try: age = (datetime.date.today() - datetime.date.fromisoformat(re.search(r'"date":"([\d-]+)"', open(f, encoding="utf-8").read(200))[1])).days
    except Exception: age = 99
    if age < 7: return
    with cf.ThreadPoolExecutor(6) as ex: got = list(ex.map(lambda j: closes(*j), jobs))
    data = dict(stock={}, crypto={})
    for (s, k, _), c in zip(jobs, got):
        if c: data[k][s] = c
    n = sum(map(len, data.values()))
    if n < .9 * len(jobs): print(f"Tarixçə yarımçıqdır: {n} / {len(jobs)}, köhnə fayl qalır"); return
    open(f, "w", encoding="utf-8", newline="\n").write(hist.encode(data)); print(f"{n} tarixçə, {os.path.getsize(f) // 1024} KB")

def main():
    uni = json.load(open(os.path.join(HERE, "universe.json"), encoding="utf-8"))
    jobs = [(s, "stock", s) for s in uni["stocks"]] + [(s, "crypto", y) for s, y in uni["crypto"].items()]
    with cf.ThreadPoolExecutor(6) as ex: got = list(ex.map(lambda j: price(j[2]), jobs))
    n = sum(p is not None for p in got)
    if n < .9 * len(jobs): raise SystemExit(f"Qiymətlər yarımçıqdır: {n} / {len(jobs)}, köhnə fayl qalır")
    try: old = json.load(open(OUT, encoding="utf-8"))["assets"]
    except Exception: old = {}
    assets = {}
    for (s, k, _), p in zip(jobs, got):
        if p is None: p = old.get(s, {}).get("p")      # tək-tək alınmayanlar: son məlum qiymət
        if p: assets[s] = dict(k=k, p=p)
    json.dump(dict(generated=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), assets=assets), open(OUT, "w", encoding="utf-8"), separators=(",", ":"))
    print(f"{n} / {len(jobs)} qiymət, {os.path.getsize(OUT) // 1024} KB")
    history(jobs)

if __name__ == "__main__": main()
