#!/usr/bin/env python3
"""Threads に文章を1本投稿する。

投稿待ちの文章は threads/queue/ に .txt で入れる。名前順に古いものから1本ずつ投稿し、
投稿したら threads/posted/ に移す。
同じ名前の画像（.jpg / .jpeg / .png）を置くと画像つきで投稿する（例: 2026-12-10_a.txt と 2026-12-10_a.jpg）。
画像はGitHub（公開リポジトリ）のURLから Threads が取りにくる。取れないときは文章だけで投稿する。

ファイル名の頭に日付（2026-12-10_xxx.txt）をつけると、その日になるまで投稿しない。
日付がないファイルは、いつでも投稿してよい扱い。

使い方:
  python3 scripts/post_threads.py --check      確認だけ（投稿しない）
  python3 scripts/post_threads.py --post       次の1本を今すぐ投稿（日付が先でも出す）
  python3 scripts/post_threads.py --scheduled  日付になったものだけ投稿（タイマー用）

環境変数:
  THREADS_ACCESS_TOKEN  Threads の長期アクセストークン（GitHub の Secrets に入れる）
"""
import datetime
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE = os.path.join(ROOT, "threads", "queue")
# 画像の公開URL。リポジトリを「公開」にしていれば GitHub から直接読める。
# 自分のサイトに置く場合は Secrets/Variables の THREADS_IMAGE_BASE にURLを入れる
QUEUE_URL = os.environ.get("THREADS_IMAGE_BASE") or (
    f"https://raw.githubusercontent.com/{os.environ.get('GITHUB_REPOSITORY', '')}/{os.environ.get('GITHUB_REF_NAME', 'main')}/threads/queue")
IMAGE_EXTS = (".jpg", ".jpeg", ".png")
POSTED = os.path.join(ROOT, "threads", "posted")
API = "https://graph.threads.net/v1.0"
MAX_CHARS = 500
JST = datetime.timezone(datetime.timedelta(hours=9))


def out(key, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def fail(msg):
    print("エラー: " + msg)
    err = os.environ.get("THREADS_ERROR_FILE")
    if err:
        with open(err, "w", encoding="utf-8") as f:
            f.write(msg)
    sys.exit(1)


def queue_files():
    if not os.path.isdir(QUEUE):
        return []
    return sorted(f for f in os.listdir(QUEUE) if f.endswith(".txt"))


def file_date(name):
    m = re.match(r"(\d{4}-\d{2}-\d{2})", name)
    return datetime.date.fromisoformat(m.group(1)) if m else None


def read_text(name):
    with open(os.path.join(QUEUE, name), encoding="utf-8") as f:
        return f.read().strip()


def find_image(name):
    stem = name[:-4]
    for ext in IMAGE_EXTS:
        if os.path.exists(os.path.join(QUEUE, stem + ext)):
            return stem + ext
    return None


def check_public_url(url):
    """画像URLが開けるか確かめる。開けなくても止めずに False を返す（そのときは文章だけで投稿する）"""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0 (compatible; facebookexternalhit/1.1)"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except urllib.error.URLError as e:
        print(f"注意: 画像のURLが確認できませんでした（{e}）。そのまま画像つきで試します")
        return True  # サイト側がGitHubからの確認だけを弾くことがあるので、Threads側で試してみる


class ApiError(Exception):
    pass


def call(method, path, params, soft=False):
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode())
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        if soft:
            raise ApiError(f"{e.code}: {body}")
        fail(f"Threads API が {e.code} を返しました: {body}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "--check"
    files = queue_files()
    today = datetime.datetime.now(JST).date()

    # 文字数チェック（500文字を超えるとThreadsに投稿できない）
    for name in files:
        n = len(read_text(name))
        if n == 0:
            fail(f"{name} が空です")
        if n > MAX_CHARS:
            fail(f"{name} が {n} 文字あります。Threads は {MAX_CHARS} 文字までなので短くしてください")

    ready = [f for f in files if file_date(f) is None or file_date(f) <= today]
    target = (files[0] if files else None) if mode == "--post" else (ready[0] if ready else None)

    print(f"投稿待ち: {len(files)}本（今日出せるもの: {len(ready)}本）")
    for f in files:
        print("  - " + f)

    if mode == "--check" or target is None:
        if target is None:
            print("今出せる文章がないので、投稿しません")
            out("skipped", "true")
        out("remaining", str(len(files)))
        return

    token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    if not token:
        fail("THREADS_ACCESS_TOKEN が設定されていません（GitHub の Settings → Secrets に入れてください）")

    text = read_text(target)
    image = find_image(target)
    print(f"投稿します: {target}" + (f"（画像: {image}）" if image else "（文章だけ）"))
    def publish(with_image):
        params = {"text": text, "access_token": token}
        if with_image:
            params.update({"media_type": "IMAGE", "image_url": f"{QUEUE_URL}/{urllib.parse.quote(image)}"})
        else:
            params["media_type"] = "TEXT"
        created = call("POST", "me/threads", params, soft=with_image)
        creation_id = created.get("id")
        if not creation_id:
            raise ApiError(f"投稿の準備に失敗しました: {created}")
        # 公式の推奨どおり、準備から公開まで少し待つ（画像は処理に時間がかかることがある）
        time.sleep(30 if with_image else 10)
        published = call("POST", "me/threads_publish", {"creation_id": creation_id, "access_token": token}, soft=with_image)
        post_id = published.get("id")
        if not post_id:
            raise ApiError(f"公開に失敗しました: {published}")
        return post_id

    post_id = None
    if image and check_public_url(f"{QUEUE_URL}/{urllib.parse.quote(image)}"):
        try:
            post_id = publish(True)
        except ApiError as e:
            print(f"注意: 画像つきの投稿に失敗したので、文章だけで投稿します（{e}）")
    if post_id is None:
        try:
            post_id = publish(False)
        except ApiError as e:
            fail(str(e))

    link = ""
    info = call("GET", post_id, {"fields": "permalink", "access_token": token})
    link = info.get("permalink", "")

    os.makedirs(POSTED, exist_ok=True)
    shutil.move(os.path.join(QUEUE, target), os.path.join(POSTED, target))
    if image:
        shutil.move(os.path.join(QUEUE, image), os.path.join(POSTED, image))
    print(f"投稿しました: {link}")
    out("posted", target)
    out("permalink", link)
    out("remaining", str(len(files) - 1))


if __name__ == "__main__":
    main()
