"""分享版城市地图：3:4 竖版卡片（1080×1440），自绘矢量底图 + 按天编号的点和路线 + 底部清单。

底图数据来自 OpenStreetMap（Overpass API，ODbL，© OpenStreetMap contributors）：只取河流水面、
主干道、公园三类，用自己的配色画成矢量，所以没有外文地名、放大不糊。查询结果缓存在 <缓存>/osm/。
只画已定内容，不放价格和订单信息，可以直接发社媒。只用 Python 标准库。
"""
import json, math, urllib.parse, urllib.request
from pathlib import Path

OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter"]       # 主站繁忙时依次换公共镜像
UA = "trip-card/1.0 (personal trip planner; cached queries)"
W, H = 1080, 1440
MAP = (48, 236, 984, 800)                       # 地图面板 x, y, w, h
C = {"bg": "#F5F0E6", "land": "#ECE3D2", "water": "#9CC9DB", "road": "#FFFFFF", "case": "#DDD0BA",
     "park": "#D3E2BC", "ink": "#1F2A2E", "sub": "#5E6A70", "faint": "#9A8F7E"}
DAY_COLORS = ["#C8553D", "#2F6F8F", "#6A8E3A", "#8C5A9E", "#C98A1B"]
TIER = {"hang": "夯", "top": "顶级", "good": "人上人", "npc": "NPC"}


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


REUSE = 16        # 已缓存范围最多是请求范围的几倍时直接复用；每日实用图放宽到 64（画面外的线不画，图不会膨胀）
TIMEOUT = 90      # 单个镜像等多久；公共接口常卡住，宁可换下一个


def _overpass(bbox, cache, what="base"):
    """取 bbox 内的水系、主干道、公园。缓存按范围命名，已缓存的大范围能覆盖时直接复用，不再请求。"""
    s, w, n, e = bbox
    d = cache / ("osm" if what == "base" else "osm-coast")
    d.mkdir(parents=True, exist_ok=True)
    hits = []
    for f in d.glob("*.json"):
        try:
            fs, fw, fn, fe = map(float, f.stem.split("_"))
        except ValueError:
            continue
        area = (fn - fs) * (fe - fw)
        if fs <= s and fw <= w and fn >= n and fe >= e and area <= REUSE * (n - s) * (e - w):
            hits.append((area, f))                         # 只复用不太大的缓存：大范围数据会让图膨胀到几十 MB
    if hits:
        return json.loads(min(hits)[1].read_text())["elements"]
    ps, pw = (n - s) * 0.25, (e - w) * 0.25            # 外扩 25%，取景微调时能复用
    s, w, n, e = round(s - ps, 4), round(w - pw, 4), round(n + ps, 4), round(e + pw, 4)
    q = (f'[out:json][timeout:180];('
         f'way["waterway"="river"]({s},{w},{n},{e});'
         f'way["natural"="water"]({s},{w},{n},{e});'
         f'way["highway"~"^(motorway|trunk|primary)$"]({s},{w},{n},{e});'
         f'way["leisure"="park"]({s},{w},{n},{e}););out geom;') if what == "base" else \
        f'[out:json][timeout:120];way["natural"="coastline"]({s},{w},{n},{e});out geom;'

    f = d / f"{s}_{w}_{n}_{e}.json"
    err = None
    for url in OVERPASS:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                f.write_bytes(r.read())
            return json.loads(f.read_text())["elements"]
        except Exception as ex:
            err = ex
    raise RuntimeError(f"Overpass 都没取到：{err}")


def _sea(coast, X, Y, rect):
    """把海岸线拼成海面多边形。OSM 约定海岸线左侧是陆地、右侧是水：链条裁到画框后，
    从每段的出口沿画框顺时针走到下一段的入口，围出的就是海。整圈落在画框里的闭合链是岛。"""
    x0, y0, x1, y1 = rect
    # 1. 按端点把 way 接成链
    ways = [[(X(p["lat"], p["lon"]), Y(p["lat"], p["lon"])) for p in e["geometry"]] for e in coast if "geometry" in e]
    chains = []
    while ways:
        c = ways.pop()
        grown = True
        while grown:
            grown = False
            for i, w in enumerate(ways):
                if w[0] == c[-1]:
                    c += w[1:]; ways.pop(i); grown = True; break
                if w[-1] == c[0]:
                    c = w[:-1] + c; ways.pop(i); grown = True; break
        chains.append(c)
    inside = lambda p: x0 <= p[0] <= x1 and y0 <= p[1] <= y1
    def cross(p, q):                                     # 线段与画框的交点（取离 p 最近的）
        best = None
        for (a, b, fixed, axis) in ((p[0], q[0], x0, 0), (p[0], q[0], x1, 0), (p[1], q[1], y0, 1), (p[1], q[1], y1, 1)):
            if a == b or not (min(a, b) <= fixed <= max(a, b)):
                continue
            t = (fixed - a) / (b - a)
            pt = (fixed, p[1] + t * (q[1] - p[1])) if axis == 0 else (p[0] + t * (q[0] - p[0]), fixed)
            if x0 - 1e-6 <= pt[0] <= x1 + 1e-6 and y0 - 1e-6 <= pt[1] <= y1 + 1e-6 and (best is None or t < best[0]):
                best = (t, pt)
        return best[1] if best else None
    segs, islands = [], []
    for c in chains:
        if c[0] == c[-1] and all(inside(p) for p in c):
            islands.append(c); continue
        cur = [c[0]] if inside(c[0]) else []
        for p, q in zip(c, c[1:]):
            if inside(p) and inside(q):
                cur.append(q)
            elif inside(p):
                cur.append(cross(p, q)); segs.append(cur); cur = []
            elif inside(q):
                cur = [cross(q, p), q]
        if cur and len(cur) > 1:
            segs.append(cur)
    on_edge = lambda p: min(abs(p[0] - x0), abs(p[0] - x1), abs(p[1] - y0), abs(p[1] - y1)) < 1e-3
    segs = [g for g in segs if len(g) > 1 and all(g_ is not None for g_ in g) and on_edge(g[0]) and on_edge(g[-1])]
    W_, H_ = x1 - x0, y1 - y0
    P = 2 * (W_ + H_)
    def t(p):                                            # 画框周长上的位置，从左上角顺时针
        x, y = p
        if abs(y - y0) < 1e-3: return x - x0
        if abs(x - x1) < 1e-3: return W_ + (y - y0)
        if abs(y - y1) < 1e-3: return W_ + H_ + (x1 - x)
        return 2 * W_ + H_ + (y1 - y)
    corners = [(W_, (x1, y0)), (W_ + H_, (x1, y1)), (2 * W_ + H_, (x0, y1)), (P, (x0, y0))]
    polys, used = [], set()
    for i in range(len(segs)):
        if i in used:
            continue
        poly, j = [], i
        while j not in used:
            used.add(j)
            poly += segs[j]
            te = t(segs[j][-1])
            nxt = min(range(len(segs)), key=lambda k: (t(segs[k][0]) - te) % P)
            ts = t(segs[nxt][0])
            for cpos, cpt in sorted(corners, key=lambda c: (c[0] - te) % P):
                if 0 < (cpos - te) % P < (ts - te) % P or (ts - te) % P == 0:
                    poly.append(cpt)
            j = nxt
        polys.append(poly)
    return polys, islands


def base(o, X, Y, bbox, px_per_km, cache, rect=None):
    """自绘矢量底图：海面（由海岸线拼出）、公园、河流、水面、主干道（白色加描边）。分享版和决策版共用。
    rect：画框在画布上的范围 (x0, y0, x1, y1)，拼海面时用。返回 (海面多边形, 岛)，供"住宿区落在海里"检查。"""
    polys, islands = [], []
    if rect:
        try:
            polys, islands = _sea(_overpass(bbox, cache, "coast"), X, Y, rect)
            for g in polys:
                o.append('<path d="M' + " L".join(f"{x:.0f},{y:.0f}" for x, y in g) + f'Z" fill="{C["water"]}"/>')
            for g in islands:
                o.append('<path d="M' + " L".join(f"{x:.0f},{y:.0f}" for x, y in g) + f'Z" fill="{C["land"]}"/>')
        except RuntimeError:
            pass                                          # 海岸线没取到：少画海，不挡出图
    els = _overpass(bbox, cache)
    def path(g):                                         # 取整并丢掉相距不到 2 像素的点，文件小一半以上
        out, last = [], None
        for p in g:
            q = (round(X(p["lat"], p["lon"])), round(Y(p["lat"], p["lon"])))
            if last is None or abs(q[0] - last[0]) + abs(q[1] - last[1]) >= 2:
                out.append(q); last = q
        if len(out) == 1:
            out.append(out[0])
        return "M" + " L".join(f"{x},{y}" for x, y in out)
    kind = lambda e: ("park" if e["tags"].get("leisure") == "park" else "waterpoly" if e["tags"].get("natural") == "water"
                      else "river" if e["tags"].get("waterway") == "river" else "canal" if e["tags"].get("waterway") == "canal"
                      else "road")
    groups = {"park": [], "waterpoly": [], "river": [], "canal": [], "road": []}
    s0, w0, n0, e0 = bbox
    def near(g):                                         # 整条都在画框外的不画
        return any(s0 <= p["lat"] <= n0 and w0 <= p["lon"] <= e0 for p in g)
    for e in els:
        if "geometry" in e and near(e["geometry"]):
            groups[kind(e)].append(e)
    for e in groups["park"]:
        o.append(f'<path d="{path(e["geometry"])}Z" fill="{C["park"]}"/>')
    rw = max(6, 0.45 * px_per_km)                        # 尼罗河约 450 m 宽
    for e in groups["river"]:
        o.append(f'<path d="{path(e["geometry"])}" fill="none" stroke="{C["water"]}" stroke-width="{rw:.1f}" stroke-linecap="round" stroke-linejoin="round"/>')
    for e in groups["waterpoly"]:
        o.append(f'<path d="{path(e["geometry"])}Z" fill="{C["water"]}"/>')
    rank = lambda e: {"motorway": 3, "trunk": 2.4, "primary": 1.6}.get(e["tags"].get("highway"), 1.2)
    for e in groups["road"]:
        o.append(f'<path d="{path(e["geometry"])}" fill="none" stroke="{C["case"]}" stroke-width="{rank(e)*2+2:.1f}" stroke-linecap="round"/>')
    for e in groups["road"]:
        o.append(f'<path d="{path(e["geometry"])}" fill="none" stroke="{C["road"]}" stroke-width="{rank(e)*2:.1f}" stroke-linecap="round"/>')
    return polys, islands


def in_sea(x, y, polys, islands):
    """点是否落在海面里（射线法）。"""
    def inside(g):
        c = False
        for (x1, y1), (x2, y2) in zip(g, g[1:] + g[:1]):
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                c = not c
        return c
    return any(inside(g) for g in polys) and not any(inside(g) for g in islands)



def render(trip, city_id, cache):
    """按 trip.json 出这个城市的分享图：days[].city 等于该城市的日程、选中的住宿区（标签用 nights）。
    没有日程时返回 None；有 tbd 的日程或该城市还有待定决定时，标题旁标"草稿"。"""
    days = [d for d in trip.get("days", []) if d.get("city") == city_id and d.get("stops")]
    if not days:
        return None
    city = next(c for c in trip["cities"] if c["id"] == city_id)
    P = {p["id"]: p for p in trip["places"]}
    dd = [(f'D{d["n"]} · {d.get("date", "")[5:].replace("-", "/")} {d.get("title", "")}'.strip(),
           [s["place"] for s in d["stops"] if s.get("place") in P and P[s["place"]].get("type") not in ("机场", "车站")
            and "lat" in P[s["place"]] and P[s["place"]].get("city") == city_id])             # 当天去了别的城市的站（如飞到阿斯旺后的集市）不拉进这张图
          for d in days]
    dd = [x for x in dd if x[1]]
    stays = [(a["name"], "住 " + a["nights"] if a.get("nights") else "住") for a in city.get("areas", []) if a.get("selected")]
    if not stays:                                         # 住宿区还没定：草稿图先用推荐的区
        stays = [(a["name"], "推荐住") for a in city.get("areas", []) if a.get("recommend")]
    draft = any(d.get("tbd") for d in days) or any(x.get("city") == city_id and x.get("status") == "open"
                                                  for x in trip.get("issues", []))
    return _render(trip, city_id, dd, stays, cache, draft)


def _render(trip, city_id, days, stays, cache, draft=False):
    """days: [(标题, [place_id, ...])]，far=true 的地点画在地图边缘；stays: [(area 名, 标签)]。"""
    city = next(c for c in trip["cities"] if c["id"] == city_id)
    P = {p["id"]: p for p in trip["places"]}
    areas = {a["name"]: a for a in city.get("areas", [])}
    hubs = [p for p in trip["places"] if p.get("city") == city_id and p.get("type") in ("机场", "车站") and "lat" in p]
    far = {i for _, ids in days for i in ids if P[i].get("far")}
    pts = [(P[i]["lat"], P[i]["lon"]) for _, ids in days for i in ids if i not in far] + \
          [(areas[n]["lat"], areas[n]["lon"]) for n, _ in stays]          # 机场车站不参与取景，画面外的画在边缘

    mx, my, mw, mh = MAP
    rows = max(len(ids) for _, ids in days)
    mh -= max(0, rows - 3) * 58                           # 清单超过 3 行就压缩地图，底部不溢出
    lat0 = sum(p[0] for p in pts) / len(pts)
    k = math.cos(math.radians(lat0))
    xs, ys = [lo * k for _, lo in pts], [la for la, _ in pts]
    m = 110                                              # 点到面板边缘的留白
    s = min((mw - 2 * m) / (max(xs) - min(xs) or 1e-3), (mh - 2 * m) / (max(ys) - min(ys) or 1e-3))
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    X = lambda la, lo: mx + mw / 2 + (lo * k - cx) * s
    Y = lambda la, lo: my + mh / 2 - (la - cy) * s
    bbox = (cy - mh / 2 / s, (cx - mw / 2 / s) / k, cy + mh / 2 / s, (cx + mw / 2 / s) / k)
    px_per_km = s / 111.0

    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
         f'font-family="PingFang SC, Noto Sans SC, sans-serif">',
         f'<defs><clipPath id="mp"><rect x="{mx}" y="{my}" width="{mw}" height="{mh}" rx="28"/></clipPath></defs>',
         f'<rect width="{W}" height="{H}" fill="{C["bg"]}"/>']

    # 标题区
    nights = city.get("days", "")
    import re
    total = sum(c.get("nights") or 0 for c in trip["cities"] if c.get("order") is not None)
    kicker = re.sub(r"\s*\d+\s*天.*$", "", trip["trip"]["name"].split("（")[0]) + (f" · {total} 晚" if total else "")
    o.append(f'<text x="56" y="92" font-size="26" letter-spacing="3" fill="{C["faint"]}">{_esc(kicker)}</text>')
    o.append(f'<text x="52" y="178" font-size="92" font-weight="700" fill="{C["ink"]}">{_esc(city["name"].split(" ")[0])}</text>')
    tw = 92 * 1.02 * len(city["name"].split(" ")[0])
    if draft:
        o.append(f'<rect x="{52 + tw + 16:.0f}" y="118" width="96" height="48" rx="12" fill="#C98A1B"/>'
                 f'<text x="{52 + tw + 64:.0f}" y="152" text-anchor="middle" font-size="28" font-weight="700" fill="#fff">草稿</text>')
        tw += 120
    if city.get("name_en"):
        o.append(f'<text x="{52 + tw + 20:.0f}" y="178" font-size="40" fill="{C["sub"]}">{_esc(city["name_en"])}</text>')
    o.append(f'<text x="{W-56}" y="132" text-anchor="end" font-size="30" fill="{C["sub"]}">{_esc(nights)}</text>'
             f'<text x="{W-56}" y="176" text-anchor="end" font-size="26" fill="{C["faint"]}">{_esc(" → ".join(l + " " + n.split(" ")[0] for n, l in stays))}</text>')

    # 底图
    o.append(f'<g clip-path="url(#mp)"><rect x="{mx}" y="{my}" width="{mw}" height="{mh}" fill="{C["land"]}"/>')
    base(o, X, Y, bbox, px_per_km, cache, (mx, my, mx + mw, my + mh))

    # 住宿区：柔和色块
    for n, label in stays:
        a = areas[n]
        o.append(f'<circle cx="{X(a["lat"], a["lon"]):.1f}" cy="{Y(a["lat"], a["lon"]):.1f}" r="{max(40, a.get("radius_km", 1) * px_per_km):.1f}" '
                 f'fill="{C["ink"]}" fill-opacity="0.07" stroke="{C["ink"]}" stroke-opacity="0.35" stroke-width="2" stroke-dasharray="2 6" stroke-linecap="round"/>')
    o.append("</g>")
    o.append(f'<rect x="{mx}" y="{my}" width="{mw}" height="{mh}" rx="28" fill="none" stroke="#D9CDB8" stroke-width="2"/>')

    # 每天的路线
    for d, (_, ids) in enumerate(days):
        col = DAY_COLORS[d % len(DAY_COLORS)]
        if len([i for i in ids if i not in far]) > 1:
            d_ = "M" + " L".join(f'{X(P[i]["lat"], P[i]["lon"]):.1f},{Y(P[i]["lat"], P[i]["lon"]):.1f}' for i in ids if i not in far)
            o.append(f'<path d="{d_}" fill="none" stroke="{col}" stroke-width="7" stroke-dasharray="1 15" stroke-linecap="round" stroke-linejoin="round"/>')

    taken = []
    def pill(x, y, text, fill, fg="#fff", fs=24, anchor="middle"):
        w = sum(fs * (1.0 if ord(c) > 255 else 0.6) for c in text) + 28
        x0 = x - w / 2 if anchor == "middle" else x - w if anchor == "end" else x
        taken.append((x0, y - fs, x0 + w, y + fs))
        o.append(f'<rect x="{x0:.1f}" y="{y-fs*0.85:.1f}" width="{w:.1f}" height="{fs*1.7:.1f}" rx="{fs*0.85:.1f}" fill="{fill}"/>'
                 f'<text x="{x0+w/2:.1f}" y="{y+fs*0.35:.1f}" text-anchor="middle" font-size="{fs}" font-weight="600" fill="{fg}">{_esc(text)}</text>')

    for n, label in stays:
        a = areas[n]
        pill(X(a["lat"], a["lon"]), Y(a["lat"], a["lon"]) - max(40, a.get("radius_km", 1) * px_per_km) - 22, label, C["ink"])
    def edge(hx, hy, la, lo, name, fill):
        """画面外的点：贴到方向所在的角，写方向和到最近住宿区的距离。"""
        a = min((areas[n] for n, _ in stays), key=lambda a: (a["lat"] - la) ** 2 + (a["lon"] - lo) ** 2) if stays else \
            {"lat": cy, "lon": cx / k}
        km = math.hypot((a["lat"] - la) * 111, (a["lon"] - lo) * 111 * k)
        ccx, ccy = mx + mw / 2, my + mh / 2
        right, top = hx > ccx, hy < ccy
        arrow = "↗" if right and top else "↘" if right else "↖" if top else "↙"
        slot = (right, top)
        used_corner[slot] = used_corner.get(slot, -1) + 1
        base = 44 + (70 if not right and not top else 0)  # 左下角留给比例尺
        py_ = (my + base + 50 * used_corner[slot]) if top else (my + mh - base - 50 * used_corner[slot])
        px_ = mx + mw - 24 if right else mx + 24
        w_ = sum(22 * (1.0 if ord(c) > 255 else 0.6) for c in name) + 200
        x0_ = px_ - w_ if right else px_
        busy = taken + [(qx - 30, qy - 30, qx + 30, qy + 30) for qx, qy in pin_xy]
        free = lambda y: not any(not (x0_ + w_ < a or x0_ > c or y + 22 < b or y - 22 > d) for a, b, c, d in busy)
        cands = [my + 44 + 50 * i for i in range(3)] + [my + mh - 114 - 50 * i for i in range(3)]   # 上角 3 格、下角 3 格（下角让开比例尺）
        if not top:
            cands = cands[3:] + cands[:3]
        py_ = next((y for y in cands if free(y)), py_)   # 挑第一个不压住宿标签和编号点的位置
        pill(px_, py_, f"{name} {arrow} 约 {km:.0f} km", fill, fs=22, anchor="end" if right else "start")
    used_corner = {}
    pin_xy = [(X(P[i]["lat"], P[i]["lon"]), Y(P[i]["lat"], P[i]["lon"])) for _, ids in days for i in ids if i not in far]

    for h in hubs:
        name = ("✈ " if h["type"] == "机场" else "") + h["name"].split(" ")[0]
        hx, hy = X(h["lat"], h["lon"]), Y(h["lat"], h["lon"])
        if mx + 90 < hx < mx + mw - 90 and my + 40 < hy < my + mh - 40:
            pill(hx, hy, name, "#46555C")
        else:
            edge(hx, hy, h["lat"], h["lon"], name, "#46555C")

    # 编号点（后画，压在最上面）
    n, pins = 0, []
    for d, (_, ids) in enumerate(days):
        col = DAY_COLORS[d % len(DAY_COLORS)]
        for i in ids:
            n += 1
            x, y = X(P[i]["lat"], P[i]["lon"]), Y(P[i]["lat"], P[i]["lon"])
            while any(abs(x - qx) < 50 and abs(y - qy) < 50 for qx, qy in pins):   # 离得太近的点错开，编号不叠
                x += 52
            pins.append((x, y))
            if i in far:
                edge(x, y, P[i]["lat"], P[i]["lon"], f'{n} {P[i]["name"]}', col)
                continue
            o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="27" fill="{col}" stroke="#fff" stroke-width="5"/>'
                     f'<text x="{x:.1f}" y="{y+10:.1f}" text-anchor="middle" font-size="28" font-weight="700" fill="#fff">{n}</text>')

    # 比例尺
    km = 5 if px_per_km * 5 < 260 else 2
    sx, sy = mx + 36, my + mh - 40
    o.append(f'<rect x="{sx-14}" y="{sy-34}" width="{km*px_per_km+28:.0f}" height="52" rx="10" fill="#fff" fill-opacity="0.85"/>'
             f'<line x1="{sx}" y1="{sy}" x2="{sx+km*px_per_km:.1f}" y2="{sy}" stroke="{C["ink"]}" stroke-width="4" stroke-linecap="round"/>'
             f'<text x="{sx}" y="{sy-12}" font-size="20" fill="{C["ink"]}">{km} km</text>')

    # 清单
    y0, colw = my + mh + 70, (W - 112) / max(1, len(days))
    n = 0
    for d, (title, ids) in enumerate(days):
        col = DAY_COLORS[d % len(DAY_COLORS)]
        x = 56 + d * colw
        tw_ = sum(1.0 if ord(ch) > 255 else 0.6 for ch in title)
        fs_ = min(30, (colw - 40) / tw_)                  # 标题太长就缩字号，不出画面
        o.append(f'<rect x="{x}" y="{y0-30}" width="10" height="36" rx="5" fill="{col}"/>'
                 f'<text x="{x+22}" y="{y0}" font-size="{fs_:.0f}" font-weight="700" fill="{col}">{_esc(title)}</text>')
        for j, i in enumerate(ids):
            n += 1
            yy = y0 + 62 + j * 58
            p = P[i]
            o.append(f'<circle cx="{x+18}" cy="{yy-10}" r="17" fill="{col}"/>'
                     f'<text x="{x+18}" y="{yy-2}" text-anchor="middle" font-size="20" font-weight="700" fill="#fff">{n}</text>'
                     f'<text x="{x+48}" y="{yy}" font-size="{min(28, (colw - 70) / max(1, sum(1.0 if ord(ch) > 255 else 0.6 for ch in p["name"]))):.0f}" fill="{C["ink"]}">{_esc(p["name"])}</text>')
            if p.get("tier") in ("hang", "top"):
                tx = x + 48 + sum(28 * (1.0 if ord(c) > 255 else 0.6) for c in p["name"]) + 12
                o.append(f'<rect x="{tx:.0f}" y="{yy-26}" width="{24*len(TIER[p["tier"]])+20}" height="34" rx="8" fill="{col}" fill-opacity="0.14"/>'
                         f'<text x="{tx+10:.0f}" y="{yy-2}" font-size="22" font-weight="600" fill="{col}">{TIER[p["tier"]]}</text>')
    o.append(f'<text x="56" y="{H-36}" font-size="19" fill="{C["faint"]}">底图数据 © OpenStreetMap contributors</text>'
             f'<text x="{W-56}" y="{H-36}" text-anchor="end" font-size="19" fill="{C["faint"]}">trip-card</text></svg>')
    return "\n".join(o)
