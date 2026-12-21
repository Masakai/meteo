# レビュー報告書: Claude Haiku 5.5 による検出画像のAI判定（是正後の再レビュー）

- 作成日: 2026-12-21
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要望（2026-12-21 会話）「Haiku で試す・WebUI にコストを表示・機能をオンオフできる・APIキー未設定はオフ扱い・ラベル付きも対象」
- 関連実装仕様書: documents/specs/2026-12-21-haiku-ai-judgement.md（末尾「レビュー指摘の是正」）
- 関連設計書: documents/designs/2026-12-21-haiku-ai-judgement.md
- 前回の報告書: documents/reviews/2026-12-21-haiku-ai-judgement.md（第1回、要修正）
- 関連Issue / PR: なし（未コミット）
- レビュー回数: 第2回

## レビュー対象

第1回の指摘4件（must-fix 1、should-fix 3）と、指定された nit 2件（SECURITY.md の CSRF の記載、OPERATIONS_GUIDE の費用が少なく出ることの注記）の是正。

- `dashboard_ai_judge.py:220-286`（`messages.create` + `transform_schema`、判定の順）、`:344-349`（例外の分類）
- `dashboard_routes.py:812-821`（`/image` の `os.path.samefile`）
- `dashboard_templates.py:3965-3966`（`api_error_402` / `api_error_404` の表示）
- `tests/test_dashboard_ai_judge.py`（71件）、`tests/test_dashboard_routes.py`（`handle_image` 13件）
- `documents/OPERATIONS_GUIDE.md`、`SECURITY.md`、`API_REFERENCE.md`、`CONFIGURATION_GUIDE.md`、`ARCHITECTURE.md`、`DETECTION_STORE.md`、仕様書

## 確認方法

- コンテナ内の全テスト（`docker compose run -T --rm --no-deps -v "$PWD":/src -w /src dashboard sh -c "pip install -q pytest; pytest -q -p no:cacheprovider --ignore=.reviewprobe"`）→ **528 passed / 3 failed**（既知の3件のみ: `test_create_app_go2rtc_asset_proxy`、`test_dashboard_config_reads_stream_settings`、`test_generate_compose_mask_path_failure`）。
- ホストの `.venv`（macOS APFS）で `pytest tests/test_dashboard_routes.py -k handle_image` → 13 passed。
- `flake8 . --extend-exclude .reviewprobe` → 指摘なし（`.reviewprobe/` は第1回のレビューで残したもの。ユーザーが削除予定）。
- 第1回のプローブを scratchpad から再実行（リポジトリ内には何も作っていない）:
  - `/image` の8パターン（ホスト macOS）: `runtime_%C5%BFettings` を含め全件 404（第1回は `ſ` のみ 200 でキーの中身を返した）。
  - 402 / 404 のプローブ（検出3件）: どちらも行は0件、`aborted = api_error_402` / `api_error_404`、`pending = 3`（第1回は3件とも `failed` で確定、`aborted = None`）。
  - CSRF のプローブ: `text/plain` で 200 のまま（nit のとおり記載のみの対応で、想定どおり）。
- 変更禁止ファイル（`meteor_detector_common.py` / `meteor_detector_realtime.py` / `astro_utils.py`）は変更なし。

## 指摘ごとの確認結果

### 1. [must-fix] 件に依らない 4xx で検出が恒久的に失敗になる → 解消

- `except (anthropic.BadRequestError, anthropic.ContentTooLargeError)` だけが failed の行を書き、それ以外の `APIStatusError` は `server_error`（5xx）か `api_error_<番号>`（4xx）で行を書かずに止まる。例外の順（401 / 403 / 429 を先に、`APIStatusError` を後に）も正しい。
- 実測で 402 / 404 は行が書かれず、次回の対象に残る。テスト `test_stopping_errors_write_no_row` に 402・404 が入った。
- 画面（`aiJudgeAbortedTexts`）と OPERATIONS_GUIDE の「止まったとき」表に 402・404・その他の 4xx が入った。

### 2. [should-fix] `/image` の `ſ` による抜け → 解消

- 解決後のパスの先頭のディレクトリと `DETECTIONS_DIR/runtime_settings` を `os.path.samefile` で比べる。名前の比較ではないので FS の折りたたみの規則に依存しない。両方が存在するときだけ比べるが、`runtime_settings` が無ければ守るファイルも無いので問題ない。
- `runtime_settings` 自体が `DETECTIONS_DIR` 内の別ディレクトリへのリンクの場合も、`samefile` がリンクをたどるので塞がる（`test_handle_image_refuses_runtime_settings_by_identity`。この形は名前比較では通らず、FS によらずに判定の方式を確かめられる）。外へのリンクなら、手前の配下確認で 404 になる。
- テストに大文字・`ſ`・シンボリックリンク2種が入った。仕様書によれば、旧判定に戻すと APFS 上・Docker Desktop の bind mount 上で2件が失敗する。今回は新判定で 13 passed になることだけを確かめた。
- SECURITY.md・API_REFERENCE.md・CONFIGURATION_GUIDE.md・仕様書の逸脱7の記述は実装と一致する。

### 3. [should-fix] `parse()` で usage が残らない・本文付きの拒否の分類 → 解消

- `messages.create(output_config={"effort": "low", "format": {"type": "json_schema", "schema": anthropic.transform_schema(AiJudgement)}})` で呼ぶ。usage を読んだ後に refusal → max_tokens → text ブロックの `model_validate_json` の順で判定し、`ValidationError` は usage 付きの `invalid_output` になる。思考ブロックが先にあっても text ブロックを型で探す（`test_thinking_block_before_text`）。
- `TestRealClient::test_usage_recorded_for_unusable_output` が、max_tokens・本文付きの拒否・本文なしの拒否・end_turn の壊れた JSON の4つで usage 3500/4000 の記録を確かめている。第1回のプローブと同じ観点。
- OPERATIONS_GUIDE「費用の見方」は、費用が出るもの（`refusal`・`max_tokens`・`invalid_output`）と0のもの（400・413・スキップ）を書き分けた形になり、実装と一致する。

### 4. [should-fix] 失敗で確定した検出の戻し方 → 解消

- OPERATIONS_GUIDE に「失敗で確定した検出を再判定に戻す」の節が入った。`docker exec -i meteor-dashboard python3 -` から `/output/detections.db` の `run_id` と `status = 'failed'` を指定して DELETE する手順で、`run_id` の見つけ方と、費用の記録も消えることを書いている。
- コンテナ名 `meteor-dashboard`（`generate_compose.py:296`）、`DETECTIONS_DIR=/output`（`generate_compose.py:366`）と一致する。`status = 'failed'` に絞るので、同じ回の ok などは残る。

### nit（指定の2件）→ 対応済

- SECURITY.md:521 に CSRF 対策をしていないことの1行が入った。
- OPERATIONS_GUIDE「費用の見方」の末尾に、Console の使用量より少なく出ることがあるという注記が入った。

## 新たな指摘

なし。

第1回の nit のうち、対応を求めなかった3件（API を呼ぶ前の例外で先頭の同じ検出に止まり続ける、設定ファイルが壊れたときの2秒ごとの警告、`_state` を Lock の外で読む）は未変更のまま残っている。どれもリリースを止める理由にはならない。

## セキュリティ検査結果

- パストラバーサル: `/image` の `runtime_settings` は実体の比較で塞がった（APFS で `ſ`・大文字・リンクの全パターンが 404 になることを実測）。AI判定の画像パスの検証は第1回から変わっていない。
- XSS: 追加の表示文字列（`api_error_402` / `404` の文言）は固定の文字列で、`textContent` で表示する。
- 認証情報の漏洩: 新しい `aborted` の値はステータス番号だけで、キーは入らない。
- CSRF: 修正なし、SECURITY.md に記載した（ローカル限定運用の前提）。
- 本機能は未リリースなので、ISO27005 のリスク台帳への記録は不要。

## ドキュメント整合性

是正に合わせて OPERATIONS_GUIDE・SECURITY・API_REFERENCE・CONFIGURATION_GUIDE・ARCHITECTURE・DETECTION_STORE・仕様書が更新されており、実装との食い違いは見つからなかった。

## 総評

- 判定: **承認**
  - 第1回の must-fix 1件・should-fix 3件・指定の nit 2件はすべて解消した。第1回のプローブを再実行して、是正の効果を確かめた。
- release-managerへの申し送り:
  - VERSION は 3.22.0 予定（仕様書のとおり、`dashboard_config.py` は未変更）。
  - `anthropic` を追加したので、greeng4 では `./meteor-docker.sh rebuild` が必要。全コンテナを作り直すので、検出の時間帯を避ける。
  - 初回は `max_per_run` を 5 件程度にし、Anthropic Console の使用量と画面の費用を突き合わせること。refusal と max_tokens の課金の扱い、座標系の一致は greeng4 での手動確認待ち（設計のオープンクエスチョン3・4・7）。
  - リポジトリ直下の `.reviewprobe/`（第1回のレビューのプローブ、ダミーのキー文字列を含む）はコミットに含めないこと。ユーザーが削除する予定。
  - 未追跡のファイルが多数ある（スクリーンショット、`detections.db`、`transfer_*.zip` など）。コミット時はこの機能のファイルだけを選ぶこと。
