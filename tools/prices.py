"""Son bazar qiymətlərini site/data.json-a yazır. Analiz, mövqe və şəxsi məlumat yoxdur.
GitHub Actions gündə bir dəfə işlədir (.github/workflows/update.yml)."""
import concurrent.futures as cf, datetime, json, os, time, urllib.parse, urllib.request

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

if __name__ == "__main__": main()
