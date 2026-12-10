#!/usr/bin/env python3
"""その日の話題（Googleの急上昇ワード・Yahoo!ニュース）を拾って、AIにThreadsの投稿を書かせ、
threads/queue/ に「明日の分」として入れる。画像（明るいカード）も一緒に作る。

ジャンル・口調・誘導リンクなどは threads/config.json で決める。
AIは次のどちらかのキーがあれば動く（両方あれば Claude を優先）:
  ANTHROPIC_API_KEY  Claude API（有料・数百円/月ほど）
  GEMINI_API_KEY     Google Gemini API（無料枠あり）

使い方:
  python3 scripts/generate_threads.py           明日の分が足りなければ作る
  python3 scripts/generate_threads.py --dry-run 作った文章を表示するだけ（保存しない）
"""
import datetime
import html
import json
import os
import random
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE = os.path.join(ROOT, "threads", "queue")
CONFIG = os.path.join(ROOT, "threads", "config.json")
STATE = os.path.join(ROOT, "threads", "state.json")
JST = datetime.timezone(datetime.timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (threads-auto-post)"}

FEEDS = [
    ("Googleの急上昇ワード", "https://trends.google.co.jp/trending/rss?geo=JP"),
    ("Yahoo!ニュース", "https://news.yahoo.co.jp/rss/topics/top-picks.xml"),
]

# 話題がまったく取れなかった日のための、いつでも使えるテーマ
EVERGREEN = [
    "年末の振り返り", "新しい習慣の続け方", "お金が貯まる人の共通点", "人間関係の断捨離",
    "SNS発信を続けるコツ", "自分の機嫌を自分でとる方法", "朝の過ごし方", "断る勇気",
    "比べない生き方", "小さく始める副業", "休むことの大切さ", "付き合う人で人生が変わる",
]


def fail(msg):
    print("エラー: " + msg)
    err = os.environ.get("THREADS_ERROR_FILE")
    if err:
        with open(err, "w", encoding="utf-8") as f:
            f.write(msg)
    sys.exit(1)


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def topics_from_feeds():
    topics = []
    for label, url in FEEDS:
        try:
            xml = fetch(url)
        except Exception as e:  # 片方が落ちていても、もう片方で続ける
            print(f"{label} が取れませんでした: {e}")
            continue
        items = re.findall(r"<item>(.*?)</item>", xml, re.S)
        for it in items[:15]:
            m = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it, re.S)
            if not m:
                continue
            title = html.unescape(m.group(1)).strip()
            news = re.findall(r"<ht:news_item_title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</ht:news_item_title>", it, re.S)
            extra = f"（関連ニュース: {html.unescape(news[0]).strip()}）" if news else ""
            topics.append(f"[{label}] {title}{extra}")
        print(f"{label}: {len(items)}件")
    return topics


def build_prompt(cfg, topics, n, cta_slots):
    topic_text = "\n".join(f"- {t}" for t in topics) if topics else "（今日は話題が取れなかったので、下のいつでも使えるテーマから選んでください）\n" + "\n".join(f"- {t}" for t in random.sample(EVERGREEN, 6))
    cta_rule = ""
    if cta_slots:
        nums = "、".join(str(i + 1) for i in cta_slots)
        cta_rule = f"\n・{nums}本目の最後にだけ、次の誘導文とURLをそのまま入れてください:\n{cfg['cta']['text']}\n{cfg['cta']['url']}\n"
    return f"""あなたはThreadsでバズる投稿を書くプロのライターです。
下の「今日の話題」から、ジャンルに結びつけやすいものを選び、その話題をきっかけにしたThreadsの投稿を{n}本書いてください。

# ジャンル
{cfg['genre']}

# 投稿する人（この人の一人称で書く）
{cfg['persona']}

# 口調
{cfg['tone']}

# 読む人
{cfg['audience']}

# 今日の話題
{topic_text}

# 書き方のルール
・1本ずつ別の話題を使う。話題はそのまま解説せず、「この話題から私が思ったこと」として、ジャンルの気づきにつなげる
・1行目で手が止まるつかみを書く（意外な一言、問いかけ、本音など）
・1本は全体で150〜350文字。短い行で改行を多めにして、スマホで読みやすくする
・最後は、読んだ人がコメントしたくなる問いかけか、心に残る一言で締める
・ハッシュタグは付けない
・実在の人の名前は出さない（「あるニュースで」「話題の〇〇の件で」のようにぼかす）。ニュースの中身（誰が何をした・泣いた等）は見出しからは分からないので、事実として書かない
・事実がはっきりしないこと（数字・人の発言など）は書かない
・投稿する人の経験は「投稿する人」に書いてあることだけを使い、それ以外の具体的なエピソードは作らない。気持ちや考えとして書くのはよい
・次の話題は選ばない: {cfg['avoid']}{cta_rule}
・各投稿に、画像に大きく載せる短いひと言（12〜22文字。投稿の核心。読点「、」で区切る場合は、区切りごとに10文字以内）も考える

# 出力
次のJSONだけを出力してください（前後に説明や```は付けない）:
{{"posts": [{{"topic": "使った話題", "text": "投稿の本文", "image_text": "画像のひと言"}}]}}
"""


def ask_claude(prompt, key):
    model = os.environ.get("THREADS_CLAUDE_MODEL", "claude-sonnet-5-5")
    body = json.dumps({"model": model, "max_tokens": 4000,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST",
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = json.loads(r.read().decode())
    return "".join(b.get("text", "") for b in data.get("content", []))


def gemini_models(key):
    """使えるGeminiのモデルを、良さそうな順に並べる（モデル名が変わっても動くように毎回確認する）"""
    prefer = [os.environ.get("THREADS_GEMINI_MODEL", ""), "gemini-flash-latest"]
    found = []
    try:
        req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}&pageSize=200")
        with urllib.request.urlopen(req, timeout=30) as r:
            for m in json.loads(r.read().decode()).get("models", []):
                name = m.get("name", "").replace("models/", "")
                if "generateContent" not in m.get("supportedGenerationMethods", []):
                    continue
                if "flash" in name and not any(x in name for x in ("lite", "image", "tts", "audio", "live", "embedding", "thinking")):
                    found.append(name)
    except Exception as e:
        print(f"モデル一覧が取れませんでした: {e}")
    # 新しい番号のものを先に（例: gemini-3-flash → gemini-2.5-flash）。プレビュー版は後回し
    found.sort(key=lambda n: ("preview" in n or "exp" in n, [-int(x) if x.isdigit() else 0 for x in re.findall(r"\d+", n)]))
    out = []
    for n in prefer + found + ["gemini-2.5-flash"]:
        if n and n not in out:
            out.append(n)
    return out


def ask_gemini(prompt, key):
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"responseMimeType": "application/json"}}).encode()
    last = ""
    import time
    for model in gemini_models(key):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        for attempt in range(3):
            req = urllib.request.Request(url, data=body, method="POST", headers={"content-type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = json.loads(r.read().decode())
                print(f"Gemini のモデル: {model}")
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except urllib.error.HTTPError as e:
                last = f"{model}: {e.code} {e.read().decode(errors='replace')[:300]}"
                if e.code in (429, 500, 503) and attempt < 2:  # 混雑中 → 少し待ってもう一度
                    print(f"混雑しているので {15 * (attempt + 1)}秒待ってやり直します（{model}）")
                    time.sleep(15 * (attempt + 1))
                    continue
                print("このモデルはあきらめて次を試します → " + last[:120])
                break
    fail("Geminiで使えるモデルが見つかりませんでした: " + last)


def ask_ai(prompt):
    ck, gk = os.environ.get("ANTHROPIC_API_KEY", "").strip(), os.environ.get("GEMINI_API_KEY", "").strip()
    try:
        if ck:
            return ask_claude(prompt, ck)
        if gk:
            return ask_gemini(prompt, gk)
    except urllib.error.HTTPError as e:
        fail(f"AIのAPIが {e.code} を返しました: {e.read().decode(errors='replace')[:500]}")
    fail("AIのキーがありません。Secrets に ANTHROPIC_API_KEY か GEMINI_API_KEY を入れてください")


def parse_posts(raw):
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        fail("AIの返事からJSONが読み取れませんでした: " + raw[:300])
    posts = json.loads(m.group(0)).get("posts", [])
    good = [p for p in posts if p.get("text") and 30 <= len(p["text"]) <= 500]
    if not good:
        fail("使える投稿がありませんでした（長さが合わない）: " + raw[:300])
    return good


# ---- 画像（明るいカード）----
PALETTES = [("#ffe1ec", "#fff4d6", "#e8457c"), ("#e0f4ff", "#fff0f6", "#2f86d6"),
            ("#fff3c9", "#ffe0e9", "#f08a24"), ("#e6ffe9", "#fff7d6", "#2f9e5a"),
            ("#f1e6ff", "#ffe6f2", "#9b4fd6"), ("#ffe8dc", "#fffbe0", "#e2603a")]
FONT_CANDIDATES = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                   "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
                   "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"]


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def wrap_ja(text, width):
    """読点・句点のところで区切りつつ、1行 width 文字に収める"""
    phrases = re.findall(r"[^、。！？!?\n]+[、。！？!?]*", text)
    lines, cur = [], ""
    for ph in phrases:
        if len(cur) + len(ph) <= width:
            cur += ph
            continue
        if cur:
            lines.append(cur)
        while len(ph) > width:  # 1つの区切りが長すぎるときだけ途中で折る
            cut = width
            while cut < len(ph) and ph[cut] in "、。」』）!?！？ーっゃゅょ":
                cut += 1
            lines.append(ph[:cut]); ph = ph[cut:]
        cur = ph
    if cur:
        # 最後に2〜3文字だけ残ったら、前の行にくっつける
        if lines and len(cur) <= 3 and len(lines[-1]) + len(cur) <= width + 3:
            lines[-1] += cur
        else:
            lines.append(cur)
    return lines


def make_image(text, path, idx):
    from PIL import Image, ImageDraw, ImageFont
    font_path = next((p for p in FONT_CANDIDATES if os.path.exists(p)), None)
    if not font_path:
        print("日本語フォントがないので画像は作りません")
        return False
    W, H = 1080, 1350
    c1, c2, ac = (hex2rgb(x) for x in PALETTES[idx % len(PALETTES)])
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):  # 斜めっぽいグラデーション（縦方向）
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)))
    d.rounded_rectangle([100, 125, 980, 1225], radius=60, fill=(255, 253, 251))
    size = 84 if len(text) <= 16 else 72
    font = ImageFont.truetype(font_path, size)
    lines = wrap_ja(text, 10 if size == 84 else 11)
    lh = int(size * 1.55)
    top = (H - lh * len(lines)) // 2 - 30
    for i, line in enumerate(lines):
        w = d.textlength(line, font=font)
        d.text(((W - w) / 2, top + i * lh), line, font=font, fill=(74, 58, 58))
    ly = top + lh * len(lines) + 50
    d.rounded_rectangle([460, ly, 620, ly + 10], radius=5, fill=ac)
    img.save(path, "JPEG", quality=90)
    return True


def main():
    dry = "--dry-run" in sys.argv
    cfg = json.load(open(CONFIG, encoding="utf-8"))
    n = int(cfg.get("posts_per_day", 2))
    today = datetime.datetime.now(JST).date()
    target = today + datetime.timedelta(days=int(os.environ.get("THREADS_DAYS_AHEAD", cfg.get("days_ahead", 1))))
    os.makedirs(QUEUE, exist_ok=True)

    have = [f for f in os.listdir(QUEUE) if f.endswith(".txt") and f.startswith(target.isoformat())]
    need = n - len(have)
    if need <= 0 and not dry:
        print(f"{target} の分はもう{len(have)}本あるので作りません")
        return
    need = max(need, 1)

    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {"generated": 0}
    every = int(cfg.get("cta", {}).get("every_n_posts", 0) or 0)
    cta_slots = [i for i in range(need) if every and (state["generated"] + i + 1) % every == 0]

    topics = topics_from_feeds()
    random.shuffle(topics)
    prompt = build_prompt(cfg, topics[:20], need, cta_slots)
    posts = parse_posts(ask_ai(prompt))[:need]

    start = len(have) + 1
    for i, p in enumerate(posts):
        name = f"{target.isoformat()}_{start + i}_auto"
        print(f"\n===== {name}（話題: {p.get('topic', '')}）=====\n{p['text']}\n[画像] {p.get('image_text', '')}")
        if dry:
            continue
        with open(os.path.join(QUEUE, name + ".txt"), "w", encoding="utf-8") as f:
            f.write(p["text"].strip() + "\n")
        if cfg.get("with_image") and p.get("image_text") and not os.environ.get("THREADS_NO_IMAGE"):
            make_image(p["image_text"].strip(), os.path.join(QUEUE, name + ".jpg"), state["generated"] + i)

    if not dry:
        state["generated"] += len(posts)
        json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write(f"made={len(posts)}\n")


if __name__ == "__main__":
    main()
