"""Bazar analizini hesablayıb site/data.json yazır. Mövqe, məbləğ və ya şəxsi məlumat istifadə etmir.
GitHub Actions bunu hər gün işlədir (.github/workflows/update.yml)."""
import datetime, json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import analyze as an

def main():
    uni = json.load(open(os.path.join(HERE, "universe.json"), encoding="utf-8"))
    res, mkt = an.collect(uni["stocks"], uni["crypto"])
    cx = mkt.pop("cx"); st = [r for r in res.values() if r["kind"] == "stock"]
    good = sum((r["nan"] or 0) >= 5 for r in st)
    # Yahoo qismən bloklayanda yarımçıq nəticə dərc olunmur, köhnə data.json qalır
    if len(res) < .85 * (len(uni["stocks"]) + len(uni["crypto"])) or good < .7 * len(uni["stocks"]):
        raise SystemExit(f"Məlumat yarımçıqdır: {len(res)} aktiv, {good} səhmdə analitik məlumatı var")
    cnt = {}
    for r in st:
        for d in r["ser"]: cnt[d] = cnt.get(d, 0) + 1
    days = sorted(d for d, n in cnt.items() if n >= .8 * len(st))[-253:]    # ABŞ birja günləri
    def returns(ser):      # gündəlik log gəlir, 0.01% vahidi ilə tam ədəd (fayl kiçik qalsın)
        ds = sorted(ser); j = 0; px = []
        for d in days:
            while j + 1 < len(ds) and ds[j + 1] <= d: j += 1
            px.append(ser[ds[j]])
        return [round(math.log(b / a) * 1e4) for a, b in zip(px, px[1:])]
    out = dict(generated=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), ai=uni["ai"], market={k: an.r4(v) for k, v in mkt.items()}, crypto=cx, assets={})
    for s, r in sorted(res.items()):
        d = an.detail_of(r); del d["kind"], d["sector"]
        out["assets"][s] = dict(k=r["kind"], s=r["sector"], p=an.rnd(r["price"]), n=r["nan"], atr=float(f"{r['atr']:.5g}"), E1=round(r["m1"]["E"], 6), E3=round(r["m3"]["E"], 6),
                                m1=an.f3(r["m1"]), m3=an.f3(r["m3"]), q=returns(r["ser"]), d=d)
    path = os.path.join(os.path.dirname(HERE), "site", "data.json")
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("Kripto mənbələri:", cx["src"] if cx else "alınmadı")
    print(f"{len(res)} aktiv, {good} səhmdə analitik, {os.path.getsize(path) // 1024} KB")

if __name__ == "__main__": main()
