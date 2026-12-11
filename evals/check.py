#!/usr/bin/env python3
"""脚本层回归检查：用 evals/fixtures 跑 build.py 和 note.py，逐条断言。不联网（--no-maps），不碰真实行程。
用法: python3 evals/check.py        退出码 0 = 全部通过
"""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "evals" / "fixtures"
BUILD = ROOT / "skill" / "scripts" / "build.py"
NOTE = ROOT / "skill" / "scripts" / "note.py"
NOW = "2027-11-24T11:00+04:00"
results = []


def case(name):
    def wrap(fn):
        try:
            fn()
            results.append((name, True, ""))
        except AssertionError as e:
            results.append((name, False, str(e)))
        except Exception as e:  # noqa: BLE001
            results.append((name, False, f"{type(e).__name__}: {e}"))
        return fn
    return wrap


def env(tmp):
    return {**os.environ, "XDG_DATA_HOME": str(FIX / "data"), "XDG_STATE_HOME": str(tmp / "state"),
            "XDG_CACHE_HOME": str(tmp / "cache")}


def fresh():
    tmp = Path(tempfile.mkdtemp())
    shutil.copytree(FIX / "egypt", tmp / "egypt")
    return tmp


def build(tmp, *extra, trip=None):
    r = subprocess.run([sys.executable, str(BUILD), str(trip or tmp / "egypt"), "--no-maps", "--no-commit", "--now", NOW, *extra],
                       capture_output=True, text=True, env=env(tmp))
    return r


def data(tmp):
    return json.loads((tmp / "cache" / "trip-card" / "out" / "egypt" / "board-data.json").read_text())


def mutate(tmp, fn):
    p = tmp / "egypt" / "trip.json"
    t = json.loads(p.read_text())
    fn(t)
    p.write_text(json.dumps(t, ensure_ascii=False))


@case("样本能通过校验，计数和钱按订单算出")
def _():
    tmp = fresh()
    r = build(tmp)
    assert r.returncode == 0, r.stderr
    d = data(tmp)["_"]
    assert d["counts"]["booked"] == 8, d["counts"]
    assert round(d["money"]["paid"]["range"][0]) == 3536, d["money"]["paid"]
    assert round(d["money"]["venue"]["range"][0]) == 112, d["money"]["venue"]


@case("个人档案从数据目录读")
def _():
    tmp = fresh()
    assert build(tmp).returncode == 0
    assert data(tmp)["_"]["profile"]["home"] == "迪拜（DXB）", data(tmp)["_"]["profile"]


@case("截止按时间排，已过的不显示")
def _():
    tmp = fresh()
    build(tmp)
    dl = data(tmp)["_"]["deadlines"]
    assert [x["at"] for x in dl] == sorted(x["at"] for x in dl)
    assert all(x["hours"] > 0 for x in dl)
    assert not any("开罗万豪" in x["text"] for x in dl), "11/23 已过的免费取消截止不该出现"


@case("已订缺退改、待订缺最晚时间、截止不带时区：都报出字段路径")
def _():
    for fn, want in ((lambda t: t["bookings"][0].pop("cancel"), "bookings[0].cancel"),
                     (lambda t: t["bookings"][4].pop("book_by"), "bookings[4].book_by"),
                     (lambda t: t["bookings"][5].__setitem__("free_cancel_until", "2027-11-26T04:00"), "free_cancel_until")):
        tmp = fresh()
        mutate(tmp, fn)
        r = build(tmp)
        assert r.returncode == 1 and want in r.stderr, (want, r.stderr)


@case("平台价超过 48 小时标待复核")
def _():
    tmp = fresh()
    def f(t):
        t["bookings"][4].update(price_grade="platform", checked="2027-11-21T10:00+04:00")
    mutate(tmp, f)
    build(tmp)
    assert any(g["kind"] == "待复核" for g in data(tmp)["_"]["gaps"])


@case("划掉的方案必须写原因")
def _():
    tmp = fresh()
    mutate(tmp, lambda t: t["issues"][3]["options"][0].pop("why"))
    r = build(tmp)
    assert r.returncode == 1 and "why" in r.stderr, r.stderr


@case("写回：追加一轮后原貌多一条、议题时间更新")
def _():
    tmp = fresh()
    build(tmp)
    before = len(data(tmp)["_"]["turns"]["asw-lxr"])
    subprocess.run([sys.executable, str(NOTE), "turn", "asw-lxr", "--who", "你", "--text", "测试", "--at", "2027-11-24T12:00+04:00"],
                   env=env(tmp), check=True, capture_output=True)
    build(tmp, trip=None)
    d = data(tmp)
    assert len(d["_"]["turns"]["asw-lxr"]) == before + 1
    assert next(s for s in d["issues"] if s["id"] == "asw-lxr")["at"] == "2027-11-24T12:00+04:00"


@case("评论意见：同一线程只记一次，待拍板进完整度，拍板后消失")
def _():
    tmp = fresh()
    build(tmp)
    run = lambda *a: subprocess.run([sys.executable, str(NOTE), *a], env=env(tmp), capture_output=True, text=True)
    run("opinion", "asw-lxr", "--who", "同行的人", "--text", "想包车", "--needs-user", "--thread", "T1")
    r = run("opinion", "asw-lxr", "--who", "同行的人", "--text", "想包车", "--needs-user", "--thread", "T1")
    assert "已记过" in r.stdout
    build(tmp)
    d = data(tmp)
    assert len(next(s for s in d["issues"] if s["id"] == "asw-lxr")["opinions"]) == 1
    assert any(g["kind"] == "待你拍板" for g in d["_"]["gaps"])
    run("settle", "asw-lxr", "--thread", "T1")
    build(tmp)
    assert not any(g["kind"] == "待你拍板" for g in data(tmp)["_"]["gaps"])


@case("订单截图：PIN 区域涂黑，页面里只有打码后的图")
def _():
    tmp = fresh()
    build(tmp)
    from PIL import Image
    shot = tmp / "cache" / "trip-card" / "out" / "egypt" / "shots" / "b_crypt-0.jpg"
    assert shot.exists(), "没生成打码截图"
    im = Image.open(shot).convert("RGB")
    px = im.getpixel((60, 240))
    assert max(px) < 60, f"PIN 区域没涂黑：{px}"
    html = (tmp / "cache" / "trip-card" / "out" / "egypt" / "board.html").read_text()
    assert "booking-crypt.png" not in html, "页面引用了原图"


@case("黑板页：数据注入、随身五页都有内容")
def _():
    tmp = fresh()
    build(tmp)
    html = (tmp / "cache" / "trip-card" / "out" / "egypt" / "board.html").read_text()
    assert "/*__DATA__*/null" not in html
    d = data(tmp)
    assert set(d["carry"]) == {"prices", "scams", "apps", "sos", "before"}


@case("黑板页在浏览器里能渲染：日期、讨论、随身页都正常")
def _():
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not os.path.exists(chrome):
        raise AssertionError("本机没有 Chrome，跳过不算通过")
    tmp = fresh()
    build(tmp)
    page = (tmp / "cache" / "trip-card" / "out" / "egypt" / "board.html").as_uri()
    dom = lambda h: subprocess.run([chrome, "--headless=new", "--disable-gpu", "--virtual-time-budget=3000", "--dump-dom", page + h],
                                   capture_output=True, text=True, timeout=60).stdout
    day = dom("#d-2027-11-26")
    assert "开罗老城" in day and "11/26 五" in day, "日子没渲染或日期格式坏了"
    assert "2027-11-26 五" not in day, "日期格式化函数被覆盖"
    assert "比过的方案" in dom("#i-asw-lxr"), "讨论页没渲染"
    assert "被宰" in dom("#c-prices") and "Booking 确认页" in dom("#c-apps"), "随身页没渲染"


@case("样本里没有真实个人信息")
def _():
    import hashlib
    text = "".join(p.read_text(errors="ignore") for p in (FIX).rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl"))
    # 真实订单号、姓名、电话片段只存 sha256 前 16 位，不在仓库里留明文
    bad = {"62688e7c7502775e", "6394ecdf003ac049", "0a5aa06a8b62b48d", "d8e44ab743813c90", "0653e8521d746733",
           "1304e48b409767b3", "be61f6740915fc14", "526bb2f59e2f4d7d", "caff22dfb68d1d32", "8b82fdda47f14cab",
           "c1adff28035f67f7", "f6c55a0ce33fc2c9"}
    for n in (4, 6, 7, 8, 9, 10, 12):
        hit = {text[i:i + n] for i in range(len(text) - n + 1)
               if hashlib.sha256(text[i:i + n].encode()).hexdigest()[:16] in bad}
        assert not hit, f"样本里出现了 {len(hit)} 处真实信息"


@case("不给行程目录时用当前行程")
def _():
    tmp = fresh()
    build(tmp)
    r = subprocess.run([sys.executable, str(BUILD), "--no-maps", "--no-commit", "--now", NOW], capture_output=True, text=True, env=env(tmp))
    assert r.returncode == 0 and "egypt" in r.stdout, r.stdout + r.stderr


def with_pick(tmp):
    """把 example.json 的 pick 放进样本，并在缓存里预置照片，测试不联网。"""
    from PIL import Image
    sys.path.insert(0, str(ROOT / "skill" / "scripts"))
    import media
    pick = json.loads((ROOT / "skill" / "assets" / "example.json").read_text())["pick"]
    mutate(tmp, lambda t: t.__setitem__("pick", pick))
    md = tmp / "cache" / "trip-card" / "media"
    md.mkdir(parents=True, exist_ok=True)
    for c in pick["candidates"]:
        for s in c["spots"]:
            Image.new("RGB", (60, 40), "teal").save(md / media.local_name(s["photo"]["file"]))
    return pick


@case("目的地图册：每个景点一张卡，照片是页面自带的文件")
def _():
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not os.path.exists(chrome):
        raise AssertionError("本机没有 Chrome，跳过不算通过")
    tmp = fresh()
    pick = with_pick(tmp)
    n = sum(len(c["spots"]) for c in pick["candidates"])
    r = build(tmp, "--atlas", "--stage", str(tmp / "stage"))
    assert r.returncode == 0, r.stderr
    st = tmp / "stage" / "atlas"
    assert len(list((st / "img").glob("*.jpg"))) == n, "照片没复制全"
    dom = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--virtual-time-budget=3000", "--dump-dom", (st / "index.html").as_uri()],
                         capture_output=True, text=True, timeout=60).stdout
    dom = re.sub(r"<script>.*?</script>", "", dom, flags=re.S)   # 只数渲染出来的卡片，不数脚本里的模板
    assert dom.count('<article class="card"') == n, "卡片数不等于景点数"
    assert not re.search(r'<img[^>]+src="https?:', dom), "页面引用了外链图片"
    assert "youtube.com/watch" in dom and "筛掉的" in dom


@case("图册数据：视频不是 YouTube、照片缺许可证，都报出字段路径")
def _():
    for fn, want in ((lambda p: p["candidates"][0]["spots"][0]["video"].__setitem__("url", "https://example.com/v"), "spots[0].video.url"),
                     (lambda p: p["candidates"][1]["spots"][1]["photo"].pop("license"), "spots[1].photo")):
        tmp = fresh()
        pick = with_pick(tmp)
        fn(pick)
        mutate(tmp, lambda t: t.__setitem__("pick", pick))
        r = build(tmp)
        assert r.returncode == 1 and want in r.stderr, (want, r.stderr)


for name, ok, msg in results:
    print(("通过  " if ok else "不通过") + "  " + name + ("" if ok else f"\n        {msg}"))
print(f"{sum(ok for _, ok, _ in results)}/{len(results)} 通过")
sys.exit(0 if all(ok for _, ok, _ in results) else 1)
