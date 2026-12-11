#!/usr/bin/env python3
"""trip-card 生成脚本：读档案和 trip.json → 校验 → 推算（钱、截止、计数、完整度）→ 出地图 → 写生成物 → 数据仓库自动提交。

用法: build.py [行程目录] [--stage 目录] [--atlas] [--sheets [天序号,...]] [--social] [--no-maps] [--no-commit] [--now ISO时间]
  不给行程目录时用 $XDG_STATE_HOME/trip-card/current 记着的当前行程；给了就把它记成当前行程。
  校验失败时打印出错字段路径、退出码 1，不写任何文件。
  生成物写到 $XDG_CACHE_HOME/trip-card/out/<行程目录名>/：board.html（行程黑板）、board-data.json、maps/、shots/（打码后的订单截图）；
  --sheets 时加 sheets/（每日实用图），--social 时 maps/ 里加 share-<城市>.png（社媒图），
  --atlas 时加 atlas/（目的地图册：index.html + img/，照片经 media.py 下载，读 pick 里的候选地和景点）。
  --stage 目录：把 board.html（和 atlas/）复制过去，供 Artifact 工具发布（它只读工作目录和 scratchpad）。
  $XDG_DATA_HOME/trip-card/ 是一个 git 仓库，所有行程共用（没有就初始化，各行程的 docs/ 不入库）；每次成功生成后提交这趟行程，有远端就推送。
实用图和社媒图 PNG 需要本机装有 Chrome；订单截图打码和实用图裁边需要 Pillow。
"""
import json, sys, os, re, argparse, subprocess, shutil, urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from paths import CACHE, data_dir, profile_path, state_dir  # noqa: E402

BOARD = HERE.parent / "assets" / "board.html"
ATLAS = HERE.parent / "assets" / "atlas.html"
PLACE_KEEP = ("id", "name", "name_en", "city", "type")   # 黑板只用到这些，其余字段不进页面
SCHEMA = 3
TIERS = {"hang", "top", "good", "npc", "la", "none"}
PLACE_DECISIONS = {"keep", "cut", "tbd"}
TRANSPORT_KINDS = {"international", "intercity", "local", "excursion"}
PRICE_GRADES = {"official", "platform", "listing"}       # 官方实价 / 平台实价 / 挂单起价或估计
ISSUE_STATUS = {"open": "待定", "decided": "已定", "superseded": "已被取代"}
OPTION_VERDICTS = {"chosen", "backup", "cut", "open"}
BOOKING_STATUS = {"booked": "已订", "todo": "待订", "local": "当地订", "site": "现场买", "day": "当天定"}
BOOKING_KINDS = {"flight", "stay", "tour", "car", "bus", "train", "ticket", "table", "other"}
PAY_METHODS = {"paid": "已付", "auto": "待扣", "venue": "到店付", "points": "积分", "none": "免费"}
TICKET_STATUS = {"booked", "included", "site", "free", "todo"}
PROFILE_FIELDS = {"home": "常用出发地", "currency": "本币", "passport": "护照国籍和居留", "stay_rule": "住宿原则", "style": "默认旅行风格"}
TRIP_FIELDS = {"start": "出发日期", "end": "回到日期", "travelers": "人数", "return_by": "最晚哪天几点回到"}
STALE = timedelta(hours=48)
SOURCE_STATUS = {"ok", "未读到"}
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class Invalid(Exception):
    pass


def need(cond, path, msg):
    if not cond:
        raise Invalid(f"{path}: {msg}")


def ts(s, path):
    """带时区的 ISO 时间；截止和扣款时间都要写时区，否则倒计时会差几个小时。"""
    need(isinstance(s, str), path, "应为 ISO 时间字符串，如 2026-11-27T04:00+02:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        raise Invalid(f"{path}: 不是 ISO 时间：{s!r}")
    need(d.tzinfo is not None, path, f"要带时区，如 {s}+02:00")
    return d


def check_sources(lst, path):
    need(isinstance(lst, list), path, "应为列表")
    for i, s in enumerate(lst):
        p = f"{path}[{i}]"
        need(isinstance(s, dict) and s.get("platform"), p + ".platform", "缺少平台")
        need(s.get("status", "ok") in SOURCE_STATUS, p + ".status", f"只能是 {sorted(SOURCE_STATUS)}")


def check_coord(obj, path, required):
    if "lat" not in obj and "lon" not in obj:
        need(not required, path, "缺少 lat/lon")
        return False
    lat, lon = obj.get("lat"), obj.get("lon")
    need(isinstance(lat, (int, float)) and -90 <= lat <= 90, path + ".lat", f"纬度应在 -90～90，实际是 {lat!r}")
    need(isinstance(lon, (int, float)) and -180 <= lon <= 180, path + ".lon", f"经度应在 -180～180，实际是 {lon!r}")
    return True


def check_money(m, path, fx):
    need(isinstance(m, dict), path, "应为 {amount 或 lo/hi, currency}")
    need(m.get("currency") in fx, path + ".currency", f"{m.get('currency')!r} 不在 trip.fx.rates 里")
    has = isinstance(m.get("amount"), (int, float)) or isinstance(m.get("lo"), (int, float))
    need(has, path, "缺少 amount，或区间 lo/hi")


def ids_of(lst, path):
    seen = set()
    for i, x in enumerate(lst):
        need(isinstance(x, dict) and x.get("id") and x["id"] not in seen, f"{path}[{i}].id", f"缺少或重复：{x.get('id')!r}")
        seen.add(x["id"])
    return seen


def validate(t):
    """返回警告列表；有错误时抛 Invalid（带字段路径）。"""
    warns = []
    need(isinstance(t, dict), "trip.json", "顶层应为对象")
    need(t.get("schema") == SCHEMA, "schema", f"只支持版本 {SCHEMA}，实际是 {t.get('schema')!r}")
    trip = t.get("trip")
    need(isinstance(trip, dict) and trip.get("name"), "trip.name", "缺少行程名称")
    fx = (trip.get("fx") or {}).get("rates") or {}
    need(isinstance(fx, dict) and fx, "trip.fx.rates", "缺少汇率表：{币种: 每 1 单位本币换多少}")

    city_ids = ids_of(t.get("cities", []), "cities")
    for i, c in enumerate(t.get("cities", [])):
        p = f"cities[{i}]"
        need(c.get("name"), p + ".name", "缺少名称")
        need(c.get("tier", "none") in TIERS, p + ".tier", f"只能是 {sorted(TIERS)}")
        check_coord(c, p, False)
        for j, a in enumerate(c.get("areas", [])):
            check_coord(a, f"{p}.areas[{j}]", True)
        check_sources(c.get("sources", []), p + ".sources")

    place_ids = ids_of(t.get("places", []), "places")
    for i, pl in enumerate(t.get("places", [])):
        p = f"places[{i}]"
        need(pl.get("name"), p + ".name", "缺少名称")
        need(pl.get("tier", "none") in TIERS, p + ".tier", f"只能是 {sorted(TIERS)}，实际是 {pl.get('tier')!r}")
        if pl.get("city") is not None:
            need(pl["city"] in city_ids, p + ".city", f"{pl['city']!r} 不存在于 cities")
        if pl.get("decision") is not None:
            need(pl["decision"] in PLACE_DECISIONS, p + ".decision", f"只能是 {sorted(PLACE_DECISIONS)}")
        if not check_coord(pl, p, False) and pl.get("type") != "体验":
            warns.append(f"{p} ({pl['name']}) 缺坐标，地图上不画")
        check_sources(pl.get("sources", []), p + ".sources")

    tr_ids = ids_of(t.get("transport", []), "transport")
    for i, x in enumerate(t.get("transport", [])):
        p = f"transport[{i}]"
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
        if x.get("checked"):
            ts(x["checked"], p + ".checked")
        check_sources(x.get("sources", []), p + ".sources")

    stay_ids = ids_of(t.get("stays", []), "stays")
    for i, s in enumerate(t.get("stays", [])):
        if s.get("city") is not None:
            need(s["city"] in city_ids, f"stays[{i}].city", f"{s['city']!r} 不存在于 cities")

    bk_ids = ids_of(t.get("bookings", []), "bookings")
    refs = tr_ids | stay_ids | place_ids
    for i, b in enumerate(t.get("bookings", [])):
        p = f"bookings[{i}]"
        need(b.get("name"), p + ".name", "缺少名称")
        need(b.get("kind") in BOOKING_KINDS, p + ".kind", f"只能是 {sorted(BOOKING_KINDS)}，实际是 {b.get('kind')!r}")
        st = b.get("status")
        need(st in BOOKING_STATUS, p + ".status", f"只能是 {sorted(BOOKING_STATUS)}，实际是 {st!r}")
        if b.get("ref") is not None:
            need(b["ref"] in refs, p + ".ref", f"{b['ref']!r} 不存在于 transport、stays 或 places")
        pay = b.get("pay")
        if pay is not None:
            need(pay.get("method") in PAY_METHODS, p + ".pay.method", f"只能是 {sorted(PAY_METHODS)}")
            if pay["method"] not in ("points", "none"):
                check_money(pay, p + ".pay", fx)
            if pay["method"] == "auto":
                ts(pay.get("charge_on"), p + ".pay.charge_on")
        if b.get("ref_price") is not None:
            check_money(b["ref_price"], p + ".ref_price", fx)
        if b.get("free_cancel_until"):
            ts(b["free_cancel_until"], p + ".free_cancel_until")
        if b.get("book_by"):
            ts(b["book_by"].get("at"), p + ".book_by.at")
        if b.get("action"):
            need(b["action"].get("text"), p + ".action.text", "缺少要用户做的事")
            if b["action"].get("due"):
                ts(b["action"]["due"], p + ".action.due")
        if st == "booked":
            need(b.get("cancel"), p + ".cancel", "已订的要写退改：免费取消截止、罚金或不可退")
        if st == "todo":
            need(b.get("book_by"), p + ".book_by", "待订的要写最晚订的时间和依据")
        if b.get("checked"):
            ts(b["checked"], p + ".checked")

    issue_ids = ids_of(t.get("issues", []), "issues")
    for i, s in enumerate(t.get("issues", [])):
        p = f"issues[{i}]"
        need(s.get("title"), p + ".title", "缺少标题")
        need(s.get("status") in ISSUE_STATUS, p + ".status", f"只能是 {sorted(ISSUE_STATUS)}，实际是 {s.get('status')!r}")
        if s.get("city") is not None:
            need(s["city"] in city_ids, p + ".city", f"{s['city']!r} 不存在于 cities")
        for j, o in enumerate(s.get("options", [])):
            need(o.get("name"), f"{p}.options[{j}].name", "缺少方案名")
            need(o.get("verdict", "open") in OPTION_VERDICTS, f"{p}.options[{j}].verdict", f"只能是 {sorted(OPTION_VERDICTS)}")
            if o.get("verdict") == "cut":
                need(o.get("why"), f"{p}.options[{j}].why", "划掉的方案要写原因")
        if s["status"] == "decided":
            need(s.get("conclusion"), p + ".conclusion", "已定的议题要写结论")
        if s["status"] == "superseded":
            need(s.get("superseded_by") in issue_ids, p + ".superseded_by", "已被取代的议题要指向新议题")
        for j, b in enumerate(s.get("bookings", [])):
            need(b in bk_ids, f"{p}.bookings[{j}]", f"{b!r} 不存在于 bookings")
        check_sources(s.get("sources", []), p + ".sources")

    for i, d in enumerate(t.get("days", [])):
        p = f"days[{i}]"
        need(isinstance(d.get("n"), int), p + ".n", "缺少天序号")
        need(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d.get("date", ""))), p + ".date", "应为 YYYY-MM-DD")
        if d.get("city") is not None:
            need(d["city"] in city_ids, p + ".city", f"{d['city']!r} 不存在于 cities")
        if d.get("stay") is not None:
            need(d["stay"] in bk_ids, p + ".stay", f"{d['stay']!r} 不存在于 bookings")
        for j, h in enumerate(d.get("hard", [])):
            need(isinstance(h, str) or (isinstance(h, dict) and h.get("text")), f"{p}.hard[{j}]",
                 "应为文字，或 {text, warn}（warn 为 true 时标红）")
        for j, s in enumerate(d.get("stops", [])):
            sp = f"{p}.stops[{j}]"
            need(s.get("place") in place_ids or s.get("name"), sp, "要写 place（places 的 id）或 name")
            if s.get("booking") is not None:
                need(s["booking"] in bk_ids, sp + ".booking", f"{s['booking']!r} 不存在于 bookings")
            tk = s.get("ticket")
            if tk is not None:
                need(tk.get("status") in TICKET_STATUS, sp + ".ticket.status", f"只能是 {sorted(TICKET_STATUS)}")
                if tk.get("price"):
                    check_money(tk["price"], sp + ".ticket.price", fx)
            go = s.get("go")
            if go is not None and go.get("price"):
                check_money(go["price"], sp + ".go.price", fx)

    for i, b in enumerate(t.get("bookings", [])):
        for j, sh in enumerate(b.get("shots", [])):
            sp = f"bookings[{i}].shots[{j}]"
            need(isinstance(sh, dict) and str(sh.get("file", "")).startswith("docs/"), sp + ".file", "截图原件放在行程目录的 docs/ 下")
            for k, r in enumerate(sh.get("redact", [])):
                need(isinstance(r, list) and len(r) == 4, f"{sp}.redact[{k}]", "打码框写成 [x, y, 宽, 高]（原图像素）")
    carry = t.get("carry") or {}
    for k in carry:
        need(k in ("prices", "scams", "apps", "sos", "before"), f"carry.{k}", "只能是 prices、scams、apps、sos、before")
    for gi, g in enumerate((carry.get("prices") or {}).get("groups", [])):
        for ri, r in enumerate(g.get("rows", [])):
            need(r.get("item"), f"carry.prices.groups[{gi}].rows[{ri}].item", "缺少项目名")
    for i, td in enumerate(t.get("todo", [])):
        p = f"todo[{i}]"
        need(td.get("item"), p + ".item", "缺少事项")
        if td.get("due"):
            ts(td["due"], p + ".due")
    validate_pick(t.get("pick"))
    return warns


def validate_pick(pick):
    """选目的地阶段的候选地和景点（目的地图册的数据）。"""
    if pick is None:
        return
    need(isinstance(pick, dict), "pick", "应为对象：{candidates: [...], cut: [...]}")
    ids_of(pick.get("candidates", []), "pick.candidates")
    seen = set()
    for i, c in enumerate(pick.get("candidates", [])):
        p = f"pick.candidates[{i}]"
        need(c.get("name"), p + ".name", "缺少名称")
        for j, g in enumerate(c.get("go", [])):
            need(isinstance(g, dict) and g.get("text"), f"{p}.go[{j}].text", "缺少说明")
        for j, s in enumerate(c.get("spots", [])):
            sp = f"{p}.spots[{j}]"
            need(isinstance(s, dict) and s.get("id") and s["id"] not in seen, sp + ".id", f"缺少或重复：{s.get('id')!r}")
            seen.add(s["id"])
            need(s.get("name"), sp + ".name", "缺少名称")
            ph = s.get("photo")
            if ph is not None:
                need(isinstance(ph, dict) and ph.get("file") and ph.get("license"), sp + ".photo",
                     "要写 file 和 license（照抄 media.py photos 的一行输出）")
            v = s.get("video")
            if v is not None:
                need(isinstance(v, dict) and re.match(r"https://(www\.youtube\.com/watch\?v=|youtu\.be/)", v.get("url", "")),
                     sp + ".video.url", "应为 YouTube 链接（照抄 media.py videos 的一行输出）")
    for j, x in enumerate(pick.get("cut", [])):
        need(isinstance(x, dict) and x.get("name") and x.get("why"), f"pick.cut[{j}]", "筛掉的要写 name 和 why")
    for j, sid in enumerate(pick.get("cover", [])):     # 开头拼贴墙用哪几张，最多 6 张
        need(sid in seen, f"pick.cover[{j}]", f"{sid!r} 不是 pick 里的景点 id")


# ---------- 推算 ----------
def to_base(m, rates):
    """{amount 或 lo/hi, currency} → (lo, hi) 本币。rates: 每 1 单位本币换多少该币种。"""
    r = rates[m["currency"]]
    lo = m.get("amount", m.get("lo"))
    hi = m.get("amount", m.get("hi", lo))
    return lo / r, hi / r


def money(t):
    rates = t["trip"]["fx"]["rates"]
    tot = {k: [0.0, 0.0] for k in ("paid", "auto", "venue", "unbooked")}
    parts = {k: [] for k in tot}
    points = []
    for b in t.get("bookings", []):
        pay = b.get("pay") or {}
        m = pay.get("method")
        if b["status"] == "booked" and m in ("paid", "auto", "venue"):
            lo, hi = to_base(pay, rates)
            tot[m][0] += lo; tot[m][1] += hi
            parts[m].append(b["name"])
        elif b["status"] == "booked" and m == "points":
            points.append(f"{b['name']}：{pay.get('points', '')}")
        elif b["status"] in ("todo", "local", "site", "day") and b.get("ref_price"):
            lo, hi = to_base(b["ref_price"], rates)
            tot["unbooked"][0] += lo; tot["unbooked"][1] += hi
            parts["unbooked"].append(b["name"])
    total = [sum(v[0] for v in tot.values()), sum(v[1] for v in tot.values())]
    return {"base": t["trip"]["fx"].get("base", "AED"), "total": total, **{k: {"range": v, "items": parts[k]} for k, v in tot.items()},
            "points": points}


def deadlines(t, now):
    out = []
    def add(at, text, kind, ref=None):
        d = datetime.fromisoformat(at)
        if d > now:
            out.append({"at": at, "text": text, "kind": kind, "ref": ref, "hours": round((d - now).total_seconds() / 3600, 1)})
    for b in t.get("bookings", []):
        if b["status"] == "booked" and b.get("free_cancel_until"):
            add(b["free_cancel_until"], f"{b['name']} 免费取消截止", "cancel", b["id"])
        pay = b.get("pay") or {}
        if b["status"] == "booked" and pay.get("method") == "auto":
            add(pay["charge_on"], f"{b['name']} 自动扣 {pay['currency']} {pay.get('amount', '')}", "charge", b["id"])
        if b.get("action") and b["action"].get("due") and not b["action"].get("done"):
            add(b["action"]["due"], b["action"]["text"], "action", b["id"])
        if b["status"] == "todo" and b.get("book_by"):
            add(b["book_by"]["at"], f"订 {b['name']}", "book", b["id"])
    for td in t.get("todo", []):
        if td.get("due") and not td.get("done"):
            add(td["due"], td["item"], "todo")
    return sorted(out, key=lambda x: x["at"])


def counts(t):
    B = t.get("bookings", [])
    return {"booked": sum(b["status"] == "booked" for b in B),
            "act": sum(b["status"] == "todo" for b in B) + sum(1 for b in B if b.get("action") and not b["action"].get("done"))
                   + sum(s["status"] == "open" for s in t.get("issues", []))
                   + sum(1 for s in t.get("issues", []) for o in s.get("opinions", []) if o.get("needs_user") and not o.get("resolved")),
            "local": sum(b["status"] in ("local", "site", "day") for b in B),
            "issues": len(t.get("issues", []))}


def _hm(s):
    m = re.search(r"(\d{1,2}):(\d{2})", str(s or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def conflicts(t):
    """选中的城市间交通早于当天在出发城市的最后一站；transport.via 的途经点不在当天日程里。"""
    out = []
    P = {p["id"]: p for p in t.get("places", [])}
    for x in t.get("transport", []):
        if not (x.get("selected") and x.get("kind") == "intercity"):
            continue
        day = next((d for d in t.get("days", []) if d["date"] == x.get("date")), None)
        if not day:
            continue
        here, dep = x.get("from_city"), _hm(x.get("depart"))
        last = max((m for s in day.get("stops", []) if P.get(s.get("place"), {}).get("city") == here
                    and P.get(s.get("place"), {}).get("type") not in ("机场", "车站") and s.get("place") not in x.get("via", [])
                    for m in [_hm(s.get("time"))] if m is not None), default=None)
        if dep is not None and last is not None and dep < last:
            out.append(f"{x['date']} {x.get('from')} → {x.get('to')} {x.get('depart')} 出发，早于当天在出发城市的最后一站")
        names = {s.get("place") for s in day.get("stops", [])}
        for v in x.get("via", []):
            if v not in names:
                out.append(f"{x['date']} {x.get('from')} → {x.get('to')} 途经 {P[v]['name']}，当天日程里没有这一站")
    return out


def gaps(t, profile, now):
    """完整度清单：每项要么已订，要么当地订且有备选，才算清零。返回 [{kind, text}]。"""
    out = []
    add = lambda kind, text: out.append({"kind": kind, "text": text})
    for k, label in PROFILE_FIELDS.items():
        if not profile.get(k):
            add("个人档案", f"缺{label}")
    for k, label in TRIP_FIELDS.items():
        if not t["trip"].get(k):
            add("开工信息", f"缺{label}")
    for s in t.get("issues", []):
        if s["status"] == "open":
            add("待定", s["title"])
        for o in s.get("opinions", []):
            if o.get("needs_user") and not o.get("resolved"):
                add("待你拍板", f"{s['title']}：{o.get('who', '')}的意见")
    for b in t.get("bookings", []):
        if b["status"] == "todo":
            add("待订", b["name"] + f"（最晚 {b['book_by']['at'][:16].replace('T', ' ')}）")
        if b["status"] == "local":
            miss = [lab for k, lab in (("where", "在哪订"), ("ref_price", "参考价"), ("book_by", "最晚何时"), ("fallback", "备选")) if not b.get(k)]
            if miss:
                add("当地订缺信息", f"{b['name']}：缺{'、'.join(miss)}")
        if b.get("action") and not b["action"].get("done"):
            add("要你办", b["action"]["text"])
    for x in list(t.get("transport", [])) + list(t.get("bookings", [])):
        if x.get("price_grade") == "platform" and x.get("checked") and now - datetime.fromisoformat(x["checked"]) > STALE:
            add("待复核", f"{x.get('name') or (x.get('from', '') + ' → ' + x.get('to', ''))}：平台价已超过 48 小时")
        if x.get("selected") and str(x.get("price", "")).strip() in ("", "待查"):
            add("待查价", f"{x.get('from')} → {x.get('to')}")
    for d in t.get("days", []):
        if not d.get("stops") or d.get("tbd"):
            add("未排日程", f"{d['date']}")
        if not d.get("stay") and not d.get("last"):
            add("未定住宿", f"{d['date']}")
    for c in conflicts(t) + t.get("_warn", []):
        add("数据矛盾", c)
    for td in t.get("todo", []):
        if not td.get("done"):
            add("出发前", td["item"])
    miss = set()
    def scan(o):
        if isinstance(o, dict):
            for s in o.get("sources", []) if isinstance(o.get("sources"), list) else []:
                if isinstance(s, dict) and s.get("status") == "未读到":
                    miss.add(s.get("platform"))
            for v in o.values():
                if isinstance(v, (list, dict)):
                    scan(v)
        elif isinstance(o, list):
            for v in o:
                scan(v)
    scan(t)
    for m in sorted(x for x in miss if x):
        add("未读到", m)
    return out


def issue_turns(tripdir):
    """issues/<议题>.jsonl：每行一轮 {at, who, text, files?}。返回 {议题 id: [轮次]}。"""
    out = {}
    d = tripdir / "issues"
    for f in sorted(d.glob("*.jsonl")) if d.exists() else []:
        rows = []
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError as e:
                raise Invalid(f"issues/{f.name} 第 {n} 行：JSON 格式错误（{e.msg}）")
            need(r.get("who") and r.get("text"), f"issues/{f.name} 第 {n} 行", "要有 who 和 text")
            rows.append(r)
        out[f.stem] = rows
    return out


# ---------- 地图 ----------
def make_maps(t, outdir, social=False):
    """全程路线图、每个城市的决策版和分享版地图，返回 {route, city:{id:路径}, share:{id:路径}, png:{id:路径}}（相对 outdir）。"""
    import citymap, routemap, sharemap
    d = outdir / "maps"
    d.mkdir(parents=True, exist_ok=True)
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
        svg = sharemap.render(t, c["id"], CACHE) if social else None
        if svg:
            res["share"][c["id"]] = put(f"share-{c['id']}.svg", svg)
            if os.path.exists(CHROME):
                html = d / f".share-{c['id']}.html"
                html.write_text(f'<meta charset="utf-8"><body style="margin:0"><img src="share-{c["id"]}.svg" width="1080">')
                png = d / f"share-{c['id']}.png"
                subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1080,1440",
                                f"--screenshot={png}", html.as_uri()], capture_output=True, timeout=120)
                html.unlink()
                if png.exists():
                    res["png"][c["id"]] = f"maps/share-{c['id']}.png"
    return res


def existing_maps(outdir):
    res = {"route": None, "city": {}, "share": {}, "png": {}}
    md = outdir / "maps"
    for f in sorted(md.glob("*.*")) if md.exists() else []:
        if f.name == "route.svg":
            res["route"] = "maps/route.svg"
        for pre, key in (("city-", "city"), ("share-", "share" if f.suffix == ".svg" else "png")):
            if f.name.startswith(pre) and f.suffix in (".svg", ".png"):
                res[key][f.stem[len(pre):]] = f"maps/{f.name}"
    return res


def redact_shots(trip, tripdir, outdir):
    """把 docs/ 里的订单截图按 redact 框涂黑，缩到 900 宽存成 JPEG，返回 {booking id: [{src(data URI), caption}]}。
    没装 Pillow 时不出截图（原图带 PIN，不能直接进页面）。"""
    import base64, io
    want = [(b["id"], sh) for b in trip.get("bookings", []) for sh in b.get("shots", [])]
    if not want:
        return {}
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("警告：没装 Pillow，订单截图没有打码，页面里先不放截图（pip install pillow）")
        return {}
    res, d = {}, outdir / "shots"
    d.mkdir(parents=True, exist_ok=True)
    for n, (bid, sh) in enumerate(want):
        src = tripdir / sh["file"]
        if not src.exists():
            print(f"警告：截图 {sh['file']} 不存在，跳过")
            continue
        im = Image.open(src).convert("RGB")
        dr = ImageDraw.Draw(im)
        for x, y, w, h in sh.get("redact", []):
            dr.rectangle([x, y, x + w, y + h], fill="#111111")
        if im.width > 900:
            im = im.resize((900, round(im.height * 900 / im.width)))
        im.save(d / f"{bid}-{n}.jpg", quality=80)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        res.setdefault(bid, []).append({"src": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(),
                                        "caption": sh.get("caption", "")})
    return res


def write_board(trip, derived, outdir):
    """把数据注入 board.html 模板。页面只带黑板要用的字段，地点只留名字和英文名。"""
    data = {k: trip.get(k) for k in ("trip", "issues", "bookings", "days", "todo", "carry", "publish")}
    data["places"] = [{k: p[k] for k in PLACE_KEEP if k in p} for p in trip.get("places", [])]
    data["bookings"] = [{k: v for k, v in b.items() if k != "shots"} for b in trip.get("bookings", [])]  # 只放打码后的截图
    data["_"] = {k: derived[k] for k in ("now", "money", "deadlines", "counts", "gaps", "turns", "shots")}
    s = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = BOARD.read_text().replace("/*__DATA__*/null", s, 1)
    name = trip["trip"]["name"].replace("&", "&amp;").replace("<", "&lt;")
    html = html.replace("<title>行程黑板</title>", f"<title>{name}</title>", 1)
    out = outdir / "board.html"
    out.write_text(html)
    return out


def write_atlas(trip, outdir, now):
    """目的地图册：照片下载进 atlas/img/（页面只能显示自带的图），数据注入 atlas.html。返回 (目录, 警告)。"""
    pick = trip.get("pick") or {}
    if not pick.get("candidates"):
        return None, ["pick.candidates 为空，没有可出的图册"]
    import media
    d = outdir / "atlas"
    shutil.rmtree(d, ignore_errors=True)
    (d / "img").mkdir(parents=True)
    warns, cands = [], []
    q = urllib.parse.quote
    for c in pick["candidates"]:
        spots = []
        for s in c.get("spots", []):
            s = dict(s)
            s["bili"] = "https://search.bilibili.com/all?keyword=" + q(f"{s['name']} {s.get('name_en', '')}".strip())
            s.setdefault("wiki", "https://en.wikipedia.org/wiki/Special:Search?search=" + q(s.get("name_en") or s["name"]))
            if s.get("photo"):
                try:
                    shutil.copy(media.fetch(s["photo"]["file"]), d / "img" / f"{s['id']}.jpg")
                    s["img"] = f"img/{s['id']}.jpg"
                except Exception as e:  # noqa: BLE001  下载失败不挡生成，卡片先不放图
                    warns.append(f"{s['id']} 照片没下载到（{e}）")
            else:
                warns.append(f"{s['id']}（{s['name']}）没有照片")
            spots.append(s)
        cands.append({**c, "spots": spots})
    title = pick.get("title") or f"{trip['trip']['name']} · 目的地图册"
    data = {"title": title, "date": now.date().isoformat(), "candidates": cands, "cut": pick.get("cut", []),
            "cover": pick.get("cover", [])}
    s = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = ATLAS.read_text().replace("/*__DATA__*/null", s, 1)
    html = html.replace("<title>目的地图册</title>", f"<title>{title.replace('&', '&amp;').replace('<', '&lt;')}</title>", 1)
    (d / "index.html").write_text(html)
    return d, warns


# ---------- git ----------
def commit(tripdir, now):
    """在数据目录的 git 仓库里提交这趟行程的改动，有远端就推送。没变化时不提交，返回 None；否则返回 (短哈希, 推送结果)。"""
    root = data_dir()
    try:
        rel = str(tripdir.resolve().relative_to(root.resolve()))
    except ValueError:
        print(f"警告：行程目录不在 {root} 下，没有提交")
        return None
    g = lambda *a, **k: subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, **k)
    if not (root / ".git").exists():
        g("init", "-q")
        (root / ".gitignore").write_text("trips/*/docs/\n.DS_Store\n")
    g("add", "-A", "--", rel, ".gitignore", *(["profile.json"] if (root / "profile.json").exists() else []))
    if g("diff", "--cached", "--quiet").returncode == 0:
        return None
    r = g("commit", "-q", "-m", f"chore: snapshot {tripdir.name} {now:%Y-%m-%d %H:%M}")
    if r.returncode:
        print(f"警告：数据仓库提交失败（{r.stderr.strip()}）")
        return None
    head = g("rev-parse", "--short", "HEAD").stdout.strip()
    if g("remote", "get-url", "origin").returncode:
        return head, "没有远端"
    try:
        push = "已推送" if g("push", "-q", "-u", "origin", "HEAD", timeout=60).returncode == 0 else "推送失败"
    except subprocess.TimeoutExpired:
        push = "推送超时"
    return head, push if push == "已推送" else push + "，本地提交已保留，下次 build 一起推"


def resolve_trip(arg):
    cur = state_dir() / "current"
    if arg:
        p = Path(arg).expanduser().resolve()
        tripdir = p.parent if p.name == "trip.json" else p
        cur.parent.mkdir(parents=True, exist_ok=True)
        cur.write_text(str(tripdir) + "\n")
        return tripdir
    if cur.exists():
        return Path(cur.read_text().strip())
    raise SystemExit("没有给行程目录，也没有当前行程（$XDG_STATE_HOME/trip-card/current）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("trip", nargs="?")
    ap.add_argument("--stage", help="把 board.html 复制到这个目录，供发布")
    ap.add_argument("--atlas", action="store_true", help="出目的地图册（读 pick 里的候选地和景点）")
    ap.add_argument("--sheets", nargs="?", const="all", help="收口：出每日实用图（全部，或逗号分隔的天序号）")
    ap.add_argument("--social", action="store_true", help="出社媒分享图（每个城市一张）")
    ap.add_argument("--no-maps", action="store_true", help="跳过地图（离线或只改文字时），沿用上次的图")
    ap.add_argument("--no-commit", action="store_true", help="不提交数据仓库（测试样本用）")
    ap.add_argument("--now", help="当前时间，ISO 带时区（测试用；默认取系统时间）")
    a = ap.parse_args()
    tripdir = resolve_trip(a.trip)
    now = datetime.fromisoformat(a.now) if a.now else datetime.now(timezone.utc)
    try:
        trip = json.loads((tripdir / "trip.json").read_text())
    except json.JSONDecodeError as e:
        print(f"trip.json: JSON 格式错误，第 {e.lineno} 行第 {e.colno} 列：{e.msg}", file=sys.stderr)
        return 1
    pf = profile_path()
    profile = json.loads(pf.read_text()) if pf.exists() else {}
    try:
        warns = validate(trip)
        turns = issue_turns(tripdir)
    except Invalid as e:
        print(f"校验失败 → {e}", file=sys.stderr)
        return 1
    for w in warns:
        print("警告：" + w)

    outdir = CACHE / "out" / tripdir.name
    outdir.mkdir(parents=True, exist_ok=True)
    if not a.no_maps:
        try:
            make_maps(trip, outdir, social=a.social)
            import citymap
            trip["_warn"] = list(citymap.WARN)
        except Exception as e:                      # 地图下载失败不挡生成
            print(f"警告：地图没生成（{e}），可稍后重跑；用 --no-maps 跳过")
    maps = existing_maps(outdir)
    gs = gaps(trip, profile, now)
    shots = redact_shots(trip, tripdir, outdir)
    derived = {"now": now.isoformat(timespec="minutes"), "money": money(trip), "deadlines": deadlines(trip, now),
               "counts": counts(trip), "gaps": gs, "maps": maps, "turns": turns, "shots": shots,
               "profile": {k: profile.get(k) for k in ("home", "currency")}}
    (outdir / "board-data.json").write_text(json.dumps({**trip, "_": derived}, ensure_ascii=False, indent=1))
    board = write_board(trip, derived, outdir)
    print(f"已生成 {board}（{board.stat().st_size // 1000}KB）")
    atlas = None
    if a.atlas:
        atlas, aw = write_atlas(trip, outdir, now)
        for w in aw:
            print("警告：" + w)
        if atlas:
            print(f"图册：{atlas / 'index.html'}（{len(list((atlas / 'img').glob('*.jpg')))} 张照片）")
    if a.stage:
        st = Path(a.stage).expanduser()
        st.mkdir(parents=True, exist_ok=True)
        shutil.copy(board, st / "board.html")
        print(f"已复制到 {st / 'board.html'}，发布这个文件")
        if atlas:
            shutil.rmtree(st / "atlas", ignore_errors=True)
            shutil.copytree(atlas, st / "atlas")
            print(f"图册已复制到 {st / 'atlas'}，用多文件方式发布其中的 index.html 和 img/")
    m, c = derived["money"], derived["counts"]
    print(f"计数：已订 {c['booked']} · 要处理 {c['act']} · 当地 {c['local']} · 讨论 {c['issues']}")
    print(f"钱（{m['base']}）：合计 {m['total'][0]:,.0f}–{m['total'][1]:,.0f}；已付 {m['paid']['range'][0]:,.0f}；"
          f"待扣 {m['auto']['range'][0]:,.0f}；到店付 {m['venue']['range'][0]:,.0f}；还没订 {m['unbooked']['range'][0]:,.0f}–{m['unbooked']['range'][1]:,.0f}")
    for d in derived["deadlines"][:5]:
        print(f"截止：{d['at']}（还剩 {d['hours']} 小时）{d['text']}")
    if a.sheets:
        import daysheet
        only = None if a.sheets == "all" else {int(x) for x in a.sheets.split(",")}
        for f in daysheet.render_all(trip, outdir, CACHE, only):
            print(f"实用图：{f}")
    c = None if a.no_commit else commit(tripdir, now)
    if c:
        print(f"数据仓库已提交 {c[0]}（{c[1]}）")
    if gs:
        print(f"完整度：还差 {len(gs)} 项")
        for g in gs:
            print(f"  - [{g['kind']}] {g['text']}")
    else:
        print("完整度：已清零")
    return 0


if __name__ == "__main__":
    sys.exit(main())
