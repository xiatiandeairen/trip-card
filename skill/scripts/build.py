#!/usr/bin/env python3
"""trip-card 生成脚本：校验 trip.json → 算完整度清单 → 出地图 → 截取 Natural Earth 底图 → 注入模板 → trip.html。

用法: build.py <行程目录或 trip.json> [--out 输出文件] [--stage 发布目录] [--no-maps]
  校验失败时打印出错字段路径、退出码 1，不写任何文件。
  地图写到行程目录的 maps/：route.svg（全程路线）、city-<城市>.svg（决策版）、share-<城市>.svg/.png（分享版）。
  --stage：把 trip.html、geo.json、maps/ 复制到发布目录（Artifact 工具只能读工作目录和 scratchpad）。
  底图和地图数据首次使用时下载到 $XDG_CACHE_HOME/trip-card/（默认 ~/.cache/trip-card/），之后只读缓存。
只用 Python 标准库；分享版 PNG 需要本机装有 Chrome，没有时只出 SVG。
"""
import json, sys, os, argparse, shutil, subprocess, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "assets" / "template.html"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")) / "trip-card"
NE_BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
NE_FILES = {"land": "ne_10m_land", "countries": "ne_50m_admin_0_countries", "rivers": "ne_10m_rivers_lake_centerlines"}
INLINE_LIMIT = 100_000  # 超过就拆成 geo.json，随网页一起发布

TIERS = {"hang", "top", "good", "npc", "la", "none"}
# 阶段：选目的地 → 出行门槛 → 定窗口（假期和国际机票）→ 线路速览 → 骨架（顺序、晚数、城市间交通）→ 逐城（city，带 city 字段）→ 住宿 → 预算 → 最终
STAGES = {"pick", "gate", "window", "route", "skeleton", "city", "stays", "budget", "final"}
PLACE_DECISIONS = {"keep": "留", "cut": "删", "tbd": "待定"}
TRANSPORT_KINDS = {"international", "intercity", "local", "excursion"}
PRICE_GRADES = {"official", "platform", "listing"}       # 官方实价 / 平台实价 / 挂单起价或估计
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# 开工信息：缺了就进完整度清单，不挡生成（⓪ 阶段目的地还没定）
INTAKE = {"dates": "日期", "travelers": "人数", "origin": "出发地", "budget_tier": "预算档",
          "passport": "证件和居留身份", "return_by": "最晚哪天几点回到、次日是否上班",
          "style": "旅行风格（度假还是打卡、要不要海边或水上活动、体力强度）"}
TODO_KINDS = {"订票", "出发前"}
UNPRICED = ("待查", "")
SOURCE_STATUS = {"ok", "未读到"}


class Invalid(Exception):
    pass


def need(cond, path, msg):
    if not cond:
        raise Invalid(f"{path}: {msg}")


def check_sources(lst, path):
    need(isinstance(lst, list), path, "应为列表")
    for i, s in enumerate(lst):
        p = f"{path}[{i}]"
        need(isinstance(s, dict), p, "应为对象")
        need(s.get("platform"), p + ".platform", "缺少平台")
        st = s.get("status", "ok")
        need(st in SOURCE_STATUS, p + ".status", f"只能是 {sorted(SOURCE_STATUS)}，实际是 {st!r}")


def check_coord(obj, path, required):
    has = "lat" in obj or "lon" in obj
    if not has:
        need(not required, path, "缺少 lat/lon")
        return False
    lat, lon = obj.get("lat"), obj.get("lon")
    need(isinstance(lat, (int, float)) and -90 <= lat <= 90, path + ".lat", f"纬度应在 -90～90，实际是 {lat!r}")
    need(isinstance(lon, (int, float)) and -180 <= lon <= 180, path + ".lon", f"经度应在 -180～180，实际是 {lon!r}")
    return True


def validate(t):
    """返回警告列表；有错误时抛 Invalid（带字段路径）。"""
    warns = []
    need(isinstance(t, dict), "trip.json", "顶层应为对象")
    need(t.get("schema") == 2, "schema", f"只支持版本 2，实际是 {t.get('schema')!r}")
    trip = t.get("trip")
    need(isinstance(trip, dict) and trip.get("name"), "trip.name", "缺少行程名称")

    cities = t.get("cities", [])
    city_ids = set()
    for i, c in enumerate(cities):
        p = f"cities[{i}]"
        need(c.get("id") and c["id"] not in city_ids, p + ".id", f"缺少或重复：{c.get('id')!r}")
        city_ids.add(c["id"])
        need(c.get("name"), p + ".name", "缺少名称")
        need(c.get("tier", "none") in TIERS, p + ".tier", f"只能是 {sorted(TIERS)}")
        check_coord(c, p, False)
        if c.get("order") is not None:
            need(isinstance(c["order"], int), p + ".order", "应为整数（第几站）")
        for j, a in enumerate(c.get("areas", [])):
            check_coord(a, f"{p}.areas[{j}]", True)
        check_sources(c.get("sources", []), p + ".sources")

    place_ids = set()
    for i, pl in enumerate(t.get("places", [])):
        p = f"places[{i}]"
        need(pl.get("id") and pl["id"] not in place_ids, p + ".id", f"缺少或重复：{pl.get('id')!r}")
        place_ids.add(pl["id"])
        need(pl.get("name"), p + ".name", "缺少名称")
        need(pl.get("tier", "none") in TIERS, p + ".tier", f"只能是 {sorted(TIERS)}，实际是 {pl.get('tier')!r}")
        if pl.get("city") is not None:
            need(pl["city"] in city_ids, p + ".city", f"{pl['city']!r} 不存在于 cities")
        if pl.get("decision") is not None:
            need(pl["decision"] in PLACE_DECISIONS, p + ".decision", f"只能是 {sorted(PLACE_DECISIONS)}")
        if not check_coord(pl, p, False) and pl.get("type") != "体验":
            warns.append(f"{p} ({pl['name']}) 缺坐标，将列入“不在地图上”")
        check_sources(pl.get("sources", []), p + ".sources")

    for key in ("transport", "stays"):
        ids = set()
        for i, x in enumerate(t.get(key, [])):
            p = f"{key}[{i}]"
            need(x.get("id") and x["id"] not in ids, p + ".id", f"缺少或重复：{x.get('id')!r}")
            ids.add(x["id"])
            if x.get("city") is not None:
                need(x["city"] in city_ids, p + ".city", f"{x['city']!r} 不存在于 cities")
            if key == "transport":
                k = x.get("kind")
                need(k in TRANSPORT_KINDS, p + ".kind", f"只能是 {sorted(TRANSPORT_KINDS)}，实际是 {k!r}")
                if k == "intercity":
                    for f in ("from_city", "to_city"):
                        need(x.get(f) in city_ids, f"{p}.{f}", f"{x.get(f)!r} 不存在于 cities")
                if k in ("local", "excursion"):
                    need(x.get("city") in city_ids, p + ".city", "local 和 excursion 要写所属城市")
                if k == "excursion":
                    need(x.get("place") in place_ids, p + ".place", f"{x.get('place')!r} 不存在于 places")
                for j, v in enumerate(x.get("via", [])):
                    need(v in place_ids, f"{p}.via[{j}]", f"{v!r} 不存在于 places")
                if x.get("price_grade") is not None:
                    need(x["price_grade"] in PRICE_GRADES, p + ".price_grade", f"只能是 {sorted(PRICE_GRADES)}")
            check_sources(x.get("sources", []), p + ".sources")

    for i, d in enumerate(t.get("days", [])):
        p = f"days[{i}]"
        need(isinstance(d.get("n"), int), p + ".n", "缺少天序号")
        if d.get("city") is not None:
            need(d["city"] in city_ids, p + ".city", f"{d['city']!r} 不存在于 cities")
        for j, s in enumerate(d.get("stops", [])):
            sp = f"{p}.stops[{j}]"
            need(s.get("place") in place_ids, sp + ".place", f"{s.get('place')!r} 不存在于 places")
        st = d.get("stay")
        if isinstance(st, str) and st.startswith("@"):
            need(st[1:] in city_ids, p + ".stay", f"{st!r} 引用的城市不存在于 cities")
        elif st is not None:
            need(isinstance(st, str), p + ".stay", "应为 stays 的 id、\"@城市id\" 或文字")

    pick = t.get("pick")
    if pick is not None:
        need(isinstance(pick, dict), "pick", "应为对象")
        ids = set()
        for i, c in enumerate(pick.get("candidates", [])):
            p = f"pick.candidates[{i}]"
            need(c.get("id") and c["id"] not in ids, p + ".id", f"缺少或重复：{c.get('id')!r}")
            ids.add(c["id"])
            need(c.get("name"), p + ".name", "缺少名称")
            check_coord(c, p, False)
            check_sources(c.get("sources", []), p + ".sources")

    for i, td in enumerate(t.get("todo", [])):
        p = f"todo[{i}]"
        need(td.get("item"), p + ".item", "缺少事项")
        need(td.get("kind") in TODO_KINDS, p + ".kind", f"只能是 {sorted(TODO_KINDS)}，实际是 {td.get('kind')!r}")
        ref = td.get("ref")
        if ref is not None:
            refs = {x.get("id") for k in ("transport", "stays") for x in t.get(k, [])}
            need(ref in refs, p + ".ref", f"{ref!r} 不存在于 transport 或 stays")

    for i, dc in enumerate(t.get("decisions", [])):
        p = f"decisions[{i}]"
        need(dc.get("stage") in STAGES, p + ".stage", f"只能是 {sorted(STAGES)}，实际是 {dc.get('stage')!r}")
        if dc["stage"] == "city":
            need(dc.get("city") in city_ids, p + ".city", "逐城阶段的决定要写所属城市")
        need(dc.get("question"), p + ".question", "缺少问题")
    return warns


def _hm(s):
    """取字符串里第一个 HH:MM，换成分钟；没有时返回 None。"""
    import re
    m = re.search(r"(\d{1,2}):(\d{2})", str(s or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def conflicts(t):
    """数据前后矛盾：选中的城市间交通 vs 当天日程。返回提示文字列表。"""
    out = []
    P = {p["id"]: p for p in t.get("places", [])}
    for x in t.get("transport", []):
        if not (x.get("selected") and x.get("kind") in ("intercity", "excursion")):
            continue
        day = next((d for d in t.get("days", []) if d.get("date") and d["date"] == x.get("date")), None)
        if not day:
            continue
        here = x.get("from_city") or x.get("city")
        dep = _hm(x.get("depart"))
        stops = [s for s in day.get("stops", []) if P.get(s["place"], {}).get("city") == here
                 and P.get(s["place"], {}).get("type") not in ("机场", "车站") and s["place"] not in x.get("via", [])
                 and s["place"] != x.get("place")]
        last = max((m for m in (_hm(s.get("time")) for s in stops) if m is not None), default=None)
        if x.get("kind") == "intercity" and dep is not None and last is not None and dep < last:   # 一日游当天会回来，不比
            out.append(f"{x.get('date')} {x.get('from')} → {x.get('to')} 写 {x.get('depart')} 出发，早于当天日程里 {here} 最后一站的时间")
        names = {s["place"] for s in day.get("stops", [])}
        for v in x.get("via", []):
            if v not in names:
                out.append(f"{x.get('date')} {x.get('from')} → {x.get('to')} 途经 {P[v]['name']}，当天日程里没有这一站")
    return out


def gaps(t):
    """完整度清单：计划要照着订、照着走，还差哪些。返回 [{kind, text}]，页面顶部和最终卡片都显示。"""
    out = []
    add = lambda kind, text: out.append({"kind": kind, "text": text})
    trip = t.get("trip", {})
    for k, label in INTAKE.items():
        if not trip.get(k):
            add("开工信息", f"缺{label}")
    cname = {c["id"]: c["name"].split(" ")[0] for c in t.get("cities", [])}
    for d in t.get("decisions", []):
        if d.get("choice") is None:
            add("待定", (f"{cname[d['city']]}：" if d.get("city") in cname else "") + d.get("question", ""))
    for x in t.get("transport", []):
        if x.get("selected") and str(x.get("price", "")).strip() in UNPRICED:
            add("待查价", f"{x.get('from')} → {x.get('to')}" + (f"（{x['date']}）" if x.get("date") else ""))
    chosen = {s.get("city") for s in t.get("stays", []) if s.get("selected")}
    planned = {d.get("city") for d in t.get("days", []) if d.get("stops") and not d.get("tbd")}
    for c in sorted((c for c in t.get("cities", []) if c.get("order") is not None), key=lambda c: c["order"]):
        if c["id"] not in planned:
            add("未排日程", c.get("name", c["id"]))
        if c["id"] not in chosen:
            add("未定住宿", c.get("name", c["id"]))
    for p in t.get("places", []):
        if p.get("decision") == "tbd":
            add("待定景点", p["name"] + (f"（{p['decision_reason']}）" if p.get("decision_reason") else ""))
    for c in conflicts(t) + t.get("_warn", []):
        add("数据矛盾", c)
    for td in t.get("todo", []):
        if not td.get("done"):
            add(td["kind"], td["item"] + (f"（截止 {td['deadline']}）" if td.get("deadline") else ""))
    miss = set()
    def scan(o):
        if isinstance(o, dict):
            for s in o.get("sources", []) if isinstance(o.get("sources"), list) else []:
                if isinstance(s, dict) and s.get("status") == "未读到":
                    miss.add(s.get("platform"))
            for v in o.values():
                if isinstance(v, (list, dict)): scan(v)
        elif isinstance(o, list):
            for v in o: scan(v)
    scan(t)
    for m in sorted(x for x in miss if x):
        add("未读到", m)
    return out


# ---------- 底图 ----------
def ne_load(name):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{NE_FILES[name]}.geojson"
    if f.exists():
        return json.loads(f.read_text()), "cache"
    url = NE_BASE + NE_FILES[name] + ".geojson"
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    f.write_bytes(data)
    return json.loads(data), "download"


def clip_ring(ring, b):
    x0, y0, x1, y1 = b
    def step(pts, inside, inter):
        out = []
        for i in range(len(pts)):
            p, q = pts[i - 1], pts[i]
            if inside(q):
                if not inside(p):
                    out.append(inter(p, q))
                out.append(q)
            elif inside(p):
                out.append(inter(p, q))
        return out
    def ix(p, q, x):
        t = (x - p[0]) / (q[0] - p[0]); return [x, p[1] + t * (q[1] - p[1])]
    def iy(p, q, y):
        t = (y - p[1]) / (q[1] - p[1]); return [p[0] + t * (q[0] - p[0]), y]
    pts = ring
    for inside, inter in ((lambda p: p[0] >= x0, lambda p, q: ix(p, q, x0)),
                          (lambda p: p[0] <= x1, lambda p, q: ix(p, q, x1)),
                          (lambda p: p[1] >= y0, lambda p, q: iy(p, q, y0)),
                          (lambda p: p[1] <= y1, lambda p, q: iy(p, q, y1))):
        if not pts:
            break
        pts = step(pts, inside, inter)
    return pts


def clip_line(line, b):
    x0, y0, x1, y1 = b
    segs, cur = [], []
    for p in line:
        if x0 <= p[0] <= x1 and y0 <= p[1] <= y1:
            cur.append(p)
        else:
            if len(cur) > 1:
                segs.append(cur)
            cur = []
    if len(cur) > 1:
        segs.append(cur)
    return segs


def r3(pts):
    return [[round(x, 3), round(y, 3)] for x, y in pts]


def geometry(b):
    out, mode = {"land": [], "borders": [], "rivers": []}, set()
    for name in ("land", "countries", "rivers"):
        data, how = ne_load(name)
        mode.add(how)
        for f in data["features"]:
            g = f.get("geometry")
            if not g:
                continue
            t, cs = g["type"], g["coordinates"]
            if t == "Polygon":
                cs, t = [cs], "MultiPolygon"
            if t == "LineString":
                cs, t = [cs], "MultiLineString"
            if t == "MultiPolygon":
                for poly in cs:
                    if name == "land":
                        r = clip_ring(poly[0], b)
                        if len(r) > 2:
                            out["land"].append(r3(r))
                    else:  # 国界画轮廓线
                        for s in clip_line(poly[0], b):
                            out["borders"].append(r3(s))
            else:
                for line in cs:
                    for s in clip_line(line, b):
                        out["rivers"].append(r3(s))
    return out, mode


def bbox_of(t):
    pts = [(p["lon"], p["lat"]) for p in t.get("places", []) if "lat" in p]
    pts += [(c["lon"], c["lat"]) for c in t.get("cities", []) if "lat" in c]
    if not pts:  # 还在 ⓪：底图按候选地截取；目的地定了以后只按目的地截取
        pts = [(c["lon"], c["lat"]) for c in (t.get("pick") or {}).get("candidates", []) if "lat" in c]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    pad = max(1.0, 0.15 * max(max(xs) - min(xs), max(ys) - min(ys)))
    return [min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad]


def make_maps(t, outdir):
    """出全程路线图、每个城市的决策版和分享版地图，返回 {route, city:{id:路径}, share:{id:路径}}（相对 outdir）。"""
    sys.path.insert(0, str(HERE))
    import citymap, routemap, sharemap
    d = outdir / "maps"
    d.mkdir(exist_ok=True)
    res = {"route": None, "city": {}, "share": {}, "png": {}}
    def put(name, svg):
        (d / name).write_text(svg)
        return f"maps/{name}"
    svg = routemap.render(t, CACHE)
    if svg:
        res["route"] = put("route.svg", svg)
    for c in sorted((c for c in t.get("cities", []) if c.get("order") is not None), key=lambda c: c["order"]):
        svg = citymap.render(t, c["id"], CACHE)
        if svg:
            res["city"][c["id"]] = put(f"city-{c['id']}.svg", svg)
        svg = sharemap.render(t, c["id"], CACHE)
        if svg:
            res["share"][c["id"]] = put(f"share-{c['id']}.svg", svg)
            if os.path.exists(CHROME):              # 分享版转 PNG：发社媒要图片，不要 SVG
                html = d / f".share-{c['id']}.html"
                html.write_text(f'<meta charset="utf-8"><body style="margin:0"><img src="share-{c["id"]}.svg" width="1080">')
                png = d / f"share-{c['id']}.png"
                subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1080,1440",
                                f"--screenshot={png}", html.as_uri()], capture_output=True, timeout=120)
                html.unlink()
                if png.exists():
                    res["png"][c["id"]] = f"maps/share-{c['id']}.png"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--out")
    ap.add_argument("--stage", help="把生成物复制到这个目录，供发布")
    ap.add_argument("--no-maps", action="store_true", help="跳过城市地图（离线或只改文字时）")
    a = ap.parse_args()
    src = Path(a.src)
    tj = src / "trip.json" if src.is_dir() else src
    try:
        trip = json.loads(tj.read_text())
    except json.JSONDecodeError as e:
        print(f"trip.json: JSON 格式错误，第 {e.lineno} 行第 {e.colno} 列：{e.msg}", file=sys.stderr)
        return 1
    try:
        warns = validate(trip)
    except Invalid as e:
        print(f"trip.json 校验失败 → {e}", file=sys.stderr)
        return 1
    for w in warns:
        print("警告：" + w)

    b = bbox_of(trip)
    geo, mode = (geometry(b) if b else ({"land": [], "borders": [], "rivers": []}, {"none"}))
    payload = {"bbox": b, **geo}
    geo_s = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    out = Path(a.out) if a.out else tj.parent / "trip.html"
    maps = {"route": None, "city": {}, "share": {}, "png": {}}
    if not a.no_maps:
        try:
            maps = make_maps(trip, out.parent.resolve())
            import citymap
            trip["_warn"] = list(citymap.WARN)
        except Exception as e:                      # 地图下载失败不挡生成；页面只是少图
            print(f"警告：地图没生成（{e}），可稍后重跑；用 --no-maps 跳过")
    md = out.parent / "maps"
    if md.exists():                                 # --no-maps 或部分失败：沿用上次生成的图
        maps["route"] = maps["route"] or ("maps/route.svg" if (md / "route.svg").exists() else None)
        for f in sorted(md.glob("*.*")):
            for pre, key in (("city-", "city"), ("share-", "share" if f.suffix == ".svg" else "png")):
                if f.name.startswith(pre) and f.suffix in (".svg", ".png"):
                    maps[key].setdefault(f.stem[len(pre):], f"maps/{f.name}")
    tpl = TEMPLATE.read_text()
    gs = gaps(trip)
    trip_s = json.dumps({**trip, "_gaps": gs, "_maps": maps}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    if len(geo_s) > INLINE_LIMIT:
        (out.parent / "geo.json").write_text(geo_s)
        geo_inline = "null"
        print(f"底图 {len(geo_s)//1000}KB 超过 100KB，已写 geo.json，发布时要一起带上")
    else:
        geo_inline = geo_s
    name = trip["trip"]["name"].replace("&", "&amp;").replace("<", "&lt;")
    html = (tpl.replace("<title>行程卡片</title>", f"<title>{name}</title>", 1)
               .replace("/*__TRIP__*/null", trip_s).replace("/*__GEO__*/null", geo_inline))
    out.write_text(html)
    print(f"已生成 {out}（底图 {len(geo_s)//1000}KB，来源：{'/'.join(sorted(mode))}）")
    files = [m for m in [maps["route"], *maps["city"].values(), *maps["share"].values(), *maps["png"].values()] if m]
    if files:
        print("地图：" + "、".join(files))
    if a.stage:
        st = Path(a.stage)
        st.mkdir(parents=True, exist_ok=True)
        shutil.copy(out, st / "trip.html")
        if (out.parent / "geo.json").exists() and geo_inline == "null":
            shutil.copy(out.parent / "geo.json", st / "geo.json")
        if (out.parent / "maps").exists():
            shutil.copytree(out.parent / "maps", st / "maps", dirs_exist_ok=True)
        pub = ["geo.json"] * (geo_inline == "null") + [f for f in files if f.endswith(".svg")]   # PNG 在对话里发，页面里不能下载
        print(f"已复制到 {st}；发布时 files 带上：{', '.join(pub) or '无'}")
    if gs:
        print(f"完整度：还差 {len(gs)} 项")
        for g in gs:
            print(f"  - [{g['kind']}] {g['text']}")
    else:
        print("完整度：已清零")
    return 0


if __name__ == "__main__":
    sys.exit(main())
