"""Son 1 ilin günlük gəlirləri bir yığcam faylda (hist.js): səhifə korrelyasiyanı cihazın özündə hesablayır, mövqelər heç yerə göndərilmir.
Hər gəlir 2 simvoldur: (gəlir / 0.0002 + 2048) base64 rəqəmləri ilə, ".." = məlumat yoxdur.
Əsas nüsxə reports/tools/hist.py-dır, build_app.py onu portfel-app/tools/ qovluğuna köçürür."""
import datetime, json, math
A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
DAYS = dict(stock=252, crypto=365)


def series(ts, cl):
    """Tarix → bağlanış. Bir gündə 3 dəfədən çox sıçrayış = Yahoo eyni adlı başqa koini qarışdırıb: ondan əvvəli atılır."""
    out, last = {}, None
    for t, x in zip(ts, cl):
        if not x: continue
        if last and abs(math.log(x / last)) > 1.15: out = {}
        out[datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date()] = last = x
    return out


def encode(data):
    """data: {"stock": {simvol: {tarix: qiymət}}, "crypto": {…}} → hist.js mətni."""
    res = dict(date=datetime.date.today().isoformat())
    for kind, ss in data.items():
        cnt = {}
        for s in ss.values():
            for d in s: cnt[d] = cnt.get(d, 0) + 1
        days = sorted(d for d, n in cnt.items() if n > len(ss) / 2)[-(DAYS[kind] + 1):]; res[kind] = {}
        for sym, s in sorted(ss.items()):
            o = []
            for a, b in zip(days, days[1:]):
                if a in s and b in s:
                    v = min(4095, max(0, round((s[b] / s[a] - 1) / .0002) + 2048)); o.append(A[v >> 6] + A[v & 63])
                else: o.append("..")
            if len(o) - o.count("..") >= 60: res[kind][sym] = "".join(o)
    return "window.HIST = " + json.dumps(res, separators=(",", ":")) + ";\n"
