# レビュー報告書: Claude Haiku 5.5 による検出画像のAI判定

- 作成日: 2026-12-21
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要望（2026-12-21 会話）「Haiku で試す・WebUI にコストを表示・機能をオンオフできる・APIキー未設定はオフ扱い・ラベル付きも対象」
- 関連実装仕様書: documents/specs/2026-12-21-haiku-ai-judgement.md
- 関連設計書: documents/designs/2026-12-21-haiku-ai-judgement.md
- 関連Issue / PR: なし（未コミット）
- レビュー回数: 第1回

## レビュー対象

未コミットの変更（HEAD = 3bd46a9）。

- 新規: `dashboard_ai_judge.py`、`tests/test_dashboard_ai_judge.py`
- 修正: `dashboard.py`、`dashboard_routes.py`、`dashboard_templates.py`、`dashboard_templates_settings.py`、`detection_store.py`、`requirements.txt`、`requirements-docker.txt`、`tests/test_dashboard_routes.py`、`tests/test_detection_store.py`
- ドキュメント: `documents/API_REFERENCE.md`、`ARCHITECTURE.md`、`CONFIGURATION_GUIDE.md`、`DETECTION_STORE.md`、`DOCKER_ARCHITECTURE.md`、`OPERATIONS_GUIDE.md`、`SECURITY.md`
- 対象外: `documents/IP_CHANGE_GUIDE.md`、`documents/index.md`（別件の既存ステージ）

実施した確認:

- `docker compose run -T --rm --no-deps -v "$PWD":/src -w /src dashboard sh -c "pip install -q pytest; pytest -q -p no:cacheprovider"` → **514 passed / 3 failed**。失敗の3件は依頼元が HEAD で確認済みとした3件と同じ（`test_create_app_go2rtc_asset_proxy`、`test_dashboard_config_reads_stream_settings`、`test_generate_compose_mask_path_failure`。3件目は `masks/camera1_mask.png` の手動更新スキップが出ており、未追跡の `masks/` の影響と一致）。
- `flake8 .`（ホストの `.venv`）→ 指摘なし。
- プローブ（実測）: `handle_image` の抜け道（ホスト macOS と Docker Desktop の bind mount の両方、Flask テストクライアント経由も）、`messages.create` + `transform_schema` での usage の取得（SDK 2.23.0 + httpx2 MockTransport）、`POST /ai_judge/settings` の `text/plain` 受理。
- SDK 2.23.0 のソース（`.venv` の `anthropic/_exceptions.py`、`resources/messages/messages.py`、`lib/_parse/_response.py`、`_utils/_logs.py`）と claude-api スキルの `shared/model-migration.md`（Haiku 5.5 の節）・`shared/error-codes.md` で、単価・例外の種類・ステータスコードを確認。

## 合格項目

- **変更禁止ファイル**: `meteor_detector_common.py` / `meteor_detector_realtime.py` / `astro_utils.py` は変更なし（git status / diff に無し）。
- **APIキーの保存**: `save_api_key` は mkstemp（0600）→ `os.replace`、chmod しない。`ai_judge.json` だけ 0644。`test_key_file_permissions_and_hint` で確認している。
- **GET でキーを返さない**: `_ai_judge_settings_body` は `api_key_set` と末尾4文字の `api_key_hint` だけ。`test_handle_ai_judge_settings_get_hides_key`。
- **ログ・エラー文**: 設定 POST のログは項目名と `api_key=set|cleared` のみ。`_validate_api_key` のエラー文に値を入れない。400 系の `detail` は型名・ステータス・`api_message` のみ。SDK のヘッダーのログは `_utils/_logs.py:47` で `REDACTED` に置換される（SECURITY.md の記述どおり）。`test_key_not_in_logs_or_details` / `test_401_stops_run` で DEBUG ログまで確認している。
- **XSS**: 一覧カードの `reason` / `detail` / ラベル名は `escapeHtml` を通してから `innerHTML` に入れる。`confidence` とトークン数は数値化してから埋め込む。状態表示と設定画面（`api_key_hint`・`model`・実行履歴表・`aborted`）は `textContent`。diff の範囲で未エスケープの埋め込みは見つからなかった。
- **画像パスのパストラバーサル**: `_judge_target` は `resolve()` 後に `DETECTIONS_DIR` 配下かを確認し、拡張子を jpg/jpeg/png に限る。`composite_original_path` は DB に `DETECTIONS_DIR` からの相対で入っている（`_build_detections_payload` と同じ前提）。
- **`is_active()` が唯一の判定点**: `start()`（403）、`_worker` の1件ごとの読み直し、`get_status` の `active`（ボタンの出し分けはこの値だけで決まる）、`_build_detections_payload` の `ai_judge` の出し分け、設定 API の `active`。キー未設定でトグルがオンのときもオフ扱いになる（`test_is_active`、`test_disabled_cannot_start`）。
- **実行中にオフ・キー削除**: 処理中の1件の後に `aborted = "disabled"` で止まる（`test_disabling_mid_run_stops_after_current`、2パターン）。
- **Lock・二重起動**: `start()` は `_lock` の中で生存確認から起動まで行う。ダッシュボードは単一プロセス（`Dockerfile.dashboard` の `python3 dashboard.py`、`app.run(threaded=True)`）なのでモジュールの Lock で足りる。DB 接続はスレッドローカル（`detection_store._get_conn`）。
- **費用計算**: `compute_cost_usd` は入力 $0.10 / 出力 $0.50、入力が 100K トークンを超えると $0.50 / $2.50。claude-api スキル（`shared/model-migration.md` の Haiku 5.5 の節「$0.10 / $0.50 per MTok … when the prompt is 100K tokens or fewer, and $0.50 / $2.50 when it is longer」）と一致し、境界（`>`）も正しい。キャッシュを使わないので `input_tokens` がそのままプロンプト長になる。出力トークンには思考の分も入る（Haiku 5.5 は思考が既定でオン）。
- **表示の粒度**: 累計（`sum_ai_costs`、論理削除分も含む）、実行ごと（status の `run_cost_usd` と設定画面の `list_ai_runs`）、1件ごと（カード）の3つがそろっている。
- **モデルID・パラメータ**: `claude-haiku-5-5`、`output_config.effort = "low"`、`thinking` / `budget_tokens` / `temperature` を送らない。スキルの Haiku 5.5 の破壊的変更（`budget_tokens` 400、非既定のサンプリング 400、プリフィル 400）に当たらない。
- **無限の再送・課金**: 自動で再実行する経路は無い。開始はボタン（`POST /ai_judge/start`）だけで、1回の件数は `max_per_run`（最大500）で止まる。SDK のリトライは既定の2回。
- **flake8**: 指摘なし。テストは仕様書の記載どおりの件数で通る。

## 指摘事項

### [重大度: 高 / must-fix] dashboard_ai_judge.py:343-348 アカウント単位の 4xx を「その件の問題」として記録し、検出を恒久的に「失敗」にする

`except anthropic.APIStatusError` で `status_code < 500` をすべて「その件の問題 → failed の行を書いて次へ」にしている。SDK 2.23.0 にはこの分岐に落ちる、件ではなくアカウントや設定が原因の例外がある（`_exceptions.py`）。

- `PaymentRequiredError`（402 `billing_error`。クレジット不足・支払いの問題。`shared/error-codes.md` の表）
- `NotFoundError`（404 `not_found_error`。モデルが無い、または組織で使えない）
- そのほか `ConflictError` 409、`UnprocessableEntityError` 422 など

この分岐に入ると、1回の実行で最大 `max_per_run` 件が `failed` で記録される。実測（scratchpad の一時 DB、検出3件、`_call_claude` が `PaymentRequiredError(402)` / `NotFoundError(404)` を上げる）では、どちらも3件すべてが `failed`（`PaymentRequiredError 402: …`）で記録され、`aborted = None`（止まった表示なし）、`pending = 0` になった。`INSERT OR IGNORE` と `_AI_UNJUDGED_WHERE`（判定済みは対象外）の組み合わせで再判定の経路が無く、画面から戻す方法も無い（SQL を手で実行するしかない）。課金はされないが、判定の記録が実際の判定と食い違ったまま残る。

本番で起きうる: ユーザーは会話の中で「APIって別料金じゃなかった？」と確認しており、Console のアカウントを新しく作ってクレジットを入れる前に試す流れが自然にある。初回のクレジット不足（402）で、OPERATIONS_GUIDE が勧める「5件で試す」の5件が恒久的に失敗になる。設計の原則「停止系は行を書かない（次回の対象に残る）」とも合わない。

修正案（単純な形）: 件ごとの失敗にするのは件の内容で決まるものだけに絞り、それ以外の `APIStatusError` は停止にする。

```python
except (anthropic.BadRequestError, anthropic.ContentTooLargeError) as e:
    res = _result("failed", detail=...)   # 400・413 はその件の問題
except anthropic.APIStatusError as e:
    aborted = "server_error" if e.status_code >= 500 else f"api_error_{e.status_code}"
```

`aiJudgeAbortedTexts` と OPERATIONS_GUIDE の「止まったとき」表に 402（クレジット不足）・404（モデルを使えない）を足す。テストは `test_stopping_errors_write_no_row` のパラメータに `PaymentRequiredError(402)` と `NotFoundError(404)` を加えれば足りる（現状の実装では、上の実測のとおりこの2件は行が書かれるので失敗する）。

### [重大度: 中 / should-fix] dashboard_routes.py:813 `runtime_settings` の 404 が、大文字小文字を区別しない FS で `ſ`（U+017F）によって抜ける

`.lower()` は ASCII の大文字には効くが、APFS の大文字小文字を区別しない比較は `ſ`（LATIN SMALL LETTER LONG S）を `s` と同じに扱う。Python では `'ſ'.lower() == 'ſ'` なので判定をすり抜け、ファイルは開ける。

実測（ダミーのキー `SECRETKEY` を置いた一時ディレクトリ）:

| リクエスト | ホスト macOS | Docker Desktop の bind mount（dashboard イメージ） |
|---|---|---|
| `/image/runtime_%C5%BFettings/ai_judge_key` | 200 `SECRETKEY` | 200 `SECRETKEY`（Flask テストクライアント経由でも 200） |
| `/image/Runtime_Settings/ai_judge_key`、`RUNTIME_SETTINGS` | 404 | 404 |
| `camera1/link/ai_judge_key`（`link -> ../runtime_settings`）、`camera1/k.jpg`（キーへのシンボリックリンク） | 404 | 404 |
| `%2E/`、`..%2F`、`runtime_settings%2F...` | 404 | 404 |

1文字置換で `runtime_settings` と同じに扱われるコードポイントを U+0080〜U+2FFFF で総当たりしたところ、APFS では `ſ` だけだった。

影響範囲: 再現するのは macOS 上（開発機、Docker Desktop）だけ。greeng4 のファイルシステムが大文字小文字を区別する（ext4 等）なら再現しないが、greeng4 の FS はこのレビューでは確認していない。ローカル限定運用の前提なので should-fix とした。ただし仕様書の逸脱7は「macOS の Docker Desktop で抜けないようにした」ことを理由に挙げており、SECURITY.md・API_REFERENCE.md・CONFIGURATION_GUIDE.md は「`/image/` からは読めない」と書いているので、記述が事実と食い違っている。

修正案（どちらか）:

1. 名前でなくファイルの同一性で比べる: `os.path.samefile(detections_root / rel.parts[0], detections_root / "runtime_settings")`（`runtime_settings` が無いときの `FileNotFoundError` に注意）。FS の正規化の規則に依存しない。
2. `/image` で返す拡張子を許可リストにする（jpg/jpeg/png/mp4/mov など、実際に配信しているもの）。キーファイルには拡張子が無く、設定は `.json` なので名前の折りたたみに関係なく塞がる。ただし既存のルートの挙動を変えるので、配信しているファイル種別を洗い出してから入れる。

最小の変更なら `.lower()` を `.casefold()` にすれば `ſ` は塞がる（`'ſ'.casefold() == 's'`）が、FS の規則を名前の比較で真似る形のままなので、1 か 2 を勧める。

テストの不足: `test_handle_image_refuses_runtime_settings` の6パターンには、大文字・シンボリックリンク・`ſ` が無い。`.lower()` を外しても全件が通る（コンテナ内の tmp は大文字小文字を区別するので、大文字のケースはどのみち 404 になる）。シンボリックリンクの2パターン（上表）はどの FS でも意味があるので足すこと。

### [重大度: 中 / should-fix] dashboard_ai_judge.py:225-271 `messages.parse()` が先に検証するので、`invalid_output` の費用が0になり、本文付きの拒否が `refused` にならない

仕様書の逸脱1は「usage を残すには生の応答を先に読む必要があるが、数行では書けない」としているが、`messages.create` に同じスキーマを渡し、`stop_reason` を見てから自前で検証すれば数行で書ける。SDK 2.23.0 の `anthropic.transform_schema` は `parse()` が内部で使うものと同じで、送るスキーマも一致した（実測で `True`）。

```python
response = client.messages.create(
    model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM_PROMPT, messages=[...],
    output_config={"effort": "low",
                   "format": {"type": "json_schema", "schema": anthropic.transform_schema(AiJudgement)}},
)
# stop_reason を先に見る → end_turn のときだけ
parsed = AiJudgement.model_validate_json(next(b.text for b in response.content if b.type == "text"))
```

MockTransport での実測（usage は入力 3500 / 出力 4000）:

| 応答 | 現状の `parse()` | `create()` + 自前の検証 |
|---|---|---|
| `max_tokens` で切れた JSON | `ValidationError`（usage 取れず、費用0） | `stop_reason == "max_tokens"`、usage 3500/4000 |
| `refusal` + JSON でない本文 | `ValidationError` → `failed` / `invalid_output`、費用0 | `stop_reason == "refusal"`、usage 3500/4000 |
| `refusal` + 本文なし | `refused`（現状でも正しい） | 同じ |
| 正常 | ok | ok（同じ値） |

1件あたりの記録漏れは小さい（出力4000トークンで最大 $0.002 + 入力分）が、ユーザーが求めた「WebUI にコストを表示」の正しさに関わり、拒否の分類（重点4の「refusal の確認順」）も現状では本文付きの拒否に効いていない。`model_validate_json` の `ValidationError` は `failed` / `invalid_output` にして、usage はそのまま記録する。

あわせて OPERATIONS_GUIDE の「費用の見方」の「拒否・失敗でも API が返したトークン分の費用を出します」は、現状の実装（`invalid_output` は0）と食い違っている。修正しない場合は、この文に例外を書くこと。

### [重大度: 中 / should-fix] documents/OPERATIONS_GUIDE.md 「使い始める」3 失敗で確定した検出の戻し方が書かれていない

仕様書の残課題のとおり、初回にモデル ID やパラメータが 400 で弾かれると、その回の対象がすべて `failed` で確定し、再判定されない。ガイドは「5件程度で試す」としか書いておらず、失敗した5件をどう戻すかが無い。must-fix の1件目を直しても、400（パラメータの不備）はこの経路に残る。

修正案: 戻す手順を1つ書く（例: 設定画面の実行履歴の開始時刻＝`run_id` を控え、`sqlite3 detections/detections.db "DELETE FROM detection_ai_judgements WHERE run_id = '...'"`）。ただし `detection_ai_judgements` は費用の記録も兼ねるので、消すと累計からその回の費用も消えること（400 は課金されないので実害は無い）を添える。

### [重大度: 低 / nit] dashboard_routes.py:1249-1253 `POST /ai_judge/settings` と `/ai_judge/start` は別サイトから送れる（CSRF）

`Content-Type` を見ずに本文を `json.loads` するので、`text/plain` の本文を受ける（実測: `{"enabled":true,"api_key":"sk-ant-attacker-…","pad":"="}` を `text/plain` で送ると 200、`active: true`）。`text/plain` のフォーム送信はプリフライトが要らないので、LAN 内の利用者が悪意のあるページを開くと、キーの差し替え・有効化・開始を他サイトから行える。`/ai_judge/start` は本文も要らない。

既存の `POST /inspection/settings` なども同じ作りで、ローカル限定運用の前提（`feedback_local-only-security-scope`）なので修正は求めない。SECURITY.md の「AI判定の APIキーと外部送信」に、他サイトからの送信を防いでいないこと（費用が発生しうる操作であること）を1行書くことを勧める。

### [重大度: 低 / nit] dashboard_ai_judge.py:324-374 課金後に行が残らない経路（下限としての費用表示）

無限に再送する経路は無いが、次の場合は課金された可能性がある呼び出しの行が残らず、次の手動実行で同じ検出をもう一度送る。

- `APITimeoutError`（60秒。SDK がタイムアウトを2回リトライするので最大3回送る。サーバー側で処理が済んでいれば課金される）
- `save_ai_judgement` の失敗（`database is locked` など。応答を受け取った後）
- SDK の想定外の例外（`APIResponseValidationError` など、`APIError` の派生で個別に捕まえていないもの）

どれも頻度は低く、1件あたりの額も小さい。OPERATIONS_GUIDE の「費用の見方」に「画面の費用は記録した分の合計で、Anthropic Console の使用量より少なく出ることがある」と書けば足りる。

### [重大度: 低 / nit] dashboard_ai_judge.py:265-266 API を呼ぶ前の例外が、毎回同じ検出で実行を止める

`abs_path.read_bytes()` の `OSError`（権限など）や `json.loads(raw_json)` の失敗は外側の `except Exception` に落ち、行を書かずに止まる。対象は新しい順なので、同じ検出が先頭に居続け、以後のすべての実行がそこで止まる（課金はされない）。`raw_json` は `detection_store` が `json.dumps` で書いているので壊れることはまず無く、画像の読み込み失敗も稀。起きたときに気づけるよう、`skipped` / `image_unreadable` にする程度で足りる。

### [重大度: 低 / nit] dashboard_ai_judge.py:114-136 設定ファイルが壊れていると、一覧の組み立てのたびに警告が出る

`is_active()` は `_build_detections_payload` から呼ばれ、この関数は2秒ごとの監視ループからも走る。`ai_judge.json` やキーファイルが壊れている（手で編集した等）と、`load_settings` / `load_api_key` の `logger.warning` が2秒ごとに出続ける。例外は外に出さないので一覧が空になることは無い（深い入れ子の JSON による `RecursionError` だけは `except (OSError, ValueError)` を抜けて一覧を空にするが、手でファイルを書き換えた場合に限る）。修正は必須ではない。

### [重大度: 低 / nit] dashboard_ai_judge.py:374 `_state` を Lock の外で読んでいる

`logger.info("ai judge finished: %s", _state)` は `with _lock` の外。表示用のログで実害は無いが、`dict(_state)` を Lock の中で取ってから出すと揃う。また `finally` で `running = False` にした後、スレッドが終わるまでの短い間は `start()` が 409 を返す（UI は次のポーリングで戻るので実害なし）。

## セキュリティ検査結果

- **パストラバーサル**: `_judge_target` の画像パスは `resolve()` + 配下確認 + 拡張子制限で問題なし。`/image` の `runtime_settings` 判定は、`..`・`%2E`・`%2F`・シンボリックリンクの経路を実測で塞いでいることを確認した。大文字小文字を区別しない FS では `ſ` で抜ける（should-fix、上記）。
- **XSS**: モデル出力（`reason`）・例外由来の文字列（`detail`、`aborted`）はすべてエスケープまたは `textContent`。問題なし。
- **コマンドインジェクション**: シェルを呼ぶ箇所は追加されていない。
- **認証情報の漏洩**: キーは 0600 の別ファイル、GET は末尾4文字のみ、ログ・`detail`・status に出ないことをテストで確認している。SDK の DEBUG ログもヘッダーを `REDACTED` にする。`/image` 経由の読み出しは macOS では抜ける（上記）。カメラのコンテナも `./detections:/output` をマウントしているのでキーファイルを読めるが、カメラの Web サーバーは `/output` のファイルを配信しない（`http_handlers.py` を確認）。
- **CSRF**: `text/plain` で設定の変更・開始ができる（nit、ローカル限定の前提で修正は求めない）。
- 本機能は未リリースなので、ISO27005 のリスク台帳への記録は不要。

## ドキュメント整合性

- SECURITY.md（`/image/` の節、「AI判定の APIキーと外部送信」の「読み出し」）、API_REFERENCE.md（`/image` の warning）、CONFIGURATION_GUIDE.md（「`/image/...` からは読めない」）: `ſ` の件を直すまでは事実と合わない。修正後の判定方法に合わせて書き直す。
- OPERATIONS_GUIDE.md「費用の見方」: `invalid_output` が費用0になること、記録が Console の使用量より少なく出ることがある点が無い。
- OPERATIONS_GUIDE.md「止まったとき」: must-fix の修正に合わせて 402・404 の行を足す。失敗で確定した検出の戻し方が無い（should-fix）。
- 仕様書の逸脱1（「数行では書けない」）・逸脱7（macOS で抜けない）は、上記の実測と食い違う。是正時に仕様書も更新する。
- それ以外（エンドポイント5つ、`recent[].ai_judge`、`/detections_mtime`、テーブル定義、単価、モデル ID、既定値）は、コードとドキュメントの記述が一致していることを確認した。

## 総評

- 判定: **要修正**
  - must-fix 1件（402・404 などで検出が恒久的に「失敗」になる）。修正は例外の分岐を数行変えるだけで、テストもパラメータを2つ足すだけで済む。
  - should-fix 3件（`/image` の `ſ`、`invalid_output` の費用0と拒否の分類、失敗の戻し方の記載）。`invalid_output` の件は `messages.create` + `transform_schema` で数行で直せることを実測で確かめた。
  - 有効判定の一元化・キーの扱い・XSS・費用の計算式・Lock・オフにしたときの停止は、要件どおりに実装されている。
- release-managerへの申し送り:
  - `anthropic` を追加したので、greeng4 では `./meteor-docker.sh rebuild` が必要（カメラのイメージにも入る。DOCKER_ARCHITECTURE.md に記載済み）。
  - 初回は `max_per_run` を 5 件程度にし、Anthropic Console の使用量と画面の費用を突き合わせること（仕様書の残課題のとおり）。

## 是正処置記録（要修正の場合のみ）

| 指摘番号 | 指摘内容の要約 | 是正期限 | 是正担当 | 是正状況 |
|---------|-------------|---------|---------|---------|
| 1 | [must-fix] 402・404 など件に依らない 4xx を failed で記録して再判定できなくなる。400・413 以外の `APIStatusError` は停止にし、テストと画面・ガイドの文言を足す | 2026-12-22 | developer | 対応済（第2回 2026-12-21-haiku-ai-judgement-2.md で確認） |
| 2 | [should-fix] `/image` の `runtime_settings` 判定が APFS で `ſ` により抜ける。`samefile` か拡張子の許可リストに変え、シンボリックリンクのテストを足し、SECURITY.md 等を合わせる | 2026-12-22 | developer | 対応済（第2回 2026-12-21-haiku-ai-judgement-2.md で確認） |
| 3 | [should-fix] `parse()` をやめ `create()` + `transform_schema` + 自前の検証にして、`invalid_output` と本文付きの拒否でも usage を記録する（またはガイドの記述を直す） | 2026-12-22 | developer | 対応済（第2回 2026-12-21-haiku-ai-judgement-2.md で確認） |
| 4 | [should-fix] 失敗で確定した検出の戻し方を OPERATIONS_GUIDE に書く | 2026-12-22 | developer | 対応済（第2回 2026-12-21-haiku-ai-judgement-2.md で確認） |

> 是正完了後、developerは対応内容をチャットで報告し、reviewerが再レビューを実施して本ファイルを更新すること。
> 再レビュー時は同slugで新しいレビュー報告書を作成し（`-2`, `-3`）、「レビュー回数」を増やす。
