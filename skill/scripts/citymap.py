"""决策版城市地图：自绘矢量底图（与分享版共用）+ 全部候选景点（按档位着色、带名字）、住宿分区
（已选实线、推荐和备选虚线）、机场车站；画面外的机场和远处一日游贴边标方向和距离。输出独立 SVG。

另外提供 OpenStreetMap 标准瓦片的下载和缓存（_tile），全程路线图用它铺底：按 OSM 瓦片使用政策
带可识别的 User-Agent、注明出处、缓存到 <缓存>/tiles-osm/。（CARTO 公共瓦片 2026-11 起要 API key，不用。）
只用 Python 标准库。
"""
import base64, math, urllib.request
from pathlib import Path

TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
UA = "trip-card/1.0 (personal trip planner; static map, cached tiles)"
W, H_MAX, PAD = 960, 680, 70           # 画布宽、最大高、四周留白（像素）
TIER = {"hang": ("#D2421F", "夯"), "top": ("#D98A10", "顶级"), "good": ("#2E8B57", "人上人"),
        "npc": ("#8A9592", "NPC"), "la": ("#7A4FA0", "拉完了"), "none": ("#4D7C8A", "未评")}
TRANSPORT = {"机场", "车站", "码头", "交通"}
SEL, ALT = "#0E7C7B", "#6B7F7C"
WARN = []                                     # 出图时发现的数据矛盾，build.py 收进完整度清单


def _merc(lat, lon, z):
    n = 256 * 2 ** z
    x = (lon + 180) / 360 * n
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    return x, y


def _tile(cache, z, x, y):
    f = cache / "tiles-osm" / str(z) / str(x) / f"{y}.png"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(TILE_URL.format(z=z, x=x, y=y), headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            f.write_bytes(r.read())
    return base64.b64encode(f.read_bytes()).decode()


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _textw(s, fs):
    return sum(fs * 1.05 if ord(c) > 255 else fs * 0.66 for c in s)   # 粗体估宽，宁大勿小


def render(trip, city_id, cache):
    """返回 SVG 字符串；城市没有带坐标的地点或分区时返回 None。"""
    from sharemap import base, in_sea, C as PAL
    city = next(c for c in trip.get("cities", []) if c["id"] == city_id)
    allp = [p for p in trip.get("places", []) if p.get("city") == city_id and "lat" in p and p.get("tier") != "la"]
    hubs = [p for p in allp if p.get("type") in TRANSPORT]
    far = [p for p in allp if p.get("far")]
    places = [p for p in allp if p not in hubs and p not in far]
    areas = [a for a in city.get("areas", []) if "lat" in a]
    pts = [(p["lat"], p["lon"]) for p in places] + [(a["lat"], a["lon"]) for a in areas]
    if not pts:
        return None
    H = 680
    lat0 = sum(p[0] for p in pts) / len(pts)
    k = math.cos(math.radians(lat0))
    xs = [lo * k for _, lo in pts] + [a["lon"] * k + d * a.get("radius_km", 1) / 111 for a in areas for d in (-1, 1)]
    ys = [la for la, _ in pts] + [a["lat"] + d * a.get("radius_km", 1) / 111 for a in areas for d in (-1, 1)]
    s = min((W - 2 * PAD - 120) / (max(xs) - min(xs) or 1e-3), (H - 2 * PAD) / (max(ys) - min(ys) or 1e-3))
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    X = lambda la, lo: W / 2 + (lo * k - cx) * s
    Y = lambda la, lo: H / 2 - (la - cy) * s
    bbox = (cy - H / 2 / s, (cx - W / 2 / s) / k, cy + H / 2 / s, (cx + W / 2 / s) / k)
    km = s / 111.0
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
         f'font-family="PingFang SC, Noto Sans SC, Microsoft YaHei, sans-serif">',
         f'<rect width="{W}" height="{H}" fill="{PAL["land"]}"/>']
    polys, islands = base(o, X, Y, bbox, km, cache, (0, 0, W, H))
    for a in areas:                                       # 住宿区中心落在海里多半是坐标写错了
        if in_sea(X(a["lat"], a["lon"]), Y(a["lat"], a["lon"]), polys, islands):
            WARN.append(f"{city['name'].split(' ')[0]}：住宿区“{a['name']}”的中心点落在海里，坐标可能写错了")

    placed = [[0, 0, 160, 200]]                          # 已占用矩形，左上角留给图例
    over = lambda r: any(not (r[2] < q[0] or r[0] > q[2] or r[3] < q[1] or r[1] > q[3]) for q in placed)
    fits = lambda c: c[0] >= 2 and c[2] <= W - 2 and c[1] >= 2 and c[3] <= H - 2 and not over(c)
    area_geo = []
    for a in sorted(areas, key=lambda a: (a.get("selected", False), a.get("recommend", False))):
        x, y = X(a["lat"], a["lon"]), Y(a["lat"], a["lon"])
        r = max(16, a.get("radius_km", 1) * km)
        col = SEL if a.get("selected") or a.get("recommend") else ALT
        dash = "" if a.get("selected") else ' stroke-dasharray="7 5"'
        o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{col}" fill-opacity="{0.2 if a.get("selected") else 0.08}" '
                 f'stroke="{col}" stroke-width="{3 if a.get("selected") else 2}"{dash}/>')
        area_geo.append((a, x, y, r, col))
    for p in places + [h for h in hubs if 8 < X(h["lat"], h["lon"]) < W - 8 and 8 < Y(h["lat"], h["lon"]) < H - 8]:
        x, y = X(p["lat"], p["lon"]), Y(p["lat"], p["lon"]); placed.append([x - 9, y - 9, x + 9, y + 9])
        if p.get("type") in TRANSPORT:
            o.append(f'<rect x="{x-10:.1f}" y="{y-10:.1f}" width="20" height="20" rx="4" fill="#1F3A5F" stroke="#fff" stroke-width="2"/>'
                     f'<text x="{x:.1f}" y="{y+4.5:.1f}" text-anchor="middle" font-size="12" fill="#fff">{"✈" if p.get("type") == "机场" else "车"}</text>')
        else:
            o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="9" fill="{TIER[p.get("tier", "none")][0]}" stroke="#fff" stroke-width="3"/>')
    inside = [h for h in hubs if 8 < X(h["lat"], h["lon"]) < W - 8 and 8 < Y(h["lat"], h["lon"]) < H - 8]

    order = ["hang", "top", "good", "npc", "none"]
    def prio(job):
        kind, o_ = job
        if kind == "area":
            return 0 if o_[0].get("selected") else 1 if o_[0].get("recommend") else 4
        if o_.get("type") in TRANSPORT:
            return 1
        return {"hang": 2, "top": 3}.get(o_.get("tier", "none"), 5 + order.index(o_.get("tier", "none")))
    for kind, o_ in sorted([("area", g) for g in area_geo] + [("place", p) for p in places + inside], key=prio):
        if kind == "area":
            a, x, y, r, col = o_
            label = (f"住{a['nights']}：" if a.get("selected") and a.get("nights") else "住：" if a.get("selected")
                     else "推荐：" if a.get("recommend") else "备选：") + a["name"]
            fs, wt, fill, sw = 15, 700, col, 4
            w = _textw(label, fs)
            cands = [[x - w / 2, y - r - 6 - fs, x + w / 2, y - r - 2], [x - w / 2, y + r + 4, x + w / 2, y + r + 6 + fs],
                     [x + r + 6, y - fs / 2 - 2, x + r + 6 + w, y + fs / 2 + 2], [x - r - 6 - w, y - fs / 2 - 2, x - r - 6, y + fs / 2 + 2]]
            ok = [c for c in cands if fits(c)]
            if not ok and not (a.get("selected") or a.get("recommend")):
                continue
            r_ = (ok or cands)[0]
        else:
            x, y = X(o_["lat"], o_["lon"]), Y(o_["lat"], o_["lon"])
            label, fs, wt, fill, sw = o_["name"].split(" ")[0] if o_.get("type") in TRANSPORT else o_["name"], 14, 600, "#16302E", 4
            w = _textw(label, fs)
            cands = [[x + 14, y - fs / 2 - 1, x + 14 + w, y + fs / 2 + 3], [x - 14 - w, y - fs / 2 - 1, x - 14, y + fs / 2 + 3],
                     [x - w / 2, y - 15 - fs, x + w / 2, y - 12], [x - w / 2, y + 13, x + w / 2, y + 16 + fs]]
            ok = [c for c in cands if fits(c)]
            if not ok:
                continue
            r_ = ok[0]
        placed.append(r_)
        o.append(f'<text x="{(r_[0]+r_[2])/2:.1f}" y="{r_[3]-3:.1f}" text-anchor="middle" font-size="{fs}" font-weight="{wt}" '
                 f'fill="{fill}" stroke="#fff" stroke-width="{sw}" paint-order="stroke">{_esc(label)}</text>')

    # 画面外：机场车站、远处一日游，贴到方向所在的角
    corner = {}
    ref = [a for a in areas if a.get("selected") or a.get("recommend")] or areas or [{"lat": cy, "lon": cx / k}]
    for p in [h for h in hubs if h not in inside] + far:
        hx, hy = X(p["lat"], p["lon"]), Y(p["lat"], p["lon"])
        a = min(ref, key=lambda a: (a["lat"] - p["lat"]) ** 2 + (a["lon"] - p["lon"]) ** 2)
        d = math.hypot((a["lat"] - p["lat"]) * 111, (a["lon"] - p["lon"]) * 111 * k)
        right, top = hx > W / 2, hy < H / 2
        arrow = "↗" if right and top else "↘" if right else "↖" if top else "↙"
        corner[(right, top)] = corner.get((right, top), -1) + 1
        yy = (24 + (200 if not right else 0) + 40 * corner[(right, top)]) if top else (H - 30 - 40 * corner[(right, top)])
        text = ("✈ " if p.get("type") == "机场" else "") + p["name"].split(" ")[0] + f" {arrow} 约 {d:.0f} km"
        fill = "#46555C" if p.get("type") in TRANSPORT else TIER[p.get("tier", "none")][0]
        w = _textw(text, 15) + 24
        x0 = W - 16 - w if right else 16
        o.append(f'<rect x="{x0:.0f}" y="{yy-14}" width="{w:.0f}" height="30" rx="15" fill="{fill}"/>'
                 f'<text x="{x0+w/2:.0f}" y="{yy+6}" text-anchor="middle" font-size="15" font-weight="600" fill="#fff">{_esc(text)}</text>')

    used = [t for t in order if any(p.get("tier", "none") == t for p in places)]
    items = [(TIER[t][0], "c", TIER[t][1]) for t in used]
    if hubs:
        items.append(("#1F3A5F", "s", "机场 / 车站"))
    if any(a.get("selected") for a in areas):
        items.append((SEL, "solid", "已选住宿区"))
    if any(a.get("recommend") for a in areas):
        items.append((SEL, "dash", "推荐住宿区"))
    if any(not a.get("selected") and not a.get("recommend") for a in areas):
        items.append((ALT, "dash", "备选住宿区"))
    o.append(f'<rect x="10" y="10" width="140" height="{16 + 22 * len(items)}" rx="8" fill="#fff" fill-opacity="0.94" stroke="#D5DEDB"/>')
    for i, (col, kind, name) in enumerate(items):
        y = 30 + 22 * i
        if kind == "c":
            o.append(f'<circle cx="26" cy="{y}" r="6" fill="{col}"/>')
        elif kind == "s":
            o.append(f'<rect x="20" y="{y-6}" width="12" height="12" rx="2" fill="{col}"/>')
        else:
            d = "" if kind == "solid" else ' stroke-dasharray="4 3"'
            o.append(f'<circle cx="26" cy="{y}" r="6" fill="{col}" fill-opacity="0.15" stroke="{col}" stroke-width="2"{d}/>')
        o.append(f'<text x="40" y="{y+4.5}" font-size="13" fill="#16302E">{_esc(name)}</text>')
    o.append(f'<text x="{W-8}" y="{H-8}" text-anchor="end" font-size="11" fill="#5B6E6B" stroke="#fff" stroke-width="3" '
             f'paint-order="stroke">© OpenStreetMap contributors</text></svg>')
    return "\n".join(o)
