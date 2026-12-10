# Threads 自動投稿ツール（無料配布版）

毎日 **8時と19時** に、AIが書いた文章をあなたの Threads に自動で投稿します。
文章は毎晩 AI（Gemini）が翌日分を作ります。パソコンを閉じていても動きます。

---

## 準備するもの（すべて無料で始められます）

| | 使うもの | 何をする？ |
|---|---|---|
| 1 | GitHub アカウント | このツールを置いて動かす場所 |
| 2 | Meta for Developers（Threads） | 投稿するための「鍵（トークン）」をもらう |
| 3 | Google AI Studio（Gemini） | 文章を書くAIの「鍵」をもらう |
| 4 | cron-job.org | 毎日決まった時間にツールを起こす目覚まし時計 |

---

## STEP 1　このツールを自分のGitHubにコピーする

1. このページ右上の緑のボタン **「Use this template」→「Create a new repository」** を押す
2. Repository name に好きな名前（例：`my-threads`）を入れる
3. **Public（公開）** を選ぶ（画像付き投稿に必要。Private でも文章だけなら動きます）
4. **「Create repository」** を押す

## STEP 2　Threads の鍵を入れる

1. Meta for Developers でアプリを作り、Threads のアクセストークンを取得する（勉強会で手順を説明します）
2. コピーした自分のリポジトリで **Settings → Secrets and variables → Actions → New repository secret**
3. Name：`THREADS_ACCESS_TOKEN`　Secret：取得したトークン → **Add secret**

> ⚠️ トークンの有効期限は約60日です。切れる前に新しいものに入れ替えてください。

## STEP 3　Gemini の鍵を入れる

1. https://aistudio.google.com/apikey で **「APIキーを作成」**
2. STEP 2 と同じ場所に、Name：`GEMINI_API_KEY`　Secret：作ったキー で登録

## STEP 4　自分のアカウントに合わせる

`threads/config.json` を開いて、鉛筆マーク（編集）を押し、「例：」の部分をあなたの言葉に書きかえて **Commit changes**。

| 項目 | 書くこと |
|---|---|
| account | Threads のユーザー名 |
| genre | 何について発信するか |
| persona | あなたはどんな人か（キャラ設定） |
| tone | 話し方 |
| audience | 誰に届けたいか |
| cta | 6本に1回入れる誘導文とURL（LINEなど） |
| avoid | 書いてほしくない話題 |

書けたら **Actions → 「Threadsの投稿をAIで作る」→ Run workflow** を押すと、試しに文章が作られます。

## STEP 5　目覚まし時計（cron-job.org）をセットする

GitHub の予約機能だけだと1〜2時間遅れることがあるので、外の目覚まし時計で起こします。

1. GitHub の **Settings → Developer settings → Personal access tokens → Fine-grained tokens** で、このリポジトリだけ・**Actions：Read and write** のトークンを作る
2. cron-job.org で **CREATE CRONJOB** を作る
   - URL：`https://api.github.com/repos/あなたのユーザー名/リポジトリ名/actions/workflows/post-threads.yml/dispatches`
   - 時間：毎日 **8:00**（タイムゾーン Asia/Tokyo）
   - ADVANCED → Request method：**POST**
   - Headers：
     - `Authorization`：`Bearer 作ったトークン`
     - `Accept`：`application/vnd.github+json`
   - Request body：`{"ref":"main","inputs":{"mode":"timer"}}`
3. 同じものをもう1つ作り、時間を **19:00** にする
4. 両方 **有効（ON）** になっているか確認

---

## うまくいかないとき

- **Actions** タブで赤い × が付いているものを開くと原因が見られます
- 投稿できないと Issues に「Threads投稿エラー」が自動で立ちます
- 投稿待ちが残り少ないと「Threads残りわずか」が立ちます

## 自分でやるのが大変な方へ

設定をまるごと代行します（1万円）。あなたがやるのはアカウントを4つ作るだけ。
詳しくは勉強会でご案内しています。
