# 設計書: Claude Haiku 5.5 による検出画像のAI判定

- 作成日: 2026-12-21
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要望（2026-12-21 会話）「Haiku で試す・WebUI にコストを表示・機能をオンオフできる」
- 関連Issue / PR: なし
- 関連設計: [2026-12-04-detection-inspection-button.md](2026-12-04-detection-inspection-button.md)（検査ボタン。本設計はその構造を踏襲する）

## 背景・目的

検出には鳥・コウモリ・飛行機などの誤検出が混じり、単純な閾値では分けられていない。検出画像（比較明合成）を Claude Haiku 5.5 に見せて種別を判定させ、人のラベルと突き合わせて使えるか試す。課金があるため、費用を WebUI で常に見えるようにし、機能全体をオン/オフできるようにする。

## ユーザー確定事項

| 項目 | 決定 |
|---|---|
| 呼び出し方式 | 方式A: Python SDK `anthropic` + 設定画面で入力した API キー（従量課金） |
| 起動 | 「AI判定」ボタンで未判定分を一括処理。1回の件数に上限（設定可、既定 50） |
| 保存 | 新テーブル。`detections.label` には書かない |
| コスト表示 | (a) 累計 (b) 1回の実行ごと (c) 検出1件ごと。usage のトークン数 × Haiku 5.5 単価。ドルと円 |
| APIキー | 設定画面から入力し `DETECTIONS_DIR/runtime_settings/` に保存。GET では返さない |
| オン/オフ | 設定画面のトグル。既定オフ。オフでも保存済みの結果と費用は消さない |
| キー未設定時 | トグルの値にかかわらずオフとして扱う。実効的な有効判定は「トグルがオン かつ APIキー設定済み」 |
| 試験環境 | 本番 greeng4 にデプロイして試す（Git 経由・release-manager の手順） |

## 設計概要

- 新モジュール `dashboard_ai_judge.py` を作る。`dashboard_inspection.py` と同じ形で、モジュール変数 `_state`、`threading.Lock`、daemon スレッド1本（名前 `detection-ai-judge`）、`start()` / `get_status()` を持つ。共通化のために `dashboard_inspection.py` は変更しない。
- 結果は新テーブル `detection_ai_judgements` に1件1行で保存する。行は更新も削除もしない（`INSERT OR IGNORE`）。費用の履歴が消えないようにするためで、累計・実行ごと・1件ごとはすべてこのテーブルの SUM / GROUP BY で出す。実行履歴の専用テーブルは作らない。
- ドル額は保存時に確定して `cost_usd` 列に入れる。円は表示時に `ドル × 換算レート` で出す。保存時に確定する理由: Haiku 5.5 は「プロンプト 100K トークン以下か」で単価が変わるため、トークン数の合計に単価を掛けると不正確になる。また単価の改定で過去の額が変わらない。
- 入力画像は `composite_original`（マーカーなしの比較明合成）を縮小せずに送る。検出の始点・終点の座標を文章で添える。
- 「有効かどうか」は `dashboard_ai_judge.is_active(detections_dir)`（トグルがオン かつ キーファイルに有効なキーがある）の1か所で決める。開始API・status の `active`・`/detections` の出し分け・`/ai_judge/runs` 以外の画面表示はすべてこの値を使う。キーを削除すればトグルがオンのままでもオフと同じ動きになる。
- 設定は2ファイルに分ける。`runtime_settings/ai_judge.json`（オン/オフ・上限・円レート、0644）と `runtime_settings/ai_judge_key`（APIキー、0600）。
- 既存の `GET /image/...` は `DETECTIONS_DIR` 配下のファイルを何でも返すため、このままでは `GET /image/runtime_settings/ai_judge_key` でキーが読める（`dashboard_routes.py` `handle_image` 788〜913行を確認済み。拡張子の制限は無く、jpg/png 以外も Content-Type なしで返す）。`handle_image` で `runtime_settings` 配下を 404 にする修正を入れる。

## 検討した選択肢と却下理由

| 案 | 却下理由 |
|---|---|
| 方式B: `claude -p`（Claude Code ヘッドレス、サブスクリプション認証）を subprocess で呼ぶ | ユーザーが方式Aに決定。B は dashboard コンテナに Node.js と Claude Code CLI が要り、費用はクライアント側の見積もりしか取れない |
| 判定結果を `detections.label` に書く | 検査と同じく、人の判断と混ぜない（後で精度を人のラベルと比べられなくなる） |
| 実行履歴テーブル `ai_judge_runs` を別に作る | 判定行に `run_id` を持たせて GROUP BY すれば件数・トークン・金額が出る。テーブルが増えるだけ |
| トークン数だけ保存し、金額は表示時に計算 | 単価が呼び出しごとに 100K 境界で変わるので SQL の SUM で出せない。単価改定で過去の額も変わる |
| マーカー付き `image` を送る | マーカーの黄色い線が光跡の上に重なる（ローカルの camera1 `meteor_20260414_001635_3ab37aeb` で確認）。飛行機の点滅の途切れなど、見分けに使う形が隠れる |
| 画像を縮小して送る | 1件あたりの節約は約 $0.0002〜0.0004 で、50件でも $0.01〜0.02。広角画面の中の細い光跡が潰れるほうが損。縮小しなければ画像処理コードも要らない（下の「入力画像とトークン数」） |
| キーを `ai_judge.json` に同居させる | `inspection.json` はホストから読めるよう意図的に 0644 にしている。キーだけ 0600 の別ファイルにする |
| 失敗した件を次回再判定する（行の上書き） | 上書きすると費用の記録が消える。一時的な失敗は行を書かずに実行ごと止め、次回に回す（下の「失敗の扱い」） |
| 独自のリトライループ | SDK が既定で2回リトライする |

## 処理の流れ

```mermaid
sequenceDiagram
    participant Browser
    participant Routes as dashboard_routes.py
    participant AI as dashboard_ai_judge.py<br/>(AI判定スレッド)
    participant Store as detection_store.py
    participant API as Claude API (claude-haiku-5-5)

    Browser->>Routes: POST /ai_judge/start
    Routes->>AI: start()
    AI->>AI: is_active() を確認（オフまたはキー未設定なら 403）
    AI->>Store: list_ai_unjudged(limit=max_per_run)
    Routes-->>Browser: {started: true, total, run_id}
    loop 対象1件ずつ（新しい順）
        AI->>AI: is_active() を読み直す（無効なら停止）
        AI->>AI: composite_original を resolve() して DETECTIONS_DIR 配下か確認
        AI->>API: messages.parse（画像 base64 + 座標の文章）
        API-->>AI: parsed_output / usage / stop_reason
        AI->>Store: save_ai_judgement()（INSERT OR IGNORE、cost_usd を確定）
    end
    Browser->>Routes: GET /ai_judge/status（3秒ごと）
    Browser->>Routes: GET /detections（完了時）
    Routes-->>Browser: recent[].ai_judge
```

## 対象の定義

- `detections.deleted = 0` で、`detection_ai_judgements` に行が無い検出。新しい順に `max_per_run` 件まで。
- 人がラベルを付けた検出も対象に含める。理由: 人のラベルと比べて Haiku の精度を確かめられる。検査（`_UNINSPECTED_WHERE`）は未ラベルだけが対象なので、条件は流用せず別に書く。
- 手動録画は DB に無いので対象外。
- この定義は未決事項1でユーザー確認が要る。「未ラベルだけ」に変える場合は WHERE 句に `AND COALESCE(d.label, '') = ''` を足すだけで済む。

## Claude の呼び出し（方式A）

`dashboard_ai_judge.py` 内の関数1つ（例: `_call_claude(client, image_bytes, media_type, start_point, end_point)`）にまとめる。

- SDK: `anthropic`。PyPI の最新は 2.23.0（2026-12-21 確認）。依頼文の「1.x」とは食い違う。2.x は API バージョン `2026-10-21` を送る。skill の `shared/api-version-migration.md` の変更一覧1〜5（サンプリング引数の廃止、assistant 内の document、user 内の citations、Admin API の項目削除、SDK の型変更）を読み、`messages.parse`・`usage`・`stop_reason`・image ブロックに関わる項目が無いことを確認した。本機能はサンプリング引数も使わない。ピンは `anthropic>=2.23,<3`。
- クライアント: `anthropic.Anthropic(api_key=<ファイルから読んだキー>, timeout=60.0)`。既定のタイムアウトは10分で、スレッド1本が詰まるので短くする。`max_retries` は既定の2のまま。キーが空のときはクライアントを作らない（`api_key=None` だと環境変数 `ANTHROPIC_API_KEY` を拾うため）。クライアントは1回の実行ごとに1つ作る。
- 呼び出し: `client.messages.parse(model="claude-haiku-5-5", max_tokens=4000, output_config={"effort": "low"}, system=<判定の説明>, messages=[{"role": "user", "content": [image ブロック, text ブロック]}], output_format=AiJudgement)`
    - モデル ID は日付サフィックスなし。thinking は既定の adaptive のまま。`thinking` / `budget_tokens` は指定しない（`budget_tokens` は 400）。
    - thinking のトークンは `max_tokens` に含まれる。effort low でも余裕を持たせて 4000 にする。
- 出力の型（Pydantic）:
    - `label: Literal["meteor", "plane", "bird", "contrail", "other"]`
    - `confidence: float`（0〜1。保存前に 0〜1 に丸める。スキーマ側の min/max には頼らない）
    - `reason: str`（日本語で1〜2文。保存前に 200 文字で切る）
- 画像ブロック: `{"type": "image", "source": {"type": "base64", "media_type": ..., "data": ...}}`。media_type は拡張子で決める（`.jpg` / `.jpeg` → `image/jpeg`、`.png` → `image/png`、それ以外は skipped）。
- テキスト: 「検出の軌跡は始点 (x1, y1) から終点 (x2, y2) 付近」。座標は `raw_json` の `start_point` / `end_point`。無ければ座標の文は省く。
- system プロンプトの要点（文言は実装で決める）:
    - 固定カメラで夜空を撮った映像の、検出区間の全フレームの比較明合成であること。動く光は線として写る
    - 各ラベルの見分け方: meteor は1本の途切れない直線で短時間。plane は点滅灯による点線・破線や平行な線、長くゆっくり。bird は暗い影や不規則な曲線。contrail は飛行機雲。other は虫・雲・地上の光・ノイズなど
    - 過去の調査で「飛行機雲」に見えた誤検出は航行灯だった（[2026-08-19-repeated-path-contrail-detection.md](2026-08-19-repeated-path-contrail-detection.md)）。contrail と plane の区別をプロンプトで明確にする
- プロンプトの版: モジュール定数 `PROMPT_VERSION`（例 `"v1"`）を判定行に保存する。判定済みの検出は再判定しないので、プロンプトを変えても既存の行はそのまま残る。版ごとに結果を比べられるようにするための列で、やり直したいときは該当行を手で消す（費用の記録も消えるので、消す前に `/ai_judge/runs` の値を控える）。検査の `ALGO_VERSION` を上げても再検査されないのと同じ扱い
- 応答の確認順:
    1. `stop_reason == "refusal"` → status `refused`。返ってきた usage で費用を計算して保存する（出力前の拒否の課金の扱いは未確認。未決事項7）。Haiku 5.5 にはサーバー側の fallbacks が無い
    2. `stop_reason == "max_tokens"` または `parsed_output is None` → status `failed`、detail `max_tokens` / `no_parsed_output`。usage は保存する
    3. それ以外 → status `ok`
- 費用: `usage.input_tokens` と `usage.output_tokens` から計算する。キャッシュは使わない。

```
PRICE_THRESHOLD_TOKENS = 100_000
入力 <= 100K: 入力 $0.10 / 出力 $0.50 per 1M tokens
入力 >  100K: 入力 $0.50 / 出力 $2.50 per 1M tokens
cost_usd = input_tokens * 入力単価 / 1e6 + output_tokens * 出力単価 / 1e6
```

単価・モデル ID はモジュール定数にする（設定項目にしない）。

## 入力画像とトークン数

skill の `shared/vision-coordinates.md` による。画像トークンは `ceil(幅/28) × ceil(高さ/28)`。Claude 4.7 以降のモデルは高解像度枠（長辺 2576px・4784 トークンまで）。

| 画像 | 画像トークン | 縮小 |
|---|---|---|
| 1920×1080（ローカルの camera1 composite_original で確認） | 69 × 39 = 2,691 | されない |
| 2560×1440 | 92 × 52 = 4,784 | 上限ちょうど。されない |
| 960×540 に縮小した場合 | 35 × 20 = 700 | － |

1件の見積もり（初回実行の usage で検算する）:
- 入力: 画像 2.7K〜4.8K + テキスト約 0.7K = 約 3.4K〜5.5K トークン → $0.00034〜0.00055
- 出力: thinking（effort low）と JSON で数百〜1K トークン → 〜$0.0005
- 1件 $0.001 以下、50件で $0.05 以下（150円/ドルで約8円以下）

確定上限: 出力は `max_tokens=4000` で打ち切られるので、出力の費用は1件 $0.002 以下。入力を約 5.5K とすると1件 $0.0026 以下、50件で約 $0.13（約20円）以下。

縮小は行わない。API の画像1枚のサイズ上限（5MB と理解しているが、このセッションでは出典を確認していない。未決事項8）を超えるファイルは送らず skipped（`image_too_large`）にする。composite_original は 1920 幅で約 0.4〜0.6MB（ローカルで確認）なので、通常は当たらない。

画像の決め方:
- `detections.composite_original_path` を使う。空なら skipped（`image_missing`）。マーカー付き `image_path` には切り替えない（プロンプトと合わなくなる）
- パスは `(DETECTIONS_DIR / composite_original_path).resolve()` が `DETECTIONS_DIR.resolve()` 配下かを確認する。外れたら skipped（`bad_path`）。ファイルが無ければ skipped（`image_missing`）

## 失敗の扱い

| 状況 | 動作 | 行を書くか | 次回の対象か |
|---|---|---|---|
| ok | 保存して次へ | 書く（usage あり） | 対象外 |
| `stop_reason == "refusal"` | refused で保存して次へ | 書く（usage あり） | 対象外 |
| `max_tokens` / `parsed_output is None` | failed で保存して次へ | 書く（usage あり） | 対象外 |
| 画像なし・bad_path・5MB超・未対応の拡張子 | skipped で保存して次へ | 書く（usage 0、cost 0） | 対象外 |
| `anthropic.AuthenticationError`（401） | 実行を止める。`aborted = "authentication_error"` | 書かない | 対象 |
| `anthropic.PermissionDeniedError`（403） | 実行を止める | 書かない | 対象 |
| `anthropic.RateLimitError`（429、SDK のリトライ後） | 実行を止める | 書かない | 対象 |
| `anthropic.APIStatusError` で status_code >= 500（529 含む） | 実行を止める | 書かない | 対象 |
| `anthropic.APIStatusError` のそれ以外（400 など、その件の問題） | failed（detail に `status_code` と型名）で保存して次へ | 書く（usage 0） | 対象外 |
| `anthropic.APIConnectionError`（`APITimeoutError` 含む） | 実行を止める | 書かない | 対象 |
| 処理中にオフにされた・キーを削除された | その件を保存してから止める（次の件の前に `is_active()` を見る）。`aborted = "disabled"` | その件は書く | 残りは対象 |
| DB 保存の失敗など想定外の例外 | 実行を止める。`aborted = "<型名>: <メッセージ>"[:200]` | － | 対象 |

- except 節の順は `AuthenticationError` → `PermissionDeniedError` → `RateLimitError` → `APIStatusError` → `APIConnectionError`（前の3つは `APIStatusError` の派生なので先に書く）。
- キーが誤っていても1件目で止まり、50件が failed で埋まることは無い。
- detail・ログに例外の文字列を出すときはキーを含まない（SDK の例外メッセージにキーは入らない。テストで確認する）。

## データ構造

### 新テーブル `detection_ai_judgements`

`detection_store._SCHEMA_SQL` に追加する（ALTER の仕組みが無いので最初から全列を持たせる）。

```sql
CREATE TABLE IF NOT EXISTS detection_ai_judgements (
    detection_id   TEXT PRIMARY KEY,
    run_id         TEXT NOT NULL,      -- 実行開始時刻 ISO 秒（例 2026-12-21T21:05:03）
    status         TEXT NOT NULL,      -- ok / refused / failed / skipped
    label          TEXT,               -- meteor / plane / bird / contrail / other（ok 以外は NULL）
    confidence     REAL,               -- 0〜1（ok 以外は NULL）
    reason         TEXT DEFAULT '',    -- 最大 200 文字
    detail         TEXT DEFAULT '',    -- 失敗・スキップの理由
    model          TEXT NOT NULL,      -- response.model（skipped は定数のモデル ID）
    prompt_version TEXT NOT NULL,      -- PROMPT_VERSION 定数
    input_tokens   INTEGER NOT NULL DEFAULT 0,
    output_tokens  INTEGER NOT NULL DEFAULT 0,
    cost_usd       REAL NOT NULL DEFAULT 0,  -- 保存時に確定したドル額
    judged_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_judge_run ON detection_ai_judgements(run_id);
```

- `INSERT OR IGNORE` で保存し、更新・削除はしない。検出を論理削除しても行は残るので、費用の累計は減らない。
- run_id はモジュールの Lock で二重起動を防いでいるので、秒単位の開始時刻で重複しない（同じ秒に2回起動された場合は同じ run_id になり、集計上1回にまとまるだけ）。

### 追加する `detection_store` 関数

| 関数 | 内容 |
|---|---|
| `list_ai_unjudged(db_path, limit)` | 対象の定義どおり。`id, camera, composite_original_path, raw_json` を新しい順に limit 件 |
| `count_ai_unjudged(db_path)` | 同じ条件の件数（status の `pending` 用） |
| `save_ai_judgement(db_path, row: dict)` | INSERT OR IGNORE して commit |
| `get_ai_judgements(db_path)` | `{detection_id: {status, label, confidence, reason, input_tokens, output_tokens, cost_usd}}` |
| `sum_ai_costs(db_path)` | 累計: `{count, input_tokens, output_tokens, cost_usd}` |
| `list_ai_runs(db_path, limit=20)` | `run_id` で GROUP BY。`run_id, count, ok, refused, failed, skipped, input_tokens, output_tokens, cost_usd, finished_at(MAX judged_at)` を新しい順 |

### 設定ファイル

| ファイル | 内容 | 権限 |
|---|---|---|
| `DETECTIONS_DIR/runtime_settings/ai_judge.json` | `{"enabled": false, "max_per_run": 50, "jpy_per_usd": 150}` | 0644（`inspection.json` と同じ） |
| `DETECTIONS_DIR/runtime_settings/ai_judge_key` | APIキーの文字列のみ | 0600 |

| 項目 | 既定値 | 範囲・検証 |
|---|---|---|
| `enabled` | `false` | bool のみ（`"true"` などの文字列は 400） |
| `max_per_run` | 50 | 1〜500 の整数（bool は弾く） |
| `jpy_per_usd` | 150 | 1〜1000 の有限の数値。既定値は目安で、設定画面で直す前提 |
| APIキー | なし | strip 後 20〜300 文字、空白・制御文字を含まない ASCII 印字可能文字 |

- 読み込みは `load_suspect_below` と同じ流儀: ファイルが無い・壊れている・範囲外なら既定値（項目ごと）。
- 書き込みは `save_suspect_below` と同じく mkstemp → `os.replace`。`ai_judge.json` は書き込み後 0644 に chmod する。キーファイルは mkstemp の 0600 のまま `os.replace` する。
- `_build_detections_payload` と同様に、設定はリクエストのたびに読む（キャッシュしない）。

## API

すべて `dashboard.py` に Flask ルートを足し、ハンドラは `dashboard_routes.py` に置く（検査と同じ形）。`Cache-Control: no-store` を付ける。

### POST /ai_judge/start

| 状況 | コード | 本文 |
|---|---|---|
| 開始した | 200 | `{"success": true, "started": true, "total": 50, "run_id": "2026-12-21T21:05:03"}` |
| 無効（トグルがオフ、またはキー未設定） | 403 | `{"success": false, "started": false, "error": "ai judge disabled"}` |
| 実行中 | 409 | `{"success": false, "started": false, "error": "ai judge already running", "total": n}` |
| 想定外 | 500 | `{"success": false, "error": "..."}` |

無効を 403 にした理由: 409 は「実行中」に使っており、状態の衝突ではなく機能が許可されていないことを表すため。キー未設定もオフと同じ 403 にする（ユーザー要件）。判定は `is_active()` で行う。対象0件のときは 200 で `total: 0`、スレッドはすぐ終わる。

### GET /ai_judge/status

```json
{
  "active": true, "enabled": true, "api_key_set": true,
  "running": false, "run_id": "2026-12-21T21:05:03",
  "total": 50, "done": 50, "ok": 47, "refused": 0, "failed": 1, "skipped": 2,
  "run_input_tokens": 231000, "run_output_tokens": 18000, "run_cost_usd": 0.0321,
  "aborted": null, "started_at": "...", "finished_at": "...",
  "pending": 812,
  "total_cost_usd": 0.0321, "total_judged": 50,
  "jpy_per_usd": 150
}
```

- `aborted` は止まった理由（`authentication_error` / `rate_limit` / `server_error` / `connection_error` / `permission_denied` / `disabled` / 例外文字列）。正常終了なら null。
- `active` は `is_active()` の値（`enabled` かつ `api_key_set`）。画面のボタン・状態・費用の出し分けは `active` だけを見る。`enabled`（トグルの値）と `api_key_set` は設定画面の表示用。
- 無効のときも 200 で返す（`active: false`）。

### GET /ai_judge/settings

```json
{
  "success": true, "active": false, "enabled": false,
  "api_key_set": true, "api_key_hint": "…a1b2",
  "max_per_run": 50, "default_max_per_run": 50,
  "jpy_per_usd": 150, "default_jpy_per_usd": 150,
  "model": "claude-haiku-5-5",
  "price_usd_per_mtok": {"input": 0.10, "output": 0.50, "input_over_100k": 0.50, "output_over_100k": 2.50}
}
```

キーの値は返さない。`api_key_hint` は末尾4文字のみ（未設定なら空文字）。

### POST /ai_judge/settings

- 本文は部分更新: `{"enabled"?, "max_per_run"?, "jpy_per_usd"?, "api_key"?, "clear_api_key"?}`
- `api_key` が無い・空文字 → キーは変えない。`clear_api_key: true` → キーファイルを消す（以後 `is_active()` は false。トグルの値は変えない）。
- 検証エラーは 400 `{"success": false, "error": "..."}`（エラー文にキーの値を入れない）。成功時は GET と同じ形。
- 保存後に `_refresh_detection_cache(force=True)` を呼ぶ（オン/オフで一覧の表示が変わるため）。
- ログには変更した項目名と、キーは「set / cleared」だけを出す。

### GET /ai_judge/runs

`{"success": true, "total": {count, input_tokens, output_tokens, cost_usd}, "runs": [...最大20件], "jpy_per_usd": 150}`。設定画面の実行履歴表に使う。オフでも返す（設定画面でオンに戻す前に費用を確認できるように）。

### 既存APIの変更

- `GET /detections`: `recent[].ai_judge` を追加。`is_active()` が true で判定行があれば `{status, label, confidence, reason, cost_usd, input_tokens, output_tokens}`、無効・未判定・手動録画は `null`。無効時はクエリもしない。
- `GET /detections_mtime`: `runtime_settings/ai_judge.json` の更新時刻も max に含める（`inspection.json` と同じ処理）。`POST /ai_judge/settings` はキーだけの変更・削除でも毎回 `ai_judge.json` を書き直すので、別タブでオン/オフやキーの設定・削除をしたときにも一覧が取り直される。キーファイルは見ない。
- `GET /image/...`: 解決後のパスが `DETECTIONS_DIR/runtime_settings/` 配下なら 404 にする。判定は `image_path.resolve().relative_to(detections_root).parts[0] == "runtime_settings"`（`./runtime_settings/...` のような迂回も resolve 後に判定するので塞がる）。カメラ設定の `camera{i}.json` も配信されなくなるが、`dashboard*.py` に `runtime_settings` を `/image` 経由で参照する箇所は無い（grep で確認済み）。`DETECTIONS_DIR` 配下のファイルを返すハンドラは `handle_image` だけ（`wfile.write(f.read` の他の1件は CHANGELOG の配信）なので、塞ぐのはここ1か所で足りる。

## 画面

### 最近の検出（`dashboard_templates.py`）

- `inspection-toolbar` に「AI判定」ボタンと状態表示を足す。status の `active` が false（トグルがオフ、またはキー未設定）のときはボタン・状態・累計を出さない。
- ページ読み込み時と、`applyDetectionData` で一覧を取り直したときに `GET /ai_judge/status` を1回呼び、表示を切り替える。実行中は3秒ごとにポーリングし、終わったら `/detections` を取り直す（WAL のため `/detections_mtime` では判定結果の書き込みを拾えない。検査と同じ扱い）。
- 状態表示: 実行中「AI判定中 12/50（$0.0081・約1.2円）」、終了後「今回 50件 $0.0321（約4.8円）/ 累計 $0.0321（約4.8円）/ 未判定 812件」。止まったときは理由を出す（例「APIキーが無効です」）。
- 検出カードに AI判定の欄を見える文字で出す（タッチ端末では `title` のツールチップが出ないため、`title` だけに頼らない）。
    - 1行目: 「AI: 飛行機 85%」
    - 2行目: reason（長い場合は CSS で2行に切り、タップで全文を開く `<details>` でもよい）
    - 3行目: 「$0.00068（約0.10円）・入力 4,612 / 出力 320」
    - status が ok 以外なら「AI: 判定できず（理由）」と費用（refused・failed でも費用は出す）
- `reason`・`detail` はモデルや例外が作る文字列なので、HTML に入れる前にエスケープする。テンプレートには今エスケープ関数が無い（grep で確認）ので、`&<>"'` を置き換える小さな関数を1つ足すか、DOM の `textContent` / `title` プロパティで設定する。どちらにするかは実装で決めてよいが、`innerHTML` のテンプレート文字列に生で埋めない。
- `detectionsKey`（3934行付近）に `ai_judge` の status・label・confidence を足す。足さないと判定後に再描画されない。
- 既知の小さな制約: 判定行が1件も無い状態で円レートだけを変えた場合、開いたままの一覧は status を取り直すまで旧レートで表示する（設定画面から戻ると再読み込みされるので実害は小さい）。
- 円はクライアントで `cost_usd × jpy_per_usd`（status から取得）で出す。円レートを変えたら設定画面で保存 → 一覧は次の status 取得で反映。

### 設定画面（`dashboard_templates_settings.py`）

`inspection_panel` の下にパネル「AI判定（Claude Haiku 5.5）」を足す。

- オン/オフのトグル（既定オフ）。オフでも保存済みの結果と費用は残ることを注記する
- トグルがオンでもキーが未設定なら、トグルの横に「APIキー未設定のため無効」と出す（`enabled && !api_key_set`）
- APIキー: `type="password"`、`autocomplete="off"`。現在の状態は「設定済み（…a1b2）」/「未設定」。「削除」ボタン（`clear_api_key`）
- 1回の上限件数、円換算レート、「保存」ボタン（検査パネルと同じく、この欄だけを保存）
- 単価の表示（定数の値）と、1件あたりの目安
- 累計の費用と、実行履歴の表（`GET /ai_judge/runs`。開始時刻・件数・ok/refused/failed/skipped・入力/出力トークン・ドル・円）

## 影響範囲

| ファイル | 変更種別 | 変更内容 |
|---|---|---|
| `dashboard_ai_judge.py` | 新規 | 定数（モデル ID・単価・既定値）、設定とキーの読み書き、`_call_claude`、`start` / `_worker` / `get_status`、Pydantic モデル `AiJudgement` |
| `detection_store.py` | 修正 | `detection_ai_judgements` テーブルとインデックス、関数6つ |
| `dashboard_routes.py` | 修正 | ハンドラ5つ、`_build_detections_payload` に `ai_judge`、`handle_detections_mtime` に設定ファイル、`handle_image` に `runtime_settings` の 404 |
| `dashboard.py` | 修正 | ルート5つ（`/ai_judge/start` POST、`/ai_judge/status` GET、`/ai_judge/settings` GET/POST、`/ai_judge/runs` GET） |
| `dashboard_templates.py` | 修正 | ボタン・状態表示・バッジ・ポーリング・`detectionsKey`・エスケープ |
| `dashboard_templates_settings.py` | 修正 | AI判定パネル |
| `requirements.txt` | 修正 | `anthropic>=2.23,<3`（CI の pytest と pip-audit が使う） |
| `requirements-docker.txt` | 修正 | `anthropic>=2.23,<3`。`Dockerfile`（カメラ）と `Dockerfile.dashboard` の両方がこのファイルを使うので、カメラのイメージにも入る（使わないが害はない。分けると Dockerfile の変更が増える） |
| `tests/test_dashboard_ai_judge.py` | 新規 | 下記テスト |
| `tests/test_detection_store.py` | 修正 | 新関数のテスト |
| `tests/test_dashboard_routes.py` | 修正 | 新APIと `/image` の 404 のテスト |
| `dashboard_config.py` | 修正（リリース時） | `VERSION` を 3.22.0 に（release-manager） |

変更しないもの: `dashboard_inspection.py`、`Dockerfile.dashboard`（`COPY dashboard*.py .` で新モジュールが入る）、変更禁止の検出コア3ファイル。`pydantic` は `anthropic` の依存として入るので requirements に書かない。

## 実装タスク

1. `requirements.txt` と `requirements-docker.txt` に `anthropic>=2.23,<3` を足す。仮想環境で `pip install` し、`anthropic.__version__` と `client.messages.parse` / `output_format` / `parsed_output` / 例外クラス5つ（`AuthenticationError` `PermissionDeniedError` `RateLimitError` `APIStatusError` `APIConnectionError`）が存在することを確かめる。
2. `detection_store.py` にテーブルと関数6つを足す。
3. `dashboard_ai_judge.py` を作る。
    - 設定: `load_settings(detections_dir)` / `save_settings(detections_dir, payload)`（部分更新と検証）、`load_api_key` / `save_api_key` / `clear_api_key`
    - `_call_claude`: 上の「Claude の呼び出し」どおり
    - `is_active(detections_dir)`: `load_settings()["enabled"] and load_api_key() is not None`。有効判定はこの関数だけで行う
    - `start(db_path, detections_dir)`: Lock 内で、実行中なら `(False, "running", total)`、`is_active()` が false なら `"disabled"` を返す。対象を `list_ai_unjudged(limit=max_per_run)` で取り、`_state` を初期化してスレッドを起動
    - `_worker`: 1件ごとに `is_active()` を見て無効なら止める → 画像を確認 → 呼ぶ → 保存 → `_state` を Lock 内で更新。`os.nice` と処理時間分の休止は入れない（CPU はほぼ使わずネットワーク待ちのため）
    - `get_status(db_path, detections_dir)`: `_state` の写しに `pending`・累計・`active`・`enabled`・`api_key_set`・`jpy_per_usd` を足す
4. `dashboard_routes.py` と `dashboard.py` に API を足す。`handle_image` に `runtime_settings` の 404 を入れる。
5. `dashboard_templates.py` と `dashboard_templates_settings.py` を変える。
6. テストを書き、コンテナ内で pytest を通す。flake8 を通す。
7. ドキュメントを改版する（下記）。

## テスト方針

API 呼び出しはすべてモックする（`dashboard_ai_judge` が使う `anthropic.Anthropic` を monkeypatch し、`messages.parse` が返す応答オブジェクトを `SimpleNamespace` で作る。例外は `anthropic` の例外クラスを `httpx2.Response` 付きで作るか、`_call_claude` 自体を差し替える）。

ユニット（`tests/test_dashboard_ai_judge.py`）:
- 費用計算: 100K 以下と超えの境界（100,000 / 100,001）
- ok: label・confidence（範囲外は丸め）・reason（200 文字で切る）・usage・cost_usd が保存される
- refusal → refused、usage と費用が保存される
- max_tokens / parsed_output None → failed、usage が保存される
- AuthenticationError → 実行が止まり行は書かれない。次回の対象に残る
- RateLimitError・APIStatusError(500/529)・APIConnectionError → 同上
- APIStatusError(400) → failed で保存して次の件へ進む
- 画像なし・`../` を含むパス・シンボリックリンクで外を指すパス・5MB 超・未対応拡張子 → skipped
- 二重起動 → running、無効 → disabled
- `is_active()` の4通り: トグル オン/オフ × キー あり/なし。true はオン かつ キーありの1通りだけ
- オン/オフ切り替え: オフで開始できない／実行中にオフにすると処理中の1件を保存して止まり `aborted == "disabled"`／オフでも行は消えない／オンに戻すと `/detections` に `ai_judge` が戻る
- キー未設定: トグルがオンでも開始は 403、status の `active` は false、`/detections` の `ai_judge` は null／実行中にキーを削除すると処理中の1件の後に止まる／キーを入れ直すと表示が戻る
- `PROMPT_VERSION` が行に保存される
- `max_per_run` 件で止まり、新しい順に処理される
- 設定の検証: bool・範囲外・文字列の数値・巨大な整数を弾く。ファイルが壊れていれば既定値
- キー: 保存後のファイル権限が 0600、`ai_judge.json` は 0644／GET に値が含まれず hint は末尾4文字／空文字の POST でキーが変わらない／`clear_api_key` で消える／保存・失敗時のログ（caplog）と例外の detail にキー文字列が含まれない

ストア（`tests/test_detection_store.py`）:
- 対象条件（削除済みは除く、ラベル付きは含む、判定済みは除く）
- 同じ detection_id の2回目の保存は無視され、費用が変わらない
- 累計・実行ごとの集計値

ルート（`tests/test_dashboard_routes.py`）:
- 新API の各ステータスコードと本文（無効時の start は、オフでもキー未設定でも 403 と同じ本文）
- `POST /ai_judge/settings` の後に `/detections_mtime` が進む（キーだけの変更・削除でも）
- `/detections` の `ai_judge`（オン/オフ/未判定/手動録画）
- `GET /image/runtime_settings/ai_judge_key` と `GET /image/./runtime_settings/ai_judge.json` 相当が 404、通常の画像は 200 のまま

手動確認（greeng4）:
- キーを入れずにオン → 設定画面に「APIキー未設定のため無効」、一覧に「AI判定」ボタンが出ない
- 上限を 5 件にして1回実行し、usage の入力トークンが見積もり（1件 3.4K〜5.5K）と合うか、Anthropic Console の使用量と金額が合うか確かめる
- `composite_original` の画像サイズと `raw_json` の座標が同じ座標系か（2560 幅のカメラ1台で、座標が画像内に収まり光跡の位置と合うか）を確かめる
- 結果を人のラベルと見比べる。オフにしてボタン・バッジ・費用が消え、オンで戻ることを確かめる

コンテナ内テスト: dashboard イメージには `tests/` が入らないため、検査機能のときと同じ方法（ソースをマウントして pytest）で回す。

## ドキュメント更新が必要なファイル

- `documents/API_REFERENCE.md`: バージョン履歴に v3.22.0 の新規・変更を追記。エンドポイント一覧表に5行。`POST /ai_judge/start`（403/400/409 を明記）、`GET /ai_judge/status`、`GET/POST /ai_judge/settings`、`GET /ai_judge/runs` の節。`recent[].ai_judge` のフィールド説明。`/detections_mtime` の説明に `ai_judge.json`。`/image` が `runtime_settings/` 配下を 404 にすること
- `documents/ARCHITECTURE.md`: コンポーネント図に `dashboard_ai_judge.py` のノード。「設計のポイント」に §10「AI判定（Claude Haiku 5.5）」を追加（スレッド・対象・失敗の扱い・費用の確定方法・オン/オフ）とシーケンス図。API 仕様の列挙と関連ファイルに追記
- `documents/CONFIGURATION_GUIDE.md`: 検査の節の後に AI判定の設定（`enabled` / `max_per_run` / `jpy_per_usd` / キー、保存先と権限、既定値）
- `documents/DETECTION_STORE.md`: `detection_ai_judgements` テーブルと関数、行を更新・削除しない理由
- `documents/OPERATIONS_GUIDE.md`: 使い方（キー入力 → オン → 実行）、費用の見方、止まったときの対処（キー無効・レート制限）、オフにしてもデータが残ること
- `documents/SECURITY.md`: キーの保存（平文・0600・ローカル限定運用で了承済み）、GET で返さない・ログに出さない、`/image` の `runtime_settings` 遮断、判定理由の HTML エスケープ、検出画像が外部（Anthropic）に送られること
- `documents/DOCKER_ARCHITECTURE.md`: `requirements-docker.txt` に `anthropic` が加わり、カメラと dashboard の両イメージに入ること

## セキュリティ・互換性・その他の考慮事項

- **キーの漏えい経路**: `/image` 経由の読み出しを塞ぐ（上記）。GET で返さない。ログ・detail・エラー応答に出さない。0600。設定画面からの送信は LAN 内の平文 HTTP（ローカル限定運用の前提で了承済み）。
- **外部送信**: 有効にすると検出画像（夜空と、写り込む家屋・地上の明かり）が Anthropic に送られる。既定オフで、設定画面に明記する。
- **XSS**: `reason` / `detail` はエスケープしてから表示する。
- **パストラバーサル**: 画像パスは resolve() 後に `DETECTIONS_DIR` 配下か確認する（検査と同じ）。
- **費用の上限**: 1回 `max_per_run` 件（最大 500）。見積もりで 50 件 $0.05 以下。総額の上限機能は作らない（ユーザー要件に無い）。
- **後方互換**: 既存APIは `ai_judge` フィールドの追加のみ。既存テーブルは変えない。`/image` で `runtime_settings/` 配下が 404 になるのが唯一の挙動変更。
- **CPU**: 判定はネットワーク待ちが主で、画像は base64 にするだけ。デコードしないので greeng4 の CPU への影響は小さい。
- **デプロイ（greeng4）**: `anthropic` を追加するため dashboard（と、同じ requirements を使うカメラ）のイメージ再ビルドが必須。リリースは Git 経由で release-manager の手順に従う。`./meteor-docker.sh rebuild` は `docker compose build --no-cache` で全イメージを作り直すので、カメラも再起動される。検出の時間帯を避けて行う。デプロイ後、機能は既定オフのまま上がるので、設定画面でキーを入れてオンにするまで API は呼ばれない。

## オープンクエスチョン

1. **対象にラベル付きの検出を含めるか**（要ユーザー確認、実装前に決める）: 本設計は「未削除・AI未判定ならラベル有無を問わず」とした。人のラベルと比べて精度を確かめられるが、その分の費用がかかる。「未ラベルだけ」にするなら WHERE 句1行の違い。
2. **円換算レートの既定値**: 150 円/ドルとした（目安。2026-12 時点の実勢は未確認）。設定画面で直す前提。
3. **`composite_original` と `raw_json` 座標の座標系の一致**: ローカルでは画像が 1920×1080 だったが、greeng4 の 2560 幅のカメラで座標が画像の画素と一致するかは未確認。合わなければ座標の文を省くか換算する（手動確認で判定）。
4. **Haiku 5.5 が高解像度枠（4784 トークン）に入るか**: skill の表では「Claude 4.7 以降」が高解像度枠。初回実行の `input_tokens` で確かめる。標準枠なら API 側で縮小され、トークンは約 1.6K になる。
5. **プロンプトの文言と contrail の定義**: 過去の調査で「飛行機雲」とされたものの多くが航行灯だったため、plane と contrail の区別をどう書くかは初回の結果を見て調整する。
6. **SDK バージョン**: 依頼文の「1.x」に対し最新は 2.23.0。2.x で設計した。1.x に固定したい事情があれば知らせてほしい（2.x での `messages.parse` の挙動は実装タスク1で確かめる）。
7. **refusal の課金**: 出力前に拒否された場合の課金の扱いは確認していない。usage が返ればその値で費用を記録する。Console の請求額と食い違えば計算を直す。
8. **画像のサイズ上限**: 5MB と理解しているが、このセッションでは公式の記載を確認していない。実装時に公式ドキュメントで確かめて定数を決める。
9. **プロンプト変更時の再判定**: 判定済みは再判定しない設計。プロンプトを直して全件をやり直したくなったときの手段（行を手で消す以外）は作っていない。必要になったら別途設計する。
