#!/usr/bin/env python3
"""Threads 自動返信・自動投稿ツール（標準ライブラリのみ）。

使い方:
  python3 threads-bot/threads.py status            # 今日の返信数・投稿数と残り枠
  python3 threads-bot/threads.py pending           # まだ返信していないコメント一覧(JSON)
  python3 threads-bot/threads.py reply <コメントID> <本文>
  python3 threads-bot/threads.py post <本文>

アクセストークンはクラウド環境のネットワークシークレットとして登録し、
graph.threads.net への通信にプロキシが自動で付けます。
ローカルで動かす場合は環境変数 THREADS_ACCESS_TOKEN に入れてください。

垢バン対策の上限は config.json で決めます。このスクリプトは上限を超える
返信・投稿を必ず拒否するので、Claude が間違えても上限は守られます。
"""
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://graph.threads.net/v1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
LAST_ACTION_FILE = os.path.join(HERE, ".last_action")


def api(method, path, params=None):
    params = dict(params or {})
    # トークン未設定時はダミーを送る（クラウドではプロキシが本物に差し替える）
    token = os.environ.get("THREADS_ACCESS_TOKEN", "placeholder")
    url = f"{BASE}/{path}"
    data = None
    if method == "GET":
        if params:
            url += "?" + urllib.parse.urlencode(params)
    else:
        data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode())
    except urllib.error.HTTPError as e:
        sys.exit(f"Threads API エラー {e.code}: {e.read().decode()[:500]}")


def get_all(path, params, max_pages=5):
    items = []
    for _ in range(max_pages):
        res = api("GET", path, params)
        items += res.get("data", [])
        after = res.get("paging", {}).get("cursors", {}).get("after")
        if not after or not res.get("paging", {}).get("next"):
            break
        params = dict(params, after=after)
    return items


def parse_ts(ts):
    # 例: 2026-11-10T03:12:45+0000
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")


def me():
    return api("GET", "me", {"fields": "id,username"})


def recent_count(kind, hours=24):
    """直近 hours 時間の自分の返信数 or 投稿数。"""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    path = "me/replies" if kind == "reply" else "me/threads"
    items = get_all(path, {"fields": "id,timestamp", "limit": 50})
    return sum(1 for i in items if parse_ts(i["timestamp"]) >= since)


def status():
    replies = recent_count("reply")
    posts = recent_count("post")
    return {
        "replies_24h": replies,
        "replies_left": max(0, CONFIG["max_replies_per_day"] - replies),
        "posts_24h": posts,
        "posts_left": max(0, CONFIG["max_posts_per_day"] - posts),
        "max_replies_per_run": CONFIG["max_replies_per_run"],
    }


def pending():
    """自分の最近の投稿についた、まだ返信していないコメント。"""
    user = me()
    cutoff = datetime.now(timezone.utc) - timedelta(days=CONFIG["only_reply_within_days"])
    posts = get_all("me/threads", {"fields": "id,text,timestamp", "limit": 25}, max_pages=1)
    result = []
    for p in posts[: CONFIG["check_last_n_posts"]]:
        convo = get_all(
            f"{p['id']}/conversation",
            {"fields": "id,text,username,timestamp,replied_to,hide_status", "limit": 50},
        )
        replied = {c["replied_to"]["id"] for c in convo
                   if c.get("username") == user["username"] and c.get("replied_to")}
        for c in convo:
            if c.get("username") == user["username"]:
                continue
            if c["id"] in replied:
                continue
            if c.get("hide_status") not in (None, "NOT_HUSHED", "UNHUSHED"):
                continue
            if parse_ts(c["timestamp"]) < cutoff:
                continue
            to = (c.get("replied_to") or {}).get("id")
            # 自分の投稿への直接コメント、または自分の返信へのコメントだけ対象
            mine = {p["id"]} | {x["id"] for x in convo if x.get("username") == user["username"]}
            if to not in mine:
                continue
            result.append({
                "comment_id": c["id"],
                "from": c.get("username"),
                "text": c.get("text", ""),
                "timestamp": c["timestamp"],
                "my_post": p.get("text", "")[:200],
            })
    result.sort(key=lambda x: x["timestamp"])
    return result


def read_last():
    """この実行での最終送信時刻と返信回数（実行ごとに新しい環境なので毎回リセット）。"""
    try:
        return json.load(open(LAST_ACTION_FILE))
    except (OSError, ValueError):
        return {"time": 0, "replies": 0}


def wait_between_actions():
    """前回の返信・投稿から間を空ける（人間らしい間隔にする）。"""
    lo, hi = CONFIG["min_seconds_between_actions"], CONFIG["max_seconds_between_actions"]
    gap = random.uniform(lo, hi)
    last = read_last()["time"]
    remaining = last + gap - time.time()
    if remaining > 0:
        print(f"{int(remaining)}秒待ってから送信します…", file=sys.stderr)
        time.sleep(remaining)


def publish(params):
    container = api("POST", "me/threads", dict(params, media_type="TEXT"))
    time.sleep(5)  # 公式推奨: 作成から公開まで少し待つ
    res = api("POST", "me/threads_publish", {"creation_id": container["id"]})
    last = read_last()
    last["time"] = time.time()
    if "reply_to_id" in params:
        last["replies"] += 1
    with open(LAST_ACTION_FILE, "w") as f:
        json.dump(last, f)
    return res


def check_text(text):
    if not text.strip():
        sys.exit("本文が空です")
    if len(text) > 500:
        sys.exit(f"本文が長すぎます（{len(text)}文字 / 上限500）")


def reply(comment_id, text):
    check_text(text)
    if read_last()["replies"] >= CONFIG["max_replies_per_run"]:
        sys.exit("今回の実行の返信上限に達したので送信しません")
    s = status()
    if s["replies_left"] <= 0:
        sys.exit("今日の返信上限に達したので送信しません")
    if comment_id not in {c["comment_id"] for c in pending()}:
        sys.exit("このコメントは返信対象外か、すでに返信済みです")
    wait_between_actions()
    return publish({"text": text, "reply_to_id": comment_id})


def post(text):
    check_text(text)
    if status()["posts_left"] <= 0:
        sys.exit("今日の投稿上限に達したので投稿しません")
    wait_between_actions()
    return publish({"text": text})


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    cmd = args[0]
    if cmd == "status":
        out = status()
    elif cmd == "pending":
        out = pending()
    elif cmd == "reply" and len(args) == 3:
        out = reply(args[1], args[2])
    elif cmd == "post" and len(args) == 2:
        out = post(args[1])
    else:
        sys.exit(__doc__)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
