#!/usr/bin/env python3
"""目的地图册的素材：找候选照片和视频，下载选中的照片。挑哪张由调用方看过缩略图后决定。

用法:
  media.py photos <维基百科条目名或搜索词> [-n 6] [--sheet 总览.jpg]
      列出维基共享资源的候选照片（先取英文维基条目的头图，再按词搜），每行一个 JSON：
      {"file", "author", "license", "page"}，可直接写进景点的 photo；--sheet 把缩略图拼成一张带编号的总览图。
  media.py videos <搜索词> [-n 5]
      列出 YouTube 候选视频（优先 2～30 分钟），每行一个 JSON：{"url", "title", "author", "length"}，
      每条都用 oEmbed 核实过能打开，可直接写进景点的 video。
  media.py fetch <维基共享资源文件名>
      下载到 $XDG_CACHE_HOME/trip-card/media/（宽 1200 以内的 JPEG），打印本地路径；已下载的直接返回。
退出码：0 成功；1 没找到或下载失败。
遇到维基共享资源限流（HTTP 429）会等待后重试；每次请求之间留间隔。
"""
import argparse, json, re, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import CACHE  # noqa: E402

UA = {"User-Agent": "trip-card/1.0 (personal travel planning; low volume)"}
BROWSER = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/126 Safari/537.36",
           "Accept-Language": "en"}
MEDIA = CACHE / "media"


def get(url, headers=UA, binary=False, tries=6):
    for i in range(tries):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=180).read()
            return r if binary else json.loads(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and i < tries - 1:
                time.sleep(10 * (i + 1))
                continue
            raise


def api(host, **p):
    return get(f"https://{host}/w/api.php?" + urllib.parse.urlencode({**p, "format": "json"}))


def info(fname, width):
    ii = api("commons.wikimedia.org", action="query", titles="File:" + fname, prop="imageinfo",
             iiprop="url|extmetadata", iiurlwidth=width)
    page = next(iter(ii["query"]["pages"].values()))
    if "imageinfo" not in page:           # 维基百科本地的非自由图片不在共享资源里，不能用
        return None
    i = page["imageinfo"][0]
    md = i.get("extmetadata", {})
    clean = lambda k: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", md.get(k, {}).get("value", ""))).strip()
    return {"file": fname, "author": clean("Artist")[:80] or "佚名", "license": clean("LicenseShortName"),
            "page": i["descriptionurl"], "_thumb": i.get("thumburl")}


def photos(query, n):
    names = []
    q = api("en.wikipedia.org", action="query", titles=query, prop="pageimages", piprop="name", redirects=1)
    lead = next(iter(q["query"]["pages"].values())).get("pageimage")
    if lead:
        names.append(lead)
    s = api("commons.wikimedia.org", action="query", list="search", srsearch=query + " filetype:bitmap",
            srnamespace=6, srlimit=n * 2)
    names += [h["title"][5:] for h in s["query"]["search"]]
    out = []
    for f in dict.fromkeys(n.replace("_", " ") for n in names):   # 条目头图用下划线、搜索结果用空格，是同一个文件
        if len(out) >= n:
            break
        time.sleep(1)
        rec = info(f, 330)
        if rec and rec["license"]:
            out.append(rec)
    return out


def sheet(recs, path):
    from PIL import Image, ImageDraw
    import io
    W, H = 330, 220
    im = Image.new("RGB", (W * min(3, len(recs)), (H + 20) * ((len(recs) + 2) // 3)), "white")
    d = ImageDraw.Draw(im)
    for k, r in enumerate(recs):
        time.sleep(2)
        t = Image.open(io.BytesIO(get(r["_thumb"], binary=True))).convert("RGB")
        t.thumbnail((W, H))
        x, y = (k % 3) * W, (k // 3) * (H + 20)
        im.paste(t, (x, y))
        d.text((x + 4, y + H + 4), f"{k + 1}. {r['file'][:44]}", fill="black")
    im.save(path, quality=80)


def videos(query, n):
    h = get("https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query}),
            headers=BROWSER, binary=True).decode("utf-8", "ignore")
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", h)
    found = []

    def walk(o):
        if isinstance(o, dict):
            if "videoRenderer" in o:
                v = o["videoRenderer"]
                found.append((v["videoId"], v.get("lengthText", {}).get("simpleText", "")))
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    if m:
        walk(json.loads(m.group(1)))

    def minutes(s):
        p = [int(x) for x in s.split(":")] if s else []
        return p[0] * 60 + p[1] if len(p) == 3 else p[0] if len(p) == 2 else 0
    found.sort(key=lambda v: not 2 <= minutes(v[1]) <= 30)
    out = []
    for vid, length in dict.fromkeys(found):
        if len(out) >= n:
            break
        url = "https://www.youtube.com/watch?v=" + vid
        try:
            oe = get("https://www.youtube.com/oembed?" + urllib.parse.urlencode({"url": url, "format": "json"}), headers=BROWSER)
        except urllib.error.HTTPError:          # 401/404：禁止外部播放或已删除
            continue
        out.append({"url": url, "title": oe["title"], "author": oe["author_name"], "length": length})
    return out


def local_name(fname):
    return re.sub(r"[^\w.-]", "_", fname).rsplit(".", 1)[0][:120] + ".jpg"


def fetch(fname):
    """下载一张共享资源照片到缓存，返回本地路径；已有就不再下载。"""
    p = MEDIA / local_name(fname)
    if p.exists():
        return p
    rec = info(fname, 1280)
    if not rec:
        raise FileNotFoundError(f"{fname} 不在维基共享资源里")
    data = get(rec["_thumb"], binary=True)
    time.sleep(1)                         # 连续下载时给共享资源留间隔，少触发限流
    MEDIA.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(data)).convert("RGB")
        if im.width > 1200:
            im = im.resize((1200, round(im.height * 1200 / im.width)))
        im.save(p, quality=80, optimize=True)
    except ImportError:
        p.write_bytes(data)
    return p


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["photos", "videos", "fetch"])
    ap.add_argument("query")
    ap.add_argument("-n", type=int, default=0)
    ap.add_argument("--sheet")
    a = ap.parse_args()
    try:
        if a.cmd == "fetch":
            print(fetch(a.query))
            return 0
        recs = photos(a.query, a.n or 6) if a.cmd == "photos" else videos(a.query, a.n or 5)
        if not recs:
            print("没找到", file=sys.stderr)
            return 1
        for r in recs:
            print(json.dumps({k: v for k, v in r.items() if not k.startswith("_")}, ensure_ascii=False))
        if a.sheet and a.cmd == "photos":
            sheet(recs, a.sheet)
            print(f"总览图：{a.sheet}", file=sys.stderr)
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"失败：{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
