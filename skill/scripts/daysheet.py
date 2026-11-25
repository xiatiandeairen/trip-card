"""每日实用图：一天一张手机长图，路上单手看。版式沿用埃及那次用户认可的 Day 2 样图。

从上到下：抬头（第几天、日期、主题、城市、日出日落、标签）→ 硬时间 → 当天地图（站点按顺序编号，
站间标交通）→ 每站一张卡（时间、票和票在哪、看什么、吃什么、坑）→ 站间一行交通 → 底部四栏（今晚住、今天带、累了砍、今天花费）。
HTML → Chrome 截图 → Pillow 裁掉底部空白。由 build.py --sheets 调用。
"""
import json, math, re, subprocess, urllib.request
from pathlib import Path

import sharemap as SM

SM.REUSE = 64

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
W = 1080
MAP = (0, 0, 984, 620)
ACC, ROUTE = "#C8553D", "#2F6F8F"
C = SM.C
WD = "一二三四五六日"
NE_RIVERS = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_rivers_lake_centerlines.geojson"
TICKET = {"booked": "已买", "included": "已含", "site": "现场买", "free": "免费", "todo": "待买"}
BOOKING = {"booked": "已订", "todo": "待订", "local": "当地订", "site": "现场买", "day": "当天定"}

esc = SM._esc


def tw(text, fs):
    return sum(fs * (1.0 if ord(c) > 255 else 0.58) for c in text)


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def fmt_money(m, rates, base):
    if not m:
        return ""
    lo = m.get("amount", m.get("lo"))
    hi = None if "amount" in m else m.get("hi")
    s = f'{m["currency"]} {lo:,.0f}' + (f"–{hi:,.0f}" if hi and hi != lo else "")
    if m["currency"] != base:
        r = rates[m["currency"]]
        a = lambda v: f"{v / r:.1f}".rstrip("0").rstrip(".") if v / r < 10 else f"{round(v / r):,}"
        s += f" ≈ {base} {a(lo)}" + (f"–{a(hi)}" if hi and hi != lo else "")
    return s


def short_leg(text):
    """站间交通文字 → 地图上的短标签：去掉图标和价格，只留方式和时长。"""
    t = re.sub(r"^[^\w一-鿿]+", "", text or "")
    t = re.split(r"[·，,（(]| EGP| USD| AED", t)[0].strip()
    return t[:16]


def ne_rivers(o, X, Y, bbox, cache):
    f = cache / "ne_10m_rivers_lake_centerlines.geojson"
    if not f.exists():
        try:
            with urllib.request.urlopen(NE_RIVERS, timeout=120) as r:
                f.write_bytes(r.read())
        except Exception as ex:
            print(f"警告：河流底图下载失败（{ex}），这张图只有底色")
            return
    s, w, n, e = bbox
    for ft in json.loads(f.read_text())["features"]:
        g = ft["geometry"]
        lines = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        for ln in lines:
            if any(s - 1 <= la <= n + 1 and w - 1 <= lo <= e + 1 for lo, la in ln):
                d = "M" + " L".join(f"{X(la, lo):.0f},{Y(la, lo):.0f}" for lo, la in ln)
                o.append(f'<path d="{d}" fill="none" stroke="{C["water"]}" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>')


def day_map(pts, legs, cache):
    """pts: [(编号, 名字, lat, lon, far)]；legs: 第 i 段（pts[i] → pts[i+1]）的标签。返回 SVG。"""
    mx, my, mw, mh = MAP
    near = [p for p in pts if not p[4]] or pts
    lat0 = sum(p[2] for p in near) / len(near)
    k = math.cos(math.radians(lat0))
    xs, ys = [p[3] * k for p in near], [p[2] for p in near]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 0.018 if len(near) > 1 else 0.06)   # 只有一个点时多带点周边
    m = 120
    s = min((mw - 2 * m) / max(max(xs) - min(xs), span * 0.6), (mh - 2 * m) / max(max(ys) - min(ys), span * 0.6))
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    X = lambda la, lo: mx + mw / 2 + (lo * k - cx) * s
    Y = lambda la, lo: my + mh / 2 - (la - cy) * s
    bbox = (cy - mh / 2 / s, (cx - mw / 2 / s) / k, cy + mh / 2 / s, (cx + mw / 2 / s) / k)
    px_per_km = s / 111.0
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {mw} {mh}" width="{mw}" height="{mh}" font-family="PingFang SC, Noto Sans SC, sans-serif">',
         f'<rect width="{mw}" height="{mh}" fill="{C["land"]}"/>']
    if span > 0.6:
        ne_rivers(o, X, Y, bbox, cache)
    else:
        try:
            SM.base(o, X, Y, bbox, px_per_km, cache, (mx, my, mx + mw, my + mh))
        except Exception as ex:
            print(f"警告：底图没取到（{ex}），这张图只有底色")
    xy = {i: (X(p[2], p[3]), Y(p[2], p[3])) for i, p in enumerate(pts) if not p[4]}
    order = [i for i in range(len(pts)) if not pts[i][4]]
    if len(order) > 1:
        d = "M" + " L".join(f"{xy[i][0]:.1f},{xy[i][1]:.1f}" for i in order)
        o.append(f'<path d="{d}" fill="none" stroke="{ROUTE}" stroke-width="7" stroke-dasharray="1 15" stroke-linecap="round" stroke-linejoin="round"/>')
    legboxes = []
    for i, lab in enumerate(legs):
        if not lab or i + 1 >= len(pts) or i not in xy or i + 1 not in xy:
            continue
        (ax, ay), (bx, by) = xy[i], xy[i + 1]
        x, y = (ax + bx) / 2, (ay + by) / 2
        lw = tw(lab, 20) + 20
        if math.hypot(ax - bx, ay - by) < lw + 90:
            continue
        legboxes.append((x - lw / 2, y - 16, x + lw / 2, y + 16))
        o.append(f'<rect x="{x-lw/2:.0f}" y="{y-16:.0f}" width="{lw:.0f}" height="32" rx="16" fill="{ROUTE}"/>'
                 f'<text x="{x:.0f}" y="{y+7:.0f}" text-anchor="middle" font-size="20" font-weight="600" fill="#fff">{esc(lab)}</text>')
    pins, labels, edge = [], [], 0
    center = (sum(p[2] for p in near) / len(near), sum(p[3] for p in near) / len(near))
    for i, (n, name, la, lo, far) in enumerate(pts):
        if far:
            label = f"{n} {name} 约 {km(center, (la, lo)):,.0f} km"
            w_ = tw(label, 24) + 32
            y_ = mh - 70 - edge * 54
            edge += 1
            o.append(f'<rect x="{mw-24-w_:.0f}" y="{y_}" width="{w_:.0f}" height="44" rx="22" fill="{ACC}"/>'
                     f'<text x="{mw-24-w_/2:.0f}" y="{y_+30}" text-anchor="middle" font-size="24" font-weight="600" fill="#fff">{esc(label)}</text>')
            continue
        x, y = xy[i]
        while any(abs(x - qx) < 54 and abs(y - qy) < 54 for qx, qy in pins):
            x += 56
        pins.append((x, y))
        o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="28" fill="{ACC}" stroke="#fff" stroke-width="5"/>'
                 f'<text x="{x:.1f}" y="{y+10:.1f}" text-anchor="middle" font-size="28" font-weight="700" fill="#fff">{n}</text>')
        labels.append((x, y, name))
    boxes = [(px - 30, py - 30, px + 30, py + 30) for px, py in pins] + legboxes
    hit = lambda b: any(not (b[2] < q[0] or b[0] > q[2] or b[3] < q[1] or b[1] > q[3]) for q in boxes)
    for x, y, name in labels:
        name = name if tw(name, 22) < 300 else name[:12] + "…"
        lw = tw(name, 22) + 24
        cands = [(x + 36, y - 19), (x - 36 - lw, y - 19), (x - lw / 2, y + 36), (x - lw / 2, y - 74)]
        bx, by = next(((a, b) for a, b in cands if 8 < a and a + lw < mw - 8 and 8 < b < mh - 46
                       and not hit((a, b, a + lw, b + 38))), cands[0])
        bx = min(max(bx, 8), mw - lw - 8)
        boxes.append((bx, by, bx + lw, by + 38))
        o.append(f'<rect x="{bx:.0f}" y="{by:.0f}" width="{lw:.0f}" height="38" rx="10" fill="#fff" fill-opacity="0.94"/>'
                 f'<text x="{bx+12:.0f}" y="{by+26:.0f}" font-size="22" font-weight="600" fill="{C["ink"]}">{esc(name)}</text>')
    unit = 50 if px_per_km * 50 < 300 and px_per_km < 5 else 5 if px_per_km * 5 < 300 else 1
    sx, sy = 36, mh - 36
    o.append(f'<rect x="{sx-14}" y="{sy-34}" width="{unit*px_per_km+28:.0f}" height="52" rx="10" fill="#fff" fill-opacity="0.85"/>'
             f'<line x1="{sx}" y1="{sy}" x2="{sx+unit*px_per_km:.1f}" y2="{sy}" stroke="{C["ink"]}" stroke-width="4" stroke-linecap="round"/>'
             f'<text x="{sx}" y="{sy-12}" font-size="20" fill="{C["ink"]}">{unit} km</text></svg>')
    return "\n".join(o)


CSS = """
*{box-sizing:border-box} body{margin:0;background:#F5F0E6;color:#1F2A2E;
font-family:-apple-system,"PingFang SC","Noto Sans SC",sans-serif;width:1080px}
.wrap{padding:52px 48px 40px}
.kick{display:flex;justify-content:space-between;font-size:26px;color:#9A8F7E;letter-spacing:2px}
h1{font-size:68px;margin:14px 0 6px;line-height:1.15}
.sub{display:flex;gap:18px;flex-wrap:wrap;font-size:27px;color:#5E6A70;align-items:center}
.tag{background:#C8553D;color:#fff;border-radius:10px;padding:2px 14px;font-size:24px;font-weight:700}
.hard{display:flex;flex-wrap:wrap;gap:10px;margin:22px 0 22px}
.hard span{background:#2F6F8F;color:#fff;font-weight:700;font-size:25px;border-radius:12px;padding:7px 16px}
.hard span.w{background:#C8553D}
.map{border-radius:28px;overflow:hidden;border:2px solid #D9CDB8;line-height:0}
.list{margin-top:26px}
.stop{display:grid;grid-template-columns:62px 1fr;gap:14px;background:#fff;border-radius:22px;padding:22px 24px;margin:0}
.num{width:54px;height:54px;border-radius:50%;background:#C8553D;color:#fff;font-weight:800;font-size:28px;
display:flex;align-items:center;justify-content:center;border:4px solid #fff;box-shadow:0 0 0 2px #C8553D}
.num.dot{background:#46555C;box-shadow:0 0 0 2px #46555C}
.t{font-size:24px;font-weight:700;color:#2F6F8F}
.name{font-size:36px;font-weight:800;margin:2px 0 8px}
.name small{font-size:22px;font-weight:600;color:#9A8F7E;margin-left:10px}
.cut{font-size:20px;font-weight:700;color:#9A5B10;border:2px dashed #D9CDB8;border-radius:8px;padding:0 8px;margin-left:10px;vertical-align:4px}
.ln{display:grid;grid-template-columns:40px 1fr;font-size:25px;line-height:1.45;margin:6px 0}
.ln.w{color:#9A5B10}
.leg{font-size:24px;color:#2F6F8F;font-weight:600;padding:12px 0 12px 86px;border-left:4px dotted #2F6F8F;margin-left:47px}
.foot{margin-top:26px;display:grid;gap:12px}
.box{background:#ECE3D2;border-radius:18px;padding:16px 22px;font-size:25px;line-height:1.5}
.box b{color:#C8553D}
.src{font-size:18px;color:#9A8F7E;margin-top:20px}
"""


def html(trip, d, cache):
    t = trip["trip"]
    rates, base = t["fx"]["rates"], t["fx"].get("base", "AED")
    P = {p["id"]: p for p in trip.get("places", [])}
    BK = {b["id"]: b for b in trip.get("bookings", [])}
    pts, legs, items, n = [], [], [], 0
    for s in d.get("stops", []):
        pl = P.get(s.get("place"), {})
        if s.get("go"):
            items.append(f'<div class="leg">{esc(s["go"].get("text", ""))}'
                         + (f' · ≈ {fmt_money(s["go"]["price"], rates, base).split("≈ ")[-1]}' if s["go"].get("price") and "≈" not in s["go"].get("text", "") and s["go"]["price"]["currency"] != base else "")
                         + "</div>")
        on_map = "lat" in pl and pl.get("type") not in ("机场", "车站")
        if on_map:
            n += 1
            if pts:
                legs.append(short_leg((s.get("go") or {}).get("text", "")))
            pts.append((n, s.get("name") or pl["name"], pl["lat"], pl["lon"], bool(pl.get("far"))))
        lines = []
        tk = s.get("ticket")
        if tk:
            txt = tk.get("text") or ""
            if tk.get("price") and tk["price"]["currency"] != base and "≈" not in txt:
                txt += " ≈ " + fmt_money(tk["price"], rates, base).split("≈ ")[-1]
            lab = TICKET.get(tk["status"], "")
            lines.append(("🎫", (txt if txt.startswith(lab) else f"{lab} · {txt}") + (f' · {tk["where"]}' if tk.get("where") else "")))
        b = BK.get(s.get("booking"))
        if b:
            info = BOOKING[b["status"]] + " · " + b["name"]
            if b["status"] == "booked" and b.get("voucher"):
                info += f'；凭证：{b["voucher"]}'
            elif b["status"] in ("todo", "local") and b.get("where"):
                info += f'；去哪订：{b["where"]}'
            lines.append(("🧾", info))
        for k, ic in (("see", "👀"), ("eat", "🍽")):
            if s.get(k):
                lines.append((ic, s[k]))
        for w in s.get("warn", []):
            lines.append(("⚠️", w))
        for x in s.get("notes", []):
            m = re.match(r"(\S+)\s(.*)", x)
            lines.append((m.group(1), m.group(2)) if m else ("·", x))
        ln = "".join(f'<div class="ln{" w" if ic == "⚠️" else ""}"><span>{ic}</span><span>{esc(tx)}</span></div>' for ic, tx in lines)
        when = (s.get("time") or s.get("slot") or "") + (f'–{s["until"]}' if s.get("until") else "")
        num = f'<div class="num">{n}</div>' if on_map else '<div class="num dot">·</div>'
        name = esc(s.get("name") or pl.get("name", "")) + (f'<small>{esc(pl["name_en"])}</small>' if pl.get("name_en") else "") \
            + ('<span class="cut">累了先砍</span>' if s.get("cut") else "")
        items.append(f'<div class="stop">{num}<div><div class="t">{esc(when)}</div><div class="name">{name}</div>{ln}</div></div>')
    stay = BK.get(d.get("stay"))
    stay_txt = (stay["name"] + ("" if stay["status"] == "booked" else f'（{BOOKING[stay["status"]]}）') + (f' · {d["arrive"]}' if d.get("arrive") else "")) if stay else ("回家" if d.get("last") else "未定")
    hard = "".join(f'<span class="{"w" if isinstance(h, dict) and h.get("warn") else ""}">{esc(h["text"] if isinstance(h, dict) else h)}</span>' for h in d.get("hard", []))
    y, mo, dd = map(int, d["date"].split("-"))
    import datetime
    wd = "周" + WD[datetime.date(y, mo, dd).weekday()]
    # 地图至少要两个有坐标的站；只有一个点的图没有信息量，还会白等底图下载
    mp = f'<div class="map">{day_map(pts, legs, cache)}</div>' if len([p for p in pts if not p[4]]) >= 2 else ""
    short = re.sub(r"（.*?）", "", t["name"])
    fx = t["fx"]
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="wrap">
<div class="kick"><span>{esc(short)} · DAY {d['n']}</span><span>{mo}/{dd} {wd}</span></div>
<h1>{esc(d.get('title', ''))}</h1>
<div class="sub"><span>📍 {esc(d.get('route', ''))}</span>{f"<span>☀️ {esc(d['sun'])}</span>" if d.get('sun') else ""}{f"<span>🌤 {esc(d['weather'])}</span>" if d.get('weather') else ""}{f'<span class="tag">{esc(d["tag"])}</span>' if d.get('tag') else ""}</div>
<div class="hard">{hard}</div>
{mp}
<div class="list">{''.join(items)}</div>
<div class="foot">
<div class="box"><b>今晚住</b>　{esc(stay_txt)}</div>
<div class="box"><b>今天带</b>　{esc(d.get('bring') or '—')}</div>
<div class="box"><b>累了砍</b>　{esc(d.get('cut') or '—')}</div>
<div class="box"><b>今天花费</b>　{esc(d.get('spend') or '待算')}</div>
</div>
<div class="src">汇率：{esc(fx.get('source', ''))}（{esc(fx.get('date', ''))}）· 标「估」的为估算 · 底图 © OpenStreetMap contributors / Natural Earth</div>
</div></body></html>"""


def shoot(htmlfile, png, h=5200):
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={W},{h}",
                    f"--screenshot={png}", htmlfile.as_uri()], capture_output=True, timeout=120)
    from PIL import Image
    im = Image.open(png).convert("RGB")
    bg = im.getpixel((5, im.height - 5))
    bottom = im.height
    for y in range(im.height - 1, 0, -8):
        if any(im.getpixel((x, y)) != bg for x in range(40, im.width - 40, 40)):
            bottom = min(im.height, y + 40)
            break
    im.crop((0, 0, im.width, bottom)).save(png)


def render_all(trip, outdir, cache, only=None):
    d_out = outdir / "sheets"
    d_out.mkdir(parents=True, exist_ok=True)
    short = re.sub(r"（.*?）|\s", "", trip["trip"]["name"])[:12]
    done = []
    for d in trip.get("days", []):
        if only and d["n"] not in only:
            continue
        f = d_out / f"day{d['n']:02d}.html"
        f.write_text(html(trip, d, cache))
        png = d_out / f"{short}-Day{d['n']:02d}-{d['date'][5:].replace('-', '')}.png"
        shoot(f, png)
        f.unlink()
        done.append(png)
    return done
