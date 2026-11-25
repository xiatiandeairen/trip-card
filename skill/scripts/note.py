#!/usr/bin/env python3
"""写回议题：追加讨论原貌、记录别人的意见、新开议题。改 trip.json 和 issues/<议题>.jsonl，不出图；改完再跑 build.py。

用法:
  note.py turn <议题> --who 你|我|<名字> --text 内容 [--file 这轮出的表或图]... [--at ISO时间]
  note.py opinion <议题> --who <名字> --text 内容 [--needs-user] [--thread 评论线程id]
  note.py settle <议题> --thread 评论线程id          # 用户拍板后，把这条意见标成已处理
  note.py new <议题id> --title 标题 [--line plan|lock|collab] [--city 城市id] [--question 问题]
共同参数: --trip 行程目录（默认当前行程）
同一个评论线程只记一次：--thread 已记过时什么都不改，退出码 0 并提示。
"""
import json, sys, argparse
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import state_dir  # noqa: E402

LINES = {"plan", "lock", "collab"}


def trip_dir(arg):
    if arg:
        return Path(arg).expanduser().resolve()
    cur = state_dir() / "current"
    if not cur.exists():
        raise SystemExit("没有给 --trip，也没有当前行程；先对行程目录跑一次 build.py")
    return Path(cur.read_text().strip())


def load(d):
    return json.loads((d / "trip.json").read_text())


def save(d, t):
    t["updated"] = datetime.now().astimezone().strftime("%Y-%m-%d")
    (d / "trip.json").write_text(json.dumps(t, ensure_ascii=False, indent=1) + "\n")


def issue(t, iid):
    for s in t.get("issues", []):
        if s["id"] == iid:
            return s
    ids = ", ".join(s["id"] for s in t.get("issues", []))
    raise SystemExit(f"没有议题 {iid!r}；现有：{ids}。新议题先用 note.py new")


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="minutes")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["turn", "opinion", "settle", "new"])
    ap.add_argument("issue")
    ap.add_argument("--trip")
    ap.add_argument("--who")
    ap.add_argument("--text")
    ap.add_argument("--file", action="append", default=[])
    ap.add_argument("--at")
    ap.add_argument("--needs-user", action="store_true")
    ap.add_argument("--thread")
    ap.add_argument("--title")
    ap.add_argument("--line", choices=sorted(LINES), default="plan")
    ap.add_argument("--city")
    ap.add_argument("--question")
    a = ap.parse_args()
    d = trip_dir(a.trip)
    t = load(d)

    if a.cmd == "new":
        if any(s["id"] == a.issue for s in t.get("issues", [])):
            raise SystemExit(f"议题 {a.issue!r} 已存在")
        if not a.title:
            raise SystemExit("new 要给 --title")
        s = {"id": a.issue, "title": a.title, "line": a.line, "status": "open", "at": a.at or now_iso()}
        if a.city:
            s["city"] = a.city
        if a.question:
            s["question"] = a.question
        t.setdefault("issues", []).append(s)
        save(d, t)
        print(f"已新开议题 {a.issue}：{a.title}")
        return 0

    s = issue(t, a.issue)
    if a.cmd == "turn":
        if not (a.who and a.text):
            raise SystemExit("turn 要给 --who 和 --text")
        at = a.at or now_iso()
        row = {"at": at, "who": a.who, "text": a.text}
        if a.file:
            row["files"] = a.file
        (d / "issues").mkdir(exist_ok=True)
        with open(d / "issues" / f"{a.issue}.jsonl", "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if at > s.get("at", ""):
            s["at"] = at
        save(d, t)
        print(f"{a.issue} 已追加一轮（{a.who}）")
    elif a.cmd == "opinion":
        if not (a.who and a.text):
            raise SystemExit("opinion 要给 --who 和 --text")
        ops = s.setdefault("opinions", [])
        if a.thread and any(o.get("thread") == a.thread for o in ops):
            print(f"评论线程 {a.thread} 已记过，没有改动")
            return 0
        o = {"who": a.who, "at": a.at or now_iso(), "text": a.text}
        if a.needs_user:
            o["needs_user"] = True
        if a.thread:
            o["thread"] = a.thread
        ops.append(o)
        save(d, t)
        print(f"{a.issue} 已记一条意见（{a.who}）" + ("，标为待用户拍板" if a.needs_user else ""))
    elif a.cmd == "settle":
        hit = [o for o in s.get("opinions", []) if o.get("thread") == a.thread]
        if not hit:
            raise SystemExit(f"{a.issue} 里没有评论线程 {a.thread} 的意见")
        for o in hit:
            o["resolved"] = True
        save(d, t)
        print(f"{a.issue} 里线程 {a.thread} 的意见已标为处理过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
