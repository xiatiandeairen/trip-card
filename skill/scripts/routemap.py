"""全程路线图：城市（按 order）、城市间交通（kind=intercity 且 selected）、城外一日游（kind=excursion），输出 SVG。

底图用 OpenStreetMap 瓦片（与 citymap 共用缓存），半透明铺底；包车线是两点直连的示意，不是实际道路。
只用 Python 标准库。
"""
import math
from citymap import _merc, _tile, _esc

MODE = {"飞机": ("fly", "#1F3A5F", ' stroke-dasharray="10 7"'), "火车": ("rail", "#6A4C93", ' stroke-dasharray="14 5 3 5"'),
        "卧铺火车": ("rail", "#6A4C93", ' stroke-dasharray="14 5 3 5"')}
ROAD = ("road", "#C2410C", "")
TRIP = ("trip", "#8A5A00", ' stroke-dasharray="3 5"')
W, PAD = 760, 60


def _d(s):
    """YYYY-MM-DD → M/D，地图上的标签短一点。"""
    s = str(s or "")
    return f"{int(s[5:7])}/{int(s[8:10])}" if len(s) == 10 and s[4] == "-" else s


def render(trip, cache):
    cities = sorted([c for c in trip.get("cities", []) if c.get("order") is not None and "lat" in c], key=lambda c: c["order"])
    if len(cities) < 2:
        return None
    C = {c["id"]: c for c in trip.get("cities", [])}
    P = {p["id"]: p for p in trip.get("places", [])}
    legs = []
    for x in trip.get("transport", []):
        if not x.get("selected"):
            continue
        if x.get("kind") == "intercity" and x.get("from_city") in C and x.get("to_city") in C:
            a, b = C[x["from_city"]], C[x["to_city"]]
            sty = MODE.get(x.get("mode"), ROAD)
            legs.append(((a["lat"], a["lon"]), (b["lat"], b["lon"]), sty, f'{_d(x.get("date"))} {x.get("mode", "")}'.strip()))
    for x in trip.get("transport", []):            # 一日游：选中的，或还没选时任取一个候选画成"待定"
        if x.get("kind") == "excursion" and x.get("place") in P and x.get("city") in C and "lat" in P[x["place"]]:
            key = (x["city"], x["place"])
            if any(l[4] == key for l in legs if len(l) > 4):
                continue
            chosen = next((y for y in trip["transport"] if y.get("kind") == "excursion" and y.get("place") == x["place"] and y.get("selected")), None)
            a, p = C[x["city"]], P[x["place"]]
            legs.append(((a["lat"], a["lon"]), (p["lat"], p["lon"]), TRIP,
                         f'{_d(x.get("date"))} {(chosen or {}).get("mode", "")}当天往返{"" if chosen else "（待定）"}'.strip(), key))
    nodes = [(c["name"].split(" ")[0] + (f'（{c["nights"]} 晚）' if c.get("nights") else ""), c["lat"], c["lon"], True) for c in cities]
    nodes += [(P[l[4][1]]["name"].replace("神庙", ""), P[l[4][1]]["lat"], P[l[4][1]]["lon"], False) for l in legs if len(l) > 4]

    pts = [(la, lo) for _, la, lo, _ in nodes]
    z = 10
    while z > 3:
        xs = [_merc(la, lo, z) for la, lo in pts]
        if max(p[0] for p in xs) - min(p[0] for p in xs) <= W - 2 * PAD - 220 and max(p[1] for p in xs) - min(p[1] for p in xs) <= 900:
            break
        z -= 1
    xs = [_merc(la, lo, z) for la, lo in pts]
    x0, x1 = min(p[0] for p in xs), max(p[0] for p in xs)
    y0, y1 = min(p[1] for p in xs), max(p[1] for p in xs)
    H = int(max(560, y1 - y0 + 2 * PAD + 60))
    ox, oy = (x0 + x1) / 2 - W / 2, (y0 + y1) / 2 - H / 2
    XY = lambda la, lo: (_merc(la, lo, z)[0] - ox, _merc(la, lo, z)[1] - oy)

    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="PingFang SC, Noto Sans SC, sans-serif">',
         '<defs><marker id="a" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
         '<path d="M0,0L10,5L0,10z" fill="context-stroke"/></marker></defs>']
    for tx in range(int(ox // 256), int((ox + W) // 256) + 1):
        for ty in range(int(oy // 256), int((oy + H) // 256) + 1):
            o.append(f'<image x="{tx*256-ox:.0f}" y="{ty*256-oy:.0f}" width="256" height="256" opacity="0.75" '
                     f'href="data:image/png;base64,{_tile(cache, z, tx, ty)}"/>')
    o.append(f'<rect width="{W}" height="{H}" fill="#fff" fill-opacity="0.25"/>')
    labels, n = [], 0
    for l in legs:
        (a, b, (kind, col, dash), text) = l[:4]
        (ax, ay), (bx, by) = XY(*a), XY(*b)
        bend = 0.25 if kind == "fly" else 0.0
        mx_, my_ = (ax + bx) / 2, (ay + by) / 2
        cx, cy = mx_ - (by - ay) * bend, my_ + (bx - ax) * bend
        mk = ' marker-end="url(#a)"' + (' marker-start="url(#a)"' if kind == "trip" else "")
        o.append(f'<path d="M{ax:.0f},{ay:.0f} Q{cx:.0f},{cy:.0f} {bx:.0f},{by:.0f}" fill="none" stroke="{col}" stroke-width="4"{dash}{mk} stroke-linecap="round"/>')
        if kind != "trip":
            n += 1
            text = "①②③④⑤⑥⑦⑧⑨⑩"[n - 1] + " " + text if n <= 10 else text
        labels.append((0.25 * ax + 0.5 * cx + 0.25 * bx, 0.25 * ay + 0.5 * cy + 0.25 * by, text, col))
    for name, la, lo, big in nodes:
        x, y = XY(la, lo)
        o.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{11 if big else 7}" fill="{"#0E7C7B" if big else "#fff"}" stroke="{"#fff" if big else "#0E7C7B"}" stroke-width="3"/>')
        left = x > W - 200
        o.append(f'<text x="{x + (-16 if left else 16):.0f}" y="{y+6:.0f}" text-anchor="{"end" if left else "start"}" font-size="{19 if big else 15}" '
                 f'font-weight="700" fill="#16302E" stroke="#fff" stroke-width="5" paint-order="stroke">{_esc(name)}</text>')
    for x, y, text, col in labels:
        o.append(f'<text x="{x+10:.0f}" y="{y:.0f}" font-size="15" font-weight="700" fill="{col}" stroke="#fff" stroke-width="5" paint-order="stroke">{_esc(text)}</text>')
    used = []
    for _, sty, _ in [(None, l[2], None) for l in legs]:
        if sty not in used:
            used.append(sty)
    names = {"fly": "飞机", "road": "包车 / 大巴（直线示意）", "rail": "火车", "trip": "当天往返"}
    ends = [x for x in trip.get("transport", []) if x.get("kind") == "international" and x.get("selected")]
    lh = 30 + 24 * len(used) + 20 * len(ends) + (10 if ends else 0)
    lx = W - 272
    o.append(f'<rect x="{lx}" y="10" width="262" height="{lh}" rx="8" fill="#fff" fill-opacity="0.94" stroke="#D5DEDB"/>')
    for i, (kind, col, dash) in enumerate(used):
        y = 32 + 24 * i
        o.append(f'<line x1="{lx+12}" y1="{y}" x2="{lx+52}" y2="{y}" stroke="{col}" stroke-width="4"{dash}/>'
                 f'<text x="{lx+62}" y="{y+5}" font-size="13.5" fill="#16302E">{names[kind]}</text>')
    for i, x in enumerate(ends):
        y = 32 + 24 * len(used) + 6 + 20 * i
        o.append(f'<text x="{lx+12}" y="{y}" font-size="12.5" fill="#5B6E6B">{_esc(_d(x.get("date")))} {_esc(x.get("depart", ""))} '
                 f'{_esc(x.get("from", ""))} → {_esc(x.get("to", ""))}</text>')
    o.append(f'<text x="{W-8}" y="{H-8}" text-anchor="end" font-size="11" fill="#5B6E6B" stroke="#fff" stroke-width="3" paint-order="stroke">© OpenStreetMap contributors</text></svg>')
    return "\n".join(o)
