# 実装仕様書: Claude Haiku 5.5 による検出画像のAI判定

- 作成日: 2026-12-21
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要望（2026-12-21 会話）「Haiku で試す・WebUI にコストを表示・機能をオンオフできる」
- 関連設計書: [documents/designs/2026-12-21-haiku-ai-judgement.md](../designs/2026-12-21-haiku-ai-judgement.md)
- 関連Issue / PR: なし（未コミット）

## 概要

「最近の検出」の「AI判定」ボタンで、未削除・AI未判定の検出（ラベル付きを含む）の比較明合成画像を Claude Haiku 5.5（`claude-haiku-5-5`）に送り、種別を判定させる機能を追加した。結果と費用は新テーブル `detection_ai_judgements` に1件1行で保存し、累計・実行ごと・1件ごとの費用をドルと円で WebUI に表示する。機能は設定画面でオン/オフでき（既定オフ）、APIキー未設定ならオフ扱い。あわせて `/image` で `runtime_settings/` 配下を 404 にした。

## 変更ファイル一覧

| ファイル | 変更種別 | 変更内容 |
|---|---|---|
| `dashboard_ai_judge.py` | 追加 | 定数（モデル ID・単価・既定値）、設定とキーの読み書き・検証、`is_active`、`compute_cost_usd`、`_call_claude`、`_judge_target`、`start` / `_worker` / `get_status`、Pydantic モデル `AiJudgement` |
| `detection_store.py` | 修正 | `detection_ai_judgements` テーブルとインデックス、関数6つ（`list_ai_unjudged` `count_ai_unjudged` `save_ai_judgement` `get_ai_judgements` `sum_ai_costs` `list_ai_runs`） |
| `dashboard_routes.py` | 修正 | ハンドラ5つ（+ JSON 応答の小関数 `_send_json`、設定の応答本文 `_ai_judge_settings_body`）、`_build_detections_payload` に `ai_judge`、`handle_detections_mtime` に `ai_judge.json`、`handle_image` に `runtime_settings` の 404 |
| `dashboard.py` | 修正 | ルート5つ（`/ai_judge/start` POST、`/ai_judge/status` GET、`/ai_judge/settings` GET/POST、`/ai_judge/runs` GET） |
| `dashboard_templates.py` | 修正 | 「AI判定」ボタンと状態表示、検出カードの判定・理由・費用の欄、`escapeHtml`、ポーリング、`detectionsKey` に `ai_judge` |
| `dashboard_templates_settings.py` | 修正 | 「AI判定（Claude Haiku 5.5）」パネル（トグル・キー入力/削除・上限件数・円レート・単価・累計・実行履歴表） |
| `requirements.txt` / `requirements-docker.txt` | 修正 | `anthropic>=2.23,<3` |
| `tests/test_dashboard_ai_judge.py` | 追加 | 63件（是正後 71件） |
| `tests/test_detection_store.py` | 修正 | `TestAiJudgements`（4件） |
| `tests/test_dashboard_routes.py` | 修正 | AI判定の API・`/detections`・`/detections_mtime`・`/image` の 404（計28件、是正後 34件） |
| `documents/API_REFERENCE.md` | 修正 | v3.22.0 の履歴、エンドポイント一覧5行、5エンドポイントの節、`recent[].ai_judge`、`/detections_mtime`、`/image` の 404 |
| `documents/ARCHITECTURE.md` | 修正 | コンポーネント図に `dashboard_ai_judge.py` と Claude API、§10 とシーケンス図、API 列挙と関連ファイル |
| `documents/CONFIGURATION_GUIDE.md` | 修正 | AI判定の設定の節 |
| `documents/DETECTION_STORE.md` | 修正 | `detection_ai_judgements` テーブルと関数6つ |
| `documents/OPERATIONS_GUIDE.md` | 修正 | 使い方・対象・費用の見方・止まったときの対処・オフにしたとき |
| `documents/SECURITY.md` | 修正 | パストラバーサル対策の項目2つ、「AI判定の APIキーと外部送信」の節 |
| `documents/DOCKER_ARCHITECTURE.md` | 修正 | `requirements-docker.txt` が両イメージ共通で `anthropic` が入ること |

`dashboard_config.py` の `VERSION`（3.22.0）はリリース時に release-manager が更新する（設計どおり未変更）。

## 実装の詳細

### dashboard_ai_judge.py

- 有効判定は `is_active(detections_dir)` = `load_settings()["enabled"] and load_api_key() is not None` の1か所。開始（`start`）、1件ごとの読み直し（`_worker`）、`get_status` の `active`、`/detections` の出し分け、設定 API の `active` はすべてこれを呼ぶ。
- 設定: `load_settings` は項目ごとに検証し、無い・壊れている・範囲外なら既定値。`save_settings(detections_dir, payload)` は部分更新で、全項目を先に検証してから書く（1つでも不正なら何も書かない）。`api_key` の空文字は「変更しない」、`clear_api_key: true` でキーファイルを消す（トグルは変えない）。両方の同時指定は 400。キーだけの変更でも `ai_judge.json` を書き直す（`/detections_mtime` 用）。
- 書き込みは mkstemp → `os.replace`。`ai_judge.json` は 0644 に chmod、キーファイルは mkstemp の 0600 のまま。共通の書き込み処理を `_write_file` にまとめた（2ファイルで使うため）。
- 呼び出し（是正後）: `client.messages.create(model="claude-haiku-5-5", max_tokens=4000, output_config={"effort": "low", "format": {"type": "json_schema", "schema": anthropic.transform_schema(AiJudgement)}}, system=..., messages=[image, text])`。`thinking` / `budget_tokens` は指定しない。クライアントは実行ごとに `anthropic.Anthropic(api_key=..., timeout=60.0)`。リトライは SDK 既定（2回）。
- 応答の確認順（是正後）: usage を先に取る → `stop_reason == "refusal"` → refused、`max_tokens` → failed、最初の text ブロック（無ければ空文字）を `AiJudgement.model_validate_json` で検証し、`ValidationError` なら failed / `invalid_output`、それ以外 → ok（confidence は 0〜1 に丸め、reason は200文字で切る）。どの場合も usage の費用を保存する。
- 例外の順（是正後）: `AuthenticationError` → `PermissionDeniedError` → `RateLimitError` → `(BadRequestError, ContentTooLargeError)`（400・413、failed で次へ）→ `APIStatusError`（>=500 は `server_error`、それ以外の 4xx は `api_error_<番号>` で停止）→ `APIConnectionError`（`APITimeoutError` 含む）。停止系は行を書かない。それ以外の例外（DB 保存の失敗など）は外側で捕まえて `aborted = "型: メッセージ"[:200]`。
- 400・413 の detail は `"<型名> <status_code>: <api_message>"[:200]`。例外の文字列そのものは使わない。
- 画像: `composite_original_path` を `resolve()` し `DETECTIONS_DIR` 配下か確認（`bad_path`）、無ければ `image_missing`、拡張子が jpg/jpeg/png 以外は `unsupported_type`、base64 後のサイズ（`(size + 2) // 3 * 4`）が 10,000,000 バイトを超えれば `image_too_large`。縮小はしない。
- `os.nice` と休止は入れない（設計どおり。ネットワーク待ちが主のため）。

### detection_store.py

設計どおり。`_AI_UNJUDGED_WHERE` は `deleted = 0 AND j.detection_id IS NULL`（ラベル付きを含む。検査の `_UNINSPECTED_WHERE` は流用しない）。`get_ai_judgements` の値には設計の項目に `detail` を足した（画面の「判定できず（理由）」に使うため）。

### dashboard_routes.py

- `handle_image`（是正後）: 既存の「DETECTIONS_DIR の外」チェックの後に、解決後のパスの先頭要素 `detections_root / parts[0]` と `detections_root / "runtime_settings"` が両方存在し、`os.path.samefile` で同じ実体なら 404。名前の比較をやめたので、大文字小文字を区別しない FS での `Runtime_Settings`・`runtime_ſettings`（U+017F）も塞がる。片方が無いときは比べない（`runtime_settings` が無い環境で `samefile` の `FileNotFoundError` により全画像が 404 になるのを避けるため）。
- 新ハンドラはすべて `Cache-Control: no-store`。設定 POST のログは変更した項目名と `api_key=set` / `api_key=cleared` だけ。

### dashboard_templates.py

- 状態表示・ボタンは `#ai-judge-main`（既定 `display:none`）。`/ai_judge/status` の `active` が false なら隠す。読み込み時と、`updateDetections` が `/detections` を取得するたびに status を1回取る（実行中のポーリング中は取り直さない）。`detectionsKey` の比較より前に呼ぶので、別タブでオンにした・キーを入れた・円レートを変えたが一覧の中身は変わらない場合も、`ai_judge.json` の mtime の変化 → `/detections` の取得 → status の取得でボタンと費用の表示が追従する（Playwright で確認）。実行中は3秒ごとにポーリングし、終わったら `/detections` を取り直す。
- 円レートは status から取る。レートが変わったら、判定のある一覧を描き直す。設計の「既知の小さな制約」は、一覧の更新確認（`/detections_mtime`）が動いている間は解消した。更新確認が止まる時間帯（`ENABLE_TIME_WINDOW` 有効時の検出時間帯の外・バックグラウンド中）は、検査のしきい値と同じく再読み込みまで旧表示のまま。
- カードの欄は `reason` / `detail` を `escapeHtml` に通してから `innerHTML` に入れる。理由は CSS で2行に切り、タップで全文。
- `detectionsKey` の `ai_judge` 部分は `auto_suspect` の前に入れた。既存テスト `test_render_dashboard_includes_inspection_ui` がキー末尾の `|${d.auto_suspect ? 1 : 0}|${d.labeled ? 1 : 0}\`` を確かめており、テストを変えずに済ませるため。

### dashboard_templates_settings.py

検査パネルの下に追加。実行履歴の表は `textContent` で組み立てる（エスケープ不要にするため）。キー入力は `type="password"` `autocomplete="off"`、保存後に入力欄を空にする。

## テスト結果

| テストコマンド | 結果 |
|---|---|
| `docker compose run -T --rm --no-deps -v "$PWD":/src -w /src dashboard sh -c "pip install -q pytest; pytest -q -p no:cacheprovider"`（変更前の基準） | 419 passed, 3 failed |
| `docker compose build dashboard`（`anthropic` 2.23.0 入りに再ビルド。コンテナは Python 3.11.18） | 成功 |
| 同上の全テスト（変更後） | 514 passed, 3 failed（変更前と同じ3件: `test_create_app_go2rtc_asset_proxy`、`test_dashboard_config_reads_stream_settings`、`test_generate_compose_mask_path_failure`） |
| 同上で `tests/test_dashboard_ai_judge.py tests/test_detection_store.py tests/test_dashboard_routes.py tests/test_dashboard_templates.py tests/test_dashboard_templates_settings.py tests/test_dashboard_app.py` | 238 passed, 1 failed（既知の `test_create_app_go2rtc_asset_proxy`） |
| `flake8 .`（ホストの `.venv`） | 指摘なし |
| `bandit --recursive --skip B104,B310,B324,B603,B607,B608 --severity-level medium --confidence-level medium --exclude ./.venv,./.claude .`（CI と同じ引数。scratchpad の venv） | Medium 0 / High 0 |
| `pip-audit -r requirements.txt`（CI と同じ。dashboard コンテナの Python 3.11 内） | No known vulnerabilities found |
| Flask テストクライアント（`dashboard.create_app().test_client()`、コンテナ内、scratchpad の一時スクリプト。`DETECTIONS_DIR` と `_db_path` を一時ディレクトリに差し替え、開始は無効時のみ） | `GET /ai_judge/status|settings|runs` 200・no-store、`POST /ai_judge/settings` 200（本文にキーなし）・不正 JSON 400、`POST /ai_judge/start` はオフでもキー未設定でも 403、`/image/runtime_settings/ai_judge_key`・`ai_judge.json`・`camera1/../`・`camera1/%2E%2E/`・`./` の5形式すべて 404（本文空）、通常画像 200 |
| Playwright（scratchpad の playwright-core + キャッシュ済み Chromium。両ページを `render_*_html` で生成し、API をモック） | JS エラーなし。ボタンの出し分け・実行中/停止の表示・カードの費用表示・`reason` の `<img onerror>` がエスケープされること・設定画面の保存/キー削除/入力検証を確認 |

テストで実際の Anthropic API は呼んでいない。`TestRealClient` は本物の SDK を `httpx2.MockTransport` で動かし、送信本文（`model`・`max_tokens`・`output_config.effort` と `format`・画像ブロック・座標の文）と、応答の text・`usage` の読み取り（是正前は `parsed_output`）、401 の例外対応を確かめている。DEBUG ログにキーが出ないことの確認は SDK のロガー（`Request options` など）までで、モックトランスポートが接続層を通らないため httpx2 / httpcore の接続層のログは確かめていない。

## 設計からの逸脱とその理由

1. **（是正で解消）`pydantic.ValidationError` を捕まえて failed（`invalid_output`）にした**: 以下は第1回レビュー前の記述。是正後は `messages.create()` + `transform_schema` + 自前の `model_validate_json` に変え、`invalid_output` と本文付きの拒否でも usage を記録する（末尾の「レビュー指摘の是正」参照）。当初の記述: SDK 2.23.0 の `messages.parse()` は post_parser で `TypeAdapter.validate_json(text)` を無条件に呼ぶ（`anthropic/lib/_parse/_response.py`）。応答が途中で切れた JSON だと、`stop_reason` を見る前に `parse()` の中で `ValidationError` が上がる。設計の想定（`max_tokens` → failed）だけだと「想定外の例外 → 実行停止・行なし」に落ち、同じ検出が毎回再送されて課金され続ける。このとき usage を取れないため、その行の `input_tokens` / `output_tokens` / `cost_usd` は 0 になる（実際には課金されている）。この経路に入るのは次の2つ。
    - `max_tokens` で JSON が途中で切れた応答（`stop_reason == "max_tokens"` の判定より前に例外になる。出力 4000 トークン分、最大 $0.002 が記録から漏れる。`TestRealClient::test_truncated_json_becomes_failed` で再現）
    - JSON でない本文を伴う拒否（`refusal` の判定より前に例外になり、`refused` ではなく `failed` / `invalid_output` になる）

    usage を残すには生の応答を先に読む必要があるが、SDK 2.23.0 の `messages.with_raw_response` には `parse` が無く（`MessagesWithRawResponse` に属性なし。確認済み）、数行では書けないため見送った。
2. **画像の上限を 5MB から「base64 後 10MB」に変更**: 公式の Vision ページ（https://platform.claude.com/docs/en/build-with-claude/vision 、"Image limits and costs"）に「10 MB (base64-encoded) on the Claude API」とある。設計のオープンクエスチョン8の解決。比較は base64 後の長さで行う。
3. **`get_ai_judgements` と `/detections` の `ai_judge` に `detail` を追加**: 画面の「AI: 判定できず（理由）」に理由が要るため。
4. **`clear_api_key` と `api_key` の同時指定を 400 にした**: どちらを優先するか曖昧なため。
5. **SDK 2.x はキーを `authorization: Bearer` ヘッダーで送る**（`x-api-key` ではない）。テストはこれに合わせた。挙動の変更ではない。
6. **`detectionsKey` 内の位置**: 上記のとおり既存テストを変えないため `auto_suspect` の前に置いた。
7. **`/image` の判定を名前比較から実体の同一性（`os.path.samefile`）に変えた**: 設計の判定式は `parts[0] == "runtime_settings"`。第1回では `.lower()` を足したが、APFS（macOS、Docker Desktop の bind mount）は `ſ`（U+017F）を `s` と同じに扱い、`'ſ'.lower() == 'ſ'` なので抜けた（レビューの実測）。是正で inode の比較にした。
8. **テストの実行方法**: 指示の `docker compose run --rm <camera名> pytest -q` ではなく、設計書と過去の仕様書（2026-12-04 / 2026-12-05）と同じく dashboard イメージにソースをマウントして実行した（`docker compose run -T --rm --no-deps -v "$PWD":/src -w /src dashboard sh -c "pip install -q pytest; pytest -q -p no:cacheprovider"`）。dashboard イメージには `tests/` が入らず、AI判定は dashboard コンテナで動くため。
9. **status の円レート変化時の取り直し位置**: 設計は「`applyDetectionData` で一覧を取り直したとき」に status を取るとしていたが、一覧の中身が変わらないと `applyDetectionData` が呼ばれず、別タブでのオン/オフが伝わらなかった。`updateDetections` の取得直後（キー比較の前）に移した。

## 残課題・既知の制限

- （是正で解消）`invalid_output` の行が費用 0 になる件は、`create()` + 自前の検証に変えて解消した。
- 初回の実呼び出しで、パラメータ（`output_config.effort` など）が 400 で弾かれると（是正後、モデル ID の誤りは 404 で行を書かずに止まる）、その回の対象は最大 `max_per_run` 件すべてが failed で記録され、再判定されない（設計どおりの挙動）。greeng4 での初回は上限を 5 件程度に下げて試すこと。戻す手順（run_id 指定で failed の行を削除）は OPERATIONS_GUIDE に追記した。
- タイムアウト（SDK のリトライ込みで最大3回送る）・結果の保存の失敗・SDK の想定外の例外では、課金されても行が残らない。画面の費用は Console の使用量より少なく出ることがある（OPERATIONS_GUIDE に記載。レビューの nit、コードは変えていない）。
- refusal・max_tokens の課金の扱い、Haiku 5.5 が高解像度枠に入るか、`composite_original` と `raw_json` 座標の座標系の一致は、設計のオープンクエスチョン3・4・7のとおり greeng4 での手動確認待ち。
- 円換算レートの既定値 150 は目安（実勢は未確認）。
- 費用の総額上限の機能は無い（要件外）。
- `tests/test_dashboard_app.py` には AI判定のルートのテストが無い（設計の変更ファイル一覧に無いため足していない）。Flask 経由の動作は上記の一時スクリプトで確かめただけで、恒久的なテストにはなっていない。
- 作業の副作用: ホストの `.venv` に `anthropic` 2.23.0 を入れた。ローカルの `meteo-dashboard` イメージを `docker compose build dashboard` で作り直した（カメラのイメージは作り直していない）。本番 greeng4 には触れていない。

## reviewerへの引き継ぎ事項

- `dashboard_ai_judge._worker` の例外の順と、停止系で行を書かないこと（次回の対象に残る）。
- `handle_image` の `runtime_settings` 判定（是正後は `resolve()` 後の先頭要素と `runtime_settings` の `os.path.samefile`）。`tests/test_dashboard_routes.py::test_handle_image_refuses_runtime_settings` の11パターン（是正前は6）と `test_handle_image_refuses_runtime_settings_by_identity`。
- キーが GET・ログ・detail・エラー文に出ないこと（`test_key_not_in_logs_or_details`、`test_401_stops_run`、`test_handle_ai_judge_settings_get_hides_key`）。
- 画面で `reason` / `detail` を必ず `escapeHtml` に通していること（`renderAiJudgeBox`）。
- 新機能・セキュリティ関連の変更なので、CLAUDE.md の基準ではレビュー必要。

## レビュー指摘の是正（2026-12-21、第1回レビュー documents/reviews/2026-12-21-haiku-ai-judgement.md への対応）

### 変更点

| 指摘 | ファイル | 内容 |
|---|---|---|
| must-fix | `dashboard_ai_judge.py:344-349` | 件ごとの failed にするのは `anthropic.BadRequestError`（400）・`anthropic.ContentTooLargeError`（413）だけにした（SDK 2.23.0 の `_exceptions.py` でクラス名を確認）。それ以外の `APIStatusError` は行を書かずに止め、`aborted` は 5xx が `server_error`、4xx が `api_error_<番号>`（402 → `api_error_402` など） |
| must-fix | `dashboard_templates.py:3965-3966` | `aiJudgeAbortedTexts` に `api_error_402`（クレジット不足）・`api_error_404`（モデルを使えない）。ほかの番号は既存の「AI判定が途中で止まりました（api_error_409）」の表示になる |
| should-fix 1 | `dashboard_routes.py:812-821` | `/image` の `runtime_settings` 除外を `os.path.samefile`（両方存在するときだけ比べる）に変更 |
| should-fix 2 | `dashboard_ai_judge.py:220-241`, `253-286` | `messages.parse()` をやめ `messages.create(output_config={"effort": "low", "format": {"type": "json_schema", "schema": anthropic.transform_schema(AiJudgement)}})`。usage → refusal → max_tokens → text ブロックを `model_validate_json` の順。`ValidationError` は usage 付きの `invalid_output`。`no_parsed_output` は `invalid_output` に統合（本文の text が無い場合も空文字の検証失敗になる） |
| should-fix 3 / nit | `documents/OPERATIONS_GUIDE.md` | 「止まったとき」に 402・404・その他 4xx の行、400・413 は止まらないこと、「失敗で確定した検出を再判定に戻す」（`docker exec -i meteor-dashboard python3 -` で `run_id` と `status = 'failed'` を指定して DELETE。費用記録も消える・400/413 は課金なし・`max_tokens`/`invalid_output` は課金済み）、「費用の見方」の課金対象の書き分けと Console より少なく出ること |
| nit | `documents/SECURITY.md` | 「AI判定の APIキーと外部送信」に CSRF 対策なしの1行。`/image/` の節を実体比較の記述に |
| should-fix 1 | `documents/API_REFERENCE.md`, `documents/CONFIGURATION_GUIDE.md` | `/image` の warning・キーの保存先の記述を実体比較に合わせた。API_REFERENCE の `aborted` に `api_error_<番号>` |
| should-fix 2 に伴う | `documents/ARCHITECTURE.md`（§10 の呼び出し・失敗の扱い・シーケンス図）, `documents/DETECTION_STORE.md`（`detail`・トークン列） | 依頼の列挙外だが、`parse()` / `no_parsed_output` / 「`invalid_output` は 0」の記述が実装と食い違うため最小限直した。設計書は変えていない |

### 追加・変更したテスト

- `tests/test_dashboard_ai_judge.py`（63 → 71件）: `test_stopping_errors_write_no_row` に `PaymentRequiredError(402)`・`NotFoundError(404)`（修正前に2件とも失敗することを確認済み）。`test_bad_request_is_failed_and_continues` を 400・413 でパラメータ化。`test_failed_saved_with_usage` を max_tokens / 本文なし / 切れた JSON / 未知のラベルの4つにし、usage と費用が記録されることを確認（旧 `test_invalid_output_from_parse_is_failed` は削除）。`test_refusal_saved_with_usage` は JSON でない拒否文で。`TestRealClient`: 送信する `format` が `transform_schema(AiJudgement)` と一致、`test_usage_recorded_for_unusable_output`（MockTransport で max_tokens・本文付き拒否・本文なし拒否・end_turn の壊れた JSON、いずれも usage 3500/4000 を記録）、`test_thinking_block_before_text`。モックの `_response` は `content` の text ブロックを返す形に変えた。
- `tests/test_dashboard_routes.py`: `test_handle_image_refuses_runtime_settings` に `Runtime_Settings`・`RUNTIME_SETTINGS`・`runtime_%C5%BFettings`・`camera1/link`（`../runtime_settings` へのリンク）・`camera1/k.jpg`（キーファイルへのリンク）の5パターン。`test_handle_image_refuses_runtime_settings_by_identity`（`runtime_settings` が `real_settings` へのリンクのとき `/image/real_settings/ai_judge_key` が 404、かつ他の画像は 200。名前比較では通らないことを FS によらず確かめる）。
- 大文字と `ſ` のパターンはコンテナの tmp（大文字小文字を区別する）では修正前でも 404 になる。ホストの `.venv`（macOS APFS）で、旧判定（`.lower()`）に一時的に戻して `ſ` と identity の2件が失敗し、新判定で通ることを確認した。

### テスト結果（是正後）

| テストコマンド | 結果 |
|---|---|
| `docker compose run -T --rm --no-deps -v "$PWD":/src -w /src dashboard sh -c "pip install -q pytest; pytest -q -p no:cacheprovider"` | 528 passed, 3 failed（既知の3件のみ: `test_create_app_go2rtc_asset_proxy`、`test_dashboard_config_reads_stream_settings`、`test_generate_compose_mask_path_failure`） |
| ホスト `.venv`（macOS APFS）で `pytest tests/test_dashboard_routes.py -k handle_image` | 13 passed（旧判定に戻すと2 failed） |
| dashboard コンテナで、scratchpad のディレクトリを Docker Desktop の bind mount（`-v <scratchpad>/bt_mount:/bt`）にして `pytest tests/test_dashboard_routes.py -k handle_image --basetemp=/bt/run1` | 13 passed（旧判定に戻すと `ſ` と identity の2 failed。bind mount 上でも名前比較は抜け、`samefile` で塞がることを確認） |
| `flake8 . --extend-exclude .reviewprobe`（`--exclude` は `.flake8` の exclude を置き換え、`.claude`・`brag-output`・`masks` の既存の指摘が出るため `--extend-exclude` にした） | 指摘なし |
| OPERATIONS_GUIDE の削除手順の SQL（scratchpad の一時 DB、failed 2件・ok 1件） | 2件削除、`count_ai_unjudged` が 0 → 2 に戻り、ok の行は残る |

実 API は呼んでいない。greeng4 には触れていない。
