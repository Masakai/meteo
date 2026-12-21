# 運用ガイド (Operations Guide)

---

**Version: v3.11.1**

**Copyright (c) 2026 Masanori Sakai**

Licensed under the MIT License

---


## 概要

このガイドでは、流星検出システムの日常的な運用方法について説明します。

## サンプル画面

運用時に常用するカメラ画面の例です。

<img src="assets/dashboard-sample_2.png" alt="Meteo ダッシュボードのカメラ画面サンプル" width="920">

## 目次

- [起動と停止](#起動と停止)
- [アップデート手順](#アップデート手順)
- [バージョン別マイグレーション](#バージョン別マイグレーション)
- [運用スクリプト一覧](#運用スクリプト一覧)
- [meteor-docker.sh コマンドリファレンス](#meteor-dockersh-コマンドリファレンス)
- [ログの監視](#ログの監視)
- [状態確認](#状態確認)
- [ディスク容量管理](#ディスク容量管理)
- [トラブルシューティング](#トラブルシューティング)
- [バックアップとリストア](#バックアップとリストア)
- [パフォーマンス監視](#パフォーマンス監視)

---

## 起動と停止

### 基本フロー

```mermaid
graph TD
    Start["システム起動"]
    Check1{"streamersファイル<br/>存在確認"}
    Generate["docker-compose.yml<br/>生成"]
    Check2{"docker-compose.yml<br/>存在確認"}
    Build["Dockerイメージ<br/>ビルド"]
    Up["コンテナ起動"]
    Monitor["監視・運用"]
    Stop["コンテナ停止"]
    End["システム停止"]

    Start --> Check1
    Check1 -->|"なし"| Generate
    Check1 -->|"あり"| Check2
    Generate --> Check2
    Check2 -->|"初回"| Build
    Check2 -->|"2回目以降"| Up
    Build --> Up
    Up --> Monitor
    Monitor --> Stop
    Stop --> End

    style Generate fill:#dce6ff
    style Build fill:#e2eafc
    style Up fill:#dbe7f6
    style Monitor fill:#dff6e8
```

### 初回起動

```bash
# 1. streamersファイルを作成
cp streamers.sample streamers
vim streamers  # RTSP URLを設定

# 昼間画像を指定する場合（任意）
# rtsp://user:pass@192.0.2.25/live | camera1.jpg
# OpenCV がない環境ではマスク生成のみスキップ

# 2. docker-compose.ymlを生成
python generate_compose.py

# WebRTCライブ表示を使う場合
python generate_compose.py --streaming-mode webrtc

# 3. Dockerイメージをビルド
./meteor-docker.sh build

# 4. システムを起動
./meteor-docker.sh start

# 5. 状態を確認
./meteor-docker.sh status
```

### 通常起動

```bash
# 起動
./meteor-docker.sh start

# ログをリアルタイム表示
./meteor-docker.sh logs
```

### マスク更新（固定カメラ向け）

ダッシュボード上、または単体カメラのWebプレビュー上の「マスク更新」ボタンで、現在フレームから除外マスクを再生成します。
生成されたマスクは `/output/masks/<camera>_mask.png` に保存され、再起動後も有効です。

### ダッシュボードからの個別操作

- `スナップショット保存`: 各カメラの現在フレームをJPEGでダウンロード
- `再起動`: 対象カメラのみ再起動要求（反映まで数秒かかる場合あり）

### 検出一覧の表示単位とラベルの絞り込み（v3.23.0+）

- **日／月**: カレンダーの上（期間ボタンの行の下）にある「日」「月」で表示単位を切り替えます。「月」のときはカレンダーの日付を押すと、その月の検出をすべて一覧に出します（選んだ月のカレンダーが青く囲まれます）。「日」に戻すと、その月で検出のある最新の日を表示します。
- **ラベル**: 「すべて」「流星」「それ以外」「未ラベル」で一覧を絞り込みます。「流星」「それ以外」は人がラベルを付けた検出だけ、「未ラベル」はまだラベルを付けていない検出です（画面ではどちらのボタンも未選択で出るもの）。「すべて」以外では手動録画を出しません。
- 絞り込んだ一覧に「全選択 / 全解除」を使うと、表示中の検出だけにチェックが入ります。たとえば「月」＋「それ以外」で全選択し、「選択した N 件を削除」で、その月の「それ以外」をまとめて削除できます。
- ラベルを付け替えて絞り込みの条件から外れた検出は、その場で一覧から消え、チェックも外れます。
- 「選択した N 件を削除」は、画面でチェックの付いている検出だけを削除します。

### 検出クリップの検査（自動判定：流星でないかも）

「最近の検出」の「検査」ボタンで、未ラベルの検出クリップをまとめて検査し、流星らしくないものに「自動判定：流星でないかも」の印を付けます。自動では削除しません。人のラベル（「流星」「それ以外」）にも書き込みません。

**検査の対象と判定**

- 対象は、ラベルが付いていない・削除していない・まだ検査していない検出です。一度検査した検出は、判定不能やエラーでも再検査しません。
- 判定は、検出器が記録した線分の上で、線分だけが光ったフレームのある点の割合（`seg_clean_coverage`）がしきい値（既定 0.5）未満なら印を付けます。しきい値は設定画面で変えられます（下記「判定しきい値の変更」）。2026-12-01〜12-04 のラベル付き73件（流星13件・非流星60件）では、流星の最小 0.617、非流星の最大 0.424 でした（macOS での値）。同じクリップでも、動画のデコードが変わると値が変わります。Linux コンテナでは arm64 で非流星の最大 0.393、amd64（エミュレーション）で非流星の最大 0.426・流星の最小 0.607 になり、差は最大 0.1 程度ありました。本番（greeng4）での値は未確認です。
- 始点・終点が無い、重複を除いたフレームが5枚未満、線分が短すぎる、クリップが無い、といった検出は「判定不能」として件数だけ数えます。

**使い方**

1. 「検査」を押します。ボタンの横に「処理済み / 対象 件（印・判定不能・エラー）」が3秒ごとに更新されます。実行中にもう一度押しても、新しい検査は始まりません。結果の保存に失敗する（`database is locked` が続くなど）と検査は途中で止まり、ボタンの横に「検査が途中で止まりました（理由）」と出ます。詳細はダッシュボードのログ（`inspection aborted`）に残ります。
2. 終わると一覧が更新され、印の付いた検出に「自動判定：流星でないかも」のバッジが出ます。未ラベルの検出は、印の有無にかかわらず、ラジオボタンがどちらも未選択（未確定）で表示されます（v3.22.2 から。それまでは未ラベルが「流星」の選択で表示されていました）。「流星」か「それ以外」のどちらかを押すとバッジが消えます。検査結果は消さないので、しきい値の件数表示（設定画面）は変わりません。
3. 右側の「流星でないかも（未ラベル） N 件」を押すと、印付きで未ラベルの検出だけを、日付をまたいで一覧表示します。このモードでは、ラジオボタンはどちらも未選択で表示されます。
4. 動画・画像を見て、流星だったものは「流星」を押します。一覧から外れます。
5. 残りを「全選択 / 全解除」で選び、「選択した N 件を削除」で削除します。検出の削除はこのボタンだけで行います（v3.22.2 から。検出ごとの「削除」ボタンと「それ以外を一括削除」ボタンは廃止しました）。「それ以外」を押した検出は、自動で選択に入ります（「流星」に戻すと外れます）。削除した検出には「それ以外」のラベルは付きませんが、検証では「削除した＝非流星と判断した」と読みます。
6. カレンダーの日付か「通常表示に戻る」を押すと、通常の表示に戻ります。モードに入るときと出るときに選択はすべて外れます。

このモードで削除されるのは、画面に表示されてチェックの付いた検出だけです。一覧を取り直したとき（検査の完了時など）に、別の端末で「流星」にした検出が一覧から消えた場合は、その検出は選択からも外れます。

**判定しきい値の変更**

設定画面（`/settings`）の下にある「自動判定（流星でないかも）」の欄で、しきい値を 0〜1（0.01 刻み）の範囲で変えられます。

1. 「しきい値」に数値を入れ、「保存」を押します。空欄や範囲外の値は保存しません。
2. 「現在値」の横に、そのしきい値で印が付く件数（未削除・未ラベル / 検査結果全体）が出ます。全体には、削除済み・ラベル付きの検出も含みます。
3. 検出一覧のバッジと「流星でないかも（未ラベル） N 件」は、保存したしきい値で決め直されます。印の判定は保存済みの `seg_clean_coverage` を使うので、再検査は要りません。保存後に検出一覧を開き直せば反映されています。開いたままの検出一覧は、次の更新確認（`/detections_mtime`）で取り直しますが、更新確認は検出の時間帯の外（`ENABLE_TIME_WINDOW` が有効なとき）やバックグラウンドで止めている間は動かないため、昼間に開いたままの画面は再読み込みしてください。

- 印は `seg_clean_coverage < しきい値` のときに付きます。しきい値ちょうどの値には付きません。判定不能・エラー（値が無い検出）には、しきい値に関係なく付きません。
- しきい値は `detections/runtime_settings/inspection.json`（コンテナ内では `/output/runtime_settings/inspection.json`。カメラ設定 `camera{i}.json` と同じディレクトリ）に `{"suspect_below": 0.5}` の形で保存されます。ファイルが無い・壊れている・範囲外のときは 0.5 を使います。元に戻すには、設定画面で 0.5 を保存するか、このファイルを削除します。

!!! note "夜間も検査できる"
    検査は時間帯を問わず実行できます。検出の時間帯（夜間）に動かすと、検出コンテナと CPU を分け合います。検査スレッドは nice 19 で動き、1件ごとに処理と同じ時間だけ休みますが、検出への影響（フレーム落ち）は測っていません。

!!! warning "初回は時間がかかる"
    初回はそれまでの未ラベル検出がすべて対象になります。検査スレッドは CPU を抑えるため、1件ごとに処理にかかった時間と同じだけ休みます。Apple M2 上のコンテナ（arm64）での実測は、処理だけで 1 件 5.7 秒（104 フレーム）〜12.7 秒（240 フレーム）、休止を含めて 11〜25 秒でした。本番の N100 ではこれより長くなる見込みで、まだ測っていません。1,000 件なら数時間以上かかります。対象件数は、ボタンの横の「未検査 N 件」で確かめられます。ダッシュボードを再起動すると検査は止まりますが、保存済みの結果は残り、次に「検査」を押すと続きから処理します。

**2週間後の精度の検証**

検査結果は `detections.db` の `detection_inspections` テーブルに保存され、検出を削除しても残ります。次のように集計します（ダッシュボードコンテナには `sqlite3` コマンドが無いため Python で実行します）。`THRESHOLD` には確かめたいしきい値を入れます。`suspect` 列は検査した時点のしきい値で決まった値なので、しきい値を変えた後の集計には使わず、`coverage` から決め直します。

```bash
docker exec -i meteor-dashboard python3 - <<'PY'
import sqlite3
THRESHOLD = 0.5
c = sqlite3.connect("/output/detections.db")
sql = """
SELECT i.coverage < ? AS suspect, d.label, d.deleted, COUNT(*)
FROM detection_inspections i JOIN detections d ON d.id = i.detection_id
WHERE i.status = 'ok' AND i.algo_version = 'seg_clean_v1'
GROUP BY 1, 2, 3
"""
for row in c.execute(sql, (THRESHOLD,)):
    print(row)
PY
```

| suspect | label | deleted | 意味 |
|---|---|---|---|
| 1 | `''` | 1 | 印あり・ユーザーが確認して削除（非流星と判断） |
| 1 | `post_detected` | 0/1 | 印あり・ユーザーが「それ以外」を選んだ（非流星と判断） |
| 1 | `detected` | 0 | 印あり・ユーザーが流星と判断（印の誤り） |
| 1 | `''` | 0 | 印あり・未確認 |
| 0 | `post_detected` | 0/1 | 印なし・ユーザーが非流星と判断（見逃し） |
| 0 | `''` / `detected` | 0 | 印なし・流星または未確認（区別できない） |

判定不能・エラーの検出を検査し直す手順は [DETECTION_STORE.md](DETECTION_STORE.md) のトラブルシューティングを参照してください。

### 検出画像の AI判定（Claude Haiku 5.5）（v3.22.0+）

「最近の検出」の「AI判定」ボタンで、未判定の検出の画像（マーカーなしの比較明合成）を Claude Haiku 5.5 に送り、流星・飛行機・鳥・飛行機雲・その他のどれかを判定させます。結果は検出カードに「AI: 飛行機 85%」のように紫の枠で出ます。人のラベル（「流星」「それ以外」）には書き込まず、自動で削除もしません。人がラベルを付けると、その検出の枠は表示しなくなります（v3.22.2 から。判定結果は DB に残ります）。

!!! warning "従量課金と外部送信"
    Anthropic の API キーを使う従量課金です（Claude のサブスクリプションとは別料金）。有効にすると、検出画像（夜空と、写り込んだ家屋・地上の明かり）が Anthropic に送られます。既定はオフです。

**使い始める**

1. v3.22.0 へ更新するときは、`anthropic` パッケージが加わるのでイメージを作り直します（`./meteor-docker.sh rebuild`。全コンテナを作り直して再起動するので、検出の時間帯を避けます）。更新しただけでは機能はオフのままで、API は呼ばれません。
2. `/settings` の「AI判定（Claude Haiku 5.5）」欄で API キーを入力し、「AI判定を有効にする」にチェックを入れて「保存」を押します。キーは画面から読み出せず、「設定済み（…末尾4文字）」とだけ出ます。キーが未設定のままチェックを入れると「APIキー未設定のため無効」と出て、一覧に「AI判定」ボタンは出ません。
3. 初回は「1回の上限件数」を 5 件程度に下げて試し、トークン数と費用が見積もりと合うか、Anthropic Console の使用量と合うかを確かめてから上限を戻します。パラメータが API に受け付けられない（400）場合、その回の対象は「失敗」として記録され、再判定されないためです（戻し方は下の「失敗で確定した検出を再判定に戻す」）。
4. 「最近の検出」の「AI判定」を押します。ボタンの横に「AI判定中 処理済み/対象・今回の費用」が3秒ごとに出ます。終わると一覧が更新され、各検出カードに判定・理由・費用が出ます。理由が長いときはタップで全文を開きます。

**対象**

- 対象は、削除していない・人のラベルが付いていない・まだ AI判定していない検出です（v3.22.1 から。人が確認済みの検出に費用をかけないため）。新しい順に、1回「1回の上限件数」（既定 50）まで処理します。
- 一度判定した検出は、失敗・スキップでも再判定しません。手動録画は対象外です。

**費用の見方**

- 一覧のボタンの横: 今回の実行の費用、累計の費用、未判定の件数（ドルと円）。
- 検出カード: その1件のドル・円と、入力/出力のトークン数。応答が返った拒否・失敗（`refusal`・`max_tokens`・`invalid_output`）でも、API が返したトークン分の費用を出します。API がリクエストを受け付けなかった失敗（400・413）とスキップは 0 です。
- 設定画面: 累計（件数・トークン・ドル・円）と、実行ごとの履歴（開始時刻・件数・ok/拒否/失敗/スキップ・トークン・ドル・円）。
- 円は保存した円換算レート（既定 150 円/ドル）を掛けた目安です。ドル額は判定のたびに確定して保存しているので、レートを変えても円の表示が変わるだけです。
- 見積もりは 1 件 $0.001 以下、50 件で $0.05 以下（約 8 円）です（1920×1080 の画像で入力 約 3.4K トークン）。
- 画面の費用は記録した行の合計です。タイムアウト（SDK のリトライを含む）・結果の保存の失敗などでは、課金されても行が残らない経路があるため、Anthropic Console の使用量より少なく出ることがあります。

**止まったとき**

ボタンの横に止まった理由が出ます。行を書かずに止めた検出は、次の「AI判定」で続きから処理します。

| 表示 | 原因と対処 |
|---|---|
| APIキーが無効です | キーが誤っているか失効している。設定画面でキーを入れ直す |
| APIキーに権限がありません | キーの権限・ワークスペースを Anthropic Console で確かめる |
| レート制限で止まりました | SDK が2回リトライしても 429 が続いた。時間をおいて再実行する |
| クレジット不足で止まりました | 402。Anthropic Console でクレジットの残高・支払い方法を確かめ、入金後に再実行する |
| モデルを使えません（404） | モデル ID が無い、または組織で使えない。Anthropic Console でモデルの利用可否を確かめる |
| AI判定が途中で止まりました（api_error_<番号>） | 上記以外の 4xx（409・422 など）。番号を手がかりに Anthropic のエラーの説明を確かめる |
| APIのサーバーエラーで止まりました | 5xx・529（過負荷）。時間をおいて再実行する |
| APIに接続できませんでした | ネットワーク・DNS・タイムアウト（60秒）。ダッシュボードコンテナから外部に出られるか確かめる |
| 無効にされたため止まりました | 実行中にオフにした、またはキーを削除した |
| AI判定が途中で止まりました（理由） | 結果の保存の失敗など。詳細はダッシュボードのログ（`ai judge aborted`）に残る（`./meteor-docker.sh logs dashboard`） |

400（リクエストの不備）・413（大きすぎる）だけはその件の問題として「失敗」の行を書いて次の件へ進み、止まりません。

**失敗で確定した検出を再判定に戻す**

「失敗」の行がある検出は再判定されません。初回にパラメータの不備（400）でその回がすべて失敗になったときなどは、その回の失敗の行を消すと、次の「AI判定」で対象に戻ります。

1. 設定画面の実行履歴で、その回の「開始時刻」を控えます。これが `run_id` です（例: `2026-12-21T21:00:00`）。
2. 次のように削除します（ダッシュボードコンテナには `sqlite3` コマンドが無いため Python で実行します）。`status = 'failed'` に絞るので、同じ回の判定済み（ok・拒否・スキップ）は残ります。

```bash
docker exec -i meteor-dashboard python3 - <<'PY'
import sqlite3
RUN_ID = "2026-12-21T21:00:00"
c = sqlite3.connect("/output/detections.db")
n = c.execute("DELETE FROM detection_ai_judgements WHERE run_id = ? AND status = 'failed'", (RUN_ID,)).rowcount
c.commit()
print("deleted", n)
PY
```

`detection_ai_judgements` は費用の記録も兼ねるので、消した行の費用は累計と実行履歴からも消えます。400・413 の失敗は課金されていない（費用 0）ので実害はありません。`max_tokens`・`invalid_output` の失敗は課金済みなので、消すとその分が画面の費用から消え、再判定でもう一度課金されます。

**オフにする**

設定画面でチェックを外して保存すると、「AI判定」ボタン・状態・検出カードの判定と費用が画面から消えます。保存済みの判定と費用の記録（`detections.db` の `detection_ai_judgements`）は消えず、オンに戻すとそのまま表示されます。キーを削除した場合も、トグルの値にかかわらずオフと同じ動きになります。設定画面の実行履歴と累計は、オフのときも見られます。

### 手動録画（v3.2.0+）

カメラライブ画面（`/cameras`）から、カメラごとに手動録画を予約・管理できます。

- **録画予約**: 開始時刻と録画秒数を指定して予約。開始時刻を空欄にすると即時開始。
- **録画停止**: 予約中・録画中の場合に停止ボタンで中断可能。
- **録画ファイルの保存先**: `./detections/<camera>/manual_recordings/` 配下に MP4 として保存されます。
- **音声コーデック制限（v3.2.1+）**: RTSP ストリームの音声が pcm_alaw の場合、音声トラックを除いた映像のみの MP4 として保存されます。
- **サムネイル自動生成（v3.2.1+）**: 録画完了後に同名の JPEG サムネイルが自動生成され、検出一覧カレンダーからプレビュー・削除が可能になります。
- **一覧からの削除**: 検出一覧に手動録画が表示され、「削除」ボタンで MP4 とサムネイルをまとめて削除できます。

録画状態は `GET /camera_recording_status/{index}` で確認できます（`state`: `idle` / `scheduled` / `recording` / `completed` / `stopped`）。

### WebRTC ライブ表示運用

- `--streaming-mode webrtc` で生成した構成では、`go2rtc` コンテナが追加されます。
- `go2rtc.yaml` の `webrtc.candidates` は既定でローカル IP を自動検出して設定されます。
- ブラウザ開発者ツールに `srflx` candidate が見えても、`host` candidate が同時に返っていて画面表示が `RTC` なら正常です。

### YouTube Live配信（v3.3.0+）

`streamers` ファイルでYouTubeストリームキーを設定したカメラは、ダッシュボードのカメラライブ画面に「YouTube配信」ボタンが表示されます。

**配信開始**: 「YouTube配信」ボタンをクリック → 確認ダイアログで「OK」
**配信停止**: 「配信中 LIVE」ボタンをクリック → 確認ダイアログで「OK」

配信状態は10秒間隔で自動更新されます。配信は dashboard コンテナ内の ffmpeg サブプロセスが管理するため、dashboard コンテナを再起動すると配信は停止します。

**ストリームキーの変更手順**:

1. `streamers` ファイルのYouTubeキーを更新
2. `python3 generate_compose.py --streaming-mode webrtc` で再生成
3. `./meteor-docker.sh restart` で反映

**トラブルシューティング**:

- YouTube Studioで「配信が始まらない」→ カメラのRTSPがH.264であることを確認
- 「音声がない」→ dashboard コンテナの ffmpeg が PCMA→AAC 変換を行うので通常は自動対応
- ボタンが表示されない → `streamers` に `youtube:KEY` が正しく設定されているか確認

### ダッシュボードからのカメラ設定（一括／個別）（/settings）

ダッシュボード左サイドバーの「設定」から、全カメラへ一括、または特定 1 カメラのみへ個別に設定を反映できます。

ツールバーの「対象カメラ」ドロップダウンで適用先を選びます（v3.16.0+）。

- **全カメラ**（既定）: `全カメラに適用` ボタンが `POST /camera_settings/apply_all` を実行し、全カメラへ同じ設定を反映。
- **特定カメラ**（例: `camera1`）: `<カメラ名> に適用` ボタンが `POST /camera_settings/apply_one` を実行し、そのカメラの `runtime_settings/<camera>.json` のみ更新。他カメラは変化しません。

ボタン操作:
- `現在値を読み込む`: 選択中の対象カメラの現在設定をフォームへ反映（対象を切り替えただけでは自動反映しません。未保存の編集を誤って上書きしないため、明示操作です）。

反映タイミング（一括・個別とも同じ）:
- 即時反映（再起動不要）:
  - 検出しきい値、追跡/結合、誤検出抑制（`nuisance_*`）など
- 自動再起動で反映（再ビルド不要）:
  - `sensitivity`, `scale`, `buffer`, `extract_clips`

起動時依存項目は `output/runtime_settings/<camera>.json` に保存され、
コンテナ再起動後も維持されます。
この `<camera>` は内部名です。`CAMERA_NAME_DISPLAY` を設定していても、保存ファイル名やディレクトリ名には表示名ではなく内部名が使われます。

#### カメラ交換時の個別調整手順（v3.16.0+）

カメラを交換したり、設置環境の差（光害・画角・ノイズ源）で 1 台だけ調整したい場合の手順です。

1. `/settings` を開く。
2. 「対象カメラ」ドロップダウンで調整したいカメラを選ぶ。
3. `現在値を読み込む` を押し、そのカメラの現在設定をフォームに反映する。
4. パラメータを調整する（差分はハイライト表示される）。
5. `<カメラ名> に適用` を押す。そのカメラの `runtime_settings/<camera>.json` のみが更新され、他カメラの設定は変わらない。
6. 即時反映項目はその場で、`sensitivity`/`scale`/`buffer`/`extract_clips` は当該カメラの自動再起動で反映される。

### 停止

```bash
# 通常停止（コンテナを削除）
./meteor-docker.sh stop

# データを保持したまま一時停止（再起動が速い）
docker compose stop
```

### 再起動

```bash
# コンテナを再起動（設定変更時など）
./meteor-docker.sh restart
```

---

## アップデート手順

コードを更新した後にリモートホストへ反映する標準手順です。

### パターン1: Pythonファイルのみ変更した場合

コンテナイメージに影響しない変更（テンプレート、設定読み込みロジック等）は
コンテナを再ビルドせず `docker compose restart` で反映できます。

```bash
# 1. 最新コードを取得
git pull

# 2. コンテナを再起動（イメージはそのまま）
./meteor-docker.sh restart
```

### パターン2: Dockerfileや requirements.txt を変更した場合

パッケージ追加・Dockerfileの変更は完全な再ビルドが必要です。

```bash
# 1. 最新コードを取得
git pull

# 2. docker-compose.yml を再生成（streamers が変わった場合のみ）
python3 generate_compose.py

# 3. 変更対象のサービスを再ビルド（例: dashboard のみ）
docker compose build --no-cache dashboard

# 全サービスを再ビルドする場合
./meteor-docker.sh build

# 4. コンテナを再起動
docker compose up -d
```

### パターン3: streamers ファイルを変更した場合

カメラの追加・削除・YouTube キー変更などは `generate_compose.py` の再実行が必要です。

```bash
# 1. streamers を編集
vim streamers

# 2. docker-compose.yml と go2rtc.yaml を再生成
python3 generate_compose.py

# 3. コンテナを再起動
./meteor-docker.sh restart
```

!!! note "go2rtc 再起動が必要"
    go2rtc.yaml を変更した場合は go2rtc コンテナも再起動してください: `docker compose restart go2rtc`

### アップデート後の確認

```bash
# コンテナがすべて Up になっているか確認
./meteor-docker.sh status

# ダッシュボードのバージョンを確認
curl -s http://localhost:8080/health | jq .version

# エラーが出ていないか確認
./meteor-docker.sh logs dashboard | grep -i error
```

---

## バージョン別マイグレーション

旧バージョンから更新する際は、以下の手順を**必ず起動前に**実施してください。各スクリプトは冪等性を保つように設計されています（再実行しても壊れない）。

### v3.6.0 → SQLite 化アップデート

v3.6.0 以降、検出データの正本は `$DETECTIONS_DIR/detections.db`（SQLite）に移行しました。検出エンジン自体は引き続き `detections.jsonl` に追記しますが、ダッシュボードは SQLite を参照します。

**移行タイミング:** v3.6.0 以上のイメージに初めて更新するとき、1度だけ実行

```bash
# 仮想環境を有効化（ホスト上で実行。Docker コンテナ内でも可）
source .venv/bin/activate

# 既存 JSONL → SQLite に一括取り込み
python scripts/migrate_jsonl_to_sqlite.py
```

**挙動と安全性:**

- `INSERT OR IGNORE` による冪等実行（何度実行しても重複しない）
- 既存の `detections.jsonl` は**削除されない**（ロールバックソースとして保持）
- `detection_labels.json` があれば同時に SQLite のラベル列へ取り込まれる

**ロールバック:** SQLite を使わない状態に戻したい場合は `$DETECTIONS_DIR/detections.db` を削除するだけ。JSONL は残っているため検出データは失われない。

詳細は [DETECTION_STORE.md](DETECTION_STORE.md) を参照してください。

### v3.11.0 → カメラ名インデックス化アップデート

!!! warning "破壊的マイグレーション"
    `migrate_camera_dirs.py` はディレクトリ移動と SQLite の `UPDATE` を伴います。**最初の実行は必ず `--dry-run` を付け**、コンテナを停止し、`detections/` をバックアップしてから実行してください。

v3.11.0 以降、`generate_compose.py` は `CAMERA{i}_NAME = camera{i}` を固定で書き出します。旧 IP 含みの内部名（例: `camera1_10_0_1_25`）が検出ディレクトリや SQLite に残っている場合は、プロジェクトルート直下の `migrate_camera_dirs.py` で移行します。

**移行タイミング:** v3.11.0 以上のイメージに初めて更新するとき、1度だけ実行

```bash
# 0. コンテナを停止し、バックアップを取る
./meteor-docker.sh stop
cp -a detections detections.bak_$(date +%Y%m%d_%H%M%S)

# 1. 必ず dry-run で内容を確認
python migrate_camera_dirs.py --dry-run

# 2. 問題なければ本実行（対話確認あり）
python migrate_camera_dirs.py

# 3. 非対話実行する場合
python migrate_camera_dirs.py --yes

# 対象ディレクトリを明示する場合
python migrate_camera_dirs.py --detections-dir /mnt/vol/detections
```

**事前準備（必須）:**

- `detections/` を `tar` 等でバックアップする
- コンテナを停止した状態で実行する（書き込み競合を避けるため）

**挙動:**

- `detections/camera{i}_*/` 配下のメディアファイル（`.mp4` / `.jpg` / `.png`）を `detections/camera{i}/` へ `rename` で移動（同名衝突時は `_1`, `_2` ... のサフィックス付与）
- `detections.jsonl` はマージ追記（バイナリ単位）
- `detections.db` の `camera` 列および `clip_path` / `image_path` / `composite_original_path` / `alternate_clip_paths` を `replace()` で旧名→新名へ一括更新
- 実行前に `detections.db` を `detections.db.bak_<timestamp>` として自動バックアップ
- 完了後、元の `camera{i}_*/` は `camera{i}_*.migrated_<timestamp>/` にリネームして残置（動作確認後に手動削除可）

**ロールバック手順:**

問題が発生した場合は、以下で元の状態に戻せます（タイムスタンプは実行時のものに置換）。

```bash
# SQLite DB を戻す
cp detections/detections.db.bak_<timestamp> detections/detections.db

# 元ディレクトリに戻す（必要に応じて）
for d in detections/camera*_*.migrated_<timestamp>; do
    mv "$d" "${d%.migrated_<timestamp>}"
done

# 新しい camera{i} ディレクトリは未処理のまま残るため、事前に撮っておいた
# detections.bak_<日時> から全量復元するのが安全
```

詳細は [CONFIGURATION_GUIDE.md](CONFIGURATION_GUIDE.md) の「カメラ命名規則（v3.11.0+）」節および [DETECTION_STORE.md](DETECTION_STORE.md#トラブルシューティング) を参照してください。

---

## 運用スクリプト一覧

`scripts/` 配下および一部プロジェクトルートに、検出データの移行・救済・調査を行うスタンドアロンスクリプトが用意されています。詳細な引数・挙動は [SCRIPTS_REFERENCE.md](SCRIPTS_REFERENCE.md) を参照してください。

| スクリプト | 配置 | 用途 | 冪等性 | 破壊性 |
|---|---|---|---|---|
| `migrate_jsonl_to_sqlite.py` | `scripts/` | v3.6.0+ の初回 SQLite 取り込み | ○ [^idem1] | JSONL 非破壊 |
| `migrate_camera_dirs.py` | プロジェクトルート | v3.11.0+ のカメラ名インデックス化 | ○ [^idem2] | DB/ディレクトリを書き換え [^destr1] |
| `migrate_detection_ids.py` | `scripts/` | 検出IDの再発番・付与漏れ補修 | ○ | JSONL を書き換え |
| `rescue_orphan_detection_files.py` | `scripts/` | JSONL に存在しない孤立ファイルを検知・救済 | ○ | `--apply` 指定時のみ JSONL 追記 |
| `import_from_other_system.py` | `scripts/` | 別マシンの `detections/` を取り込む | ○ [^idem3] | `--apply` 指定時のみコピー・DB更新 |
| `merge_detection_directories.py` | `scripts/` | 2 つの検出ディレクトリを統合 | ○ [^idem4] | `--apply` 指定時のみファイル移動 [^destr2] |
| `transfer_detections.py` | `scripts/` | ZIP エクスポート/インポート（TUI） | ○ [^idem5] | export は読み込みのみ、import は `--apply` 指定時のみ書き込み |
| `dump_detections_db.py` | `scripts/` | SQLite の内容をダンプ（table/JSON/CSV） | ○ | なし（読み取り専用） |

[^idem1]: `INSERT OR IGNORE` により重複行は無視
[^idem2]: `--dry-run` を明示しない限り**本実行**する点に注意。自動バックアップ (`detections.db.bak_<timestamp>`) あり
[^idem3]: 既存ファイルは上書きしない
[^idem4]: `--apply` までは副作用なし。ただし JSONL は追記ベースで再実行時にも`.jsonl` ファイルへ追加する設計のため、**同じマージを 2 回走らせると一時的に重複行が増える**（SQLite 同期時には `id` で重複排除される）
[^idem5]: import 側は `--apply` 指定時のみ副作用が発生
[^destr1]: 自動バックアップあり
[^destr2]: `--cleanup-source` 指定時は空になった元ファイル・ディレクトリも削除

!!! note "`migrate_camera_dirs.py` の配置について"
    `migrate_camera_dirs.py` のみプロジェクトルートに配置されています。これはカメラ名インデックス化が初回アップデート時の 1 回限り・起動前に実行する特殊なオペレーションであるためです。

---

## meteor-docker.sh コマンドリファレンス

### start - システム起動

```bash
./meteor-docker.sh start
```

**動作**:
- `docker compose up -d` を実行
- バックグラウンドで全コンテナを起動
- 起動状態を表示

**出力例**:
```
[INFO] 流星検出を起動中...
[+] Running 4/4
 ✔ Container meteor-camera1    Started
 ✔ Container meteor-camera2    Started
 ✔ Container meteor-camera3    Started
 ✔ Container meteor-dashboard  Started
[INFO] 起動完了
NAME                 IMAGE                  STATUS
meteor-camera1       meteo-camera1          Up 2 seconds
meteor-camera2       meteo-camera2          Up 2 seconds
meteor-camera3       meteo-camera3          Up 2 seconds
meteor-dashboard     meteo-dashboard        Up 1 second
```

---

### stop - システム停止

```bash
./meteor-docker.sh stop
```

**動作**:
- `docker compose down` を実行
- 全コンテナを停止・削除
- ネットワークを削除
- **検出結果(./detections/)は保持される**

---

### restart - 再起動

```bash
./meteor-docker.sh restart
```

**動作**:
- `docker compose restart` を実行
- 各コンテナを順次再起動
- イメージは再ビルドしない

**使用場面**:
- 設定変更後
- コンテナの動作が不安定な時
- メモリリーク対策

---

### status - 状態確認

```bash
./meteor-docker.sh status
```

**動作**:
1. コンテナ状態を表示
2. リソース使用状況を表示
3. 各カメラの検出結果数を表示

**出力例**:
```
=== コンテナ状態 ===
NAME                 STATUS          PORTS
meteor-camera1       Up 2 hours      0.0.0.0:8081->8080/tcp
meteor-camera2       Up 2 hours      0.0.0.0:8082->8080/tcp
meteor-camera3       Up 2 hours      0.0.0.0:8083->8080/tcp
meteor-dashboard     Up 2 hours      0.0.0.0:8080->8080/tcp

=== リソース使用状況 ===
CONTAINER         CPU %    MEM USAGE / LIMIT    MEM %
meteor-camera1    45.2%    312.5MiB / 8GiB      3.82%
meteor-camera2    42.8%    305.1MiB / 8GiB      3.73%
meteor-camera3    44.1%    318.2MiB / 8GiB      3.88%
meteor-dashboard  2.5%     78.3MiB / 8GiB       0.95%

=== 検出結果 ===
  camera1: 15件 (最新: 2026-02-02 06:55)
  camera2: 8件 (最新: 2026-02-02 05:32)
  camera3: 12件 (最新: 2026-02-02 07:01)
```

---

### logs - ログ表示

```bash
# 全コンテナのログ（リアルタイム）
./meteor-docker.sh logs

# 特定カメラのログ
./meteor-docker.sh logs camera1

# ダッシュボードのログ
./meteor-docker.sh logs dashboard

# Ctrl+Cで終了
```

**ログの色分け**:
- 白: 通常のメッセージ
- 緑: 情報メッセージ [INFO]
- 黄: 警告メッセージ [WARN]
- 赤: エラーメッセージ [ERROR]

**重要なログメッセージ**:
```
# 正常動作
接続成功: 1920x1080 @ 30.0fps
検出開始 (Ctrl+C で終了)

# 流星検出
[06:55:33] 流星検出 #1
  長さ: 135.6px, 時間: 0.44秒
  保存: meteor_20260202_065533.mp4

# 警告
接続失敗: rtsp://...
```

---

### build - イメージ再ビルド

```bash
./meteor-docker.sh build
```

**動作**:
- `docker compose build --no-cache` を実行
- キャッシュを使わず完全にビルド
- 時間がかかる（5-10分程度）

**使用場面**:
- コードを変更した時
- requirements.txtを変更した時
- Dockerfileを変更した時

---

### rebuild - ビルドして再起動

```bash
./meteor-docker.sh rebuild
```

**動作**:
- `docker compose build --no-cache` を実行
- `docker compose down` で停止
- `docker compose up -d` で再起動

**使用場面**:
- ビルド結果をすぐ反映したい時
- コンテナを一度止めてクリーンに起動し直したい時

---

### generate - docker-compose.yml再生成

```bash
# 基本
./meteor-docker.sh generate

# オプション付き
./meteor-docker.sh generate --sensitivity high --enable-time-window true
```

**動作**:
- `generate_compose.py` を実行
- streamersファイルから docker-compose.yml を生成

**使用場面**:
- カメラを追加・削除した時
- 設定を一括変更したい時

---

### clean - 古い検出結果削除

```bash
./meteor-docker.sh clean
```

**動作**:
- 7日以上前のファイルを削除
- 確認プロンプト表示

**出力例**:
```
[WARN] 古い検出結果を削除しますか？ (y/N)
y
[INFO] 7日以上前のファイルを削除しました
```

---

### cleanup - 未使用リソース削除

```bash
./meteor-docker.sh cleanup
```

**動作**:
1. このプロジェクトの古いDockerイメージを削除
2. 停止中のコンテナを削除
3. ディスク使用状況を表示

**出力例**:
```
[INFO] このプロジェクトの古いイメージを削除します...

=== meteo-camera1 の全バージョン ===
REPOSITORY      TAG       IMAGE ID       SIZE
meteo-camera1   latest    abc123def456   450MB
meteo-camera1   <none>    def789ghi012   445MB

[INFO] 1個の未使用イメージを削除しました
[INFO] このプロジェクトの停止中コンテナを削除します...
[INFO] ディスク使用状況:
TYPE            TOTAL     ACTIVE    SIZE
Images          15        4         2.1GB
Containers      4         4         150MB
Local Volumes   2         2         1.5GB
```

**使用場面**:
- ディスク容量が不足している時
- イメージを何度もビルドした後
- 定期メンテナンス

---

## ログの監視

### ログの永続化（v3.3.1+）

v3.3.1 以降、すべてのコンテナのログはホスト側の `./logs/` ディレクトリにマウントされます。
コンテナを再ビルド・削除してもログは失われません。

#### 生成されるログファイル

| ファイル | 内容 | ローテーション |
|---|---|---|
| `logs/dashboard.log` | ダッシュボードの Python ログ | 10MB × 5世代（Python） |
| `logs/camera1.log`（camera2, 3 …） | 各カメラコンテナの stdout/stderr | 10MB × 5世代（Python） |
| `logs/ffmpeg_youtube_3.log`（N はカメラ番号） | YouTube 配信 ffmpeg の出力 | 起動ごとに追記 |

> Docker コンテナ自体のログ（`docker compose logs`）は json-file ドライバで 10MB × 3 ファイルに回転します。

#### ログファイルの確認

```bash
# ダッシュボードのログをリアルタイムで確認
tail -f ./logs/dashboard.log

# カメラ1のログを確認
tail -f ./logs/camera1.log

# YouTube ffmpeg の出力を確認（カメラ3の場合）
tail -f ./logs/ffmpeg_youtube_3.log

# エラーのみ抽出
grep -i error ./logs/dashboard.log
```

#### logs/ ディレクトリの容量管理

各ログは Python の `RotatingFileHandler` によって自動的に回転します。
最大容量は `(10MB × 5世代) × コンテナ数` 程度です。

不要になった古いローテートファイル（`.log.1`〜`.log.5`）は手動削除できます:

```bash
# ローテート済みファイルのみ削除（最新の .log は残す）
rm -f ./logs/*.log.[1-9]
```

---

### ログレベルと内容

#### 検出コンテナのログ

```bash
./meteor-docker.sh logs camera1
```

**主要メッセージ**:

| メッセージ | 意味 | 対応 |
|-----------|------|------|
| `接続中...` | RTSP接続試行中 | 正常 |
| `接続成功: 1920x1080 @ 30.0fps` | ストリーム接続成功 | 正常 |
| `検出開始 (Ctrl+C で終了)` | 検出処理開始 | 正常 |
| `接続失敗: rtsp://...` | RTSP接続失敗 | 要確認 |
| `[06:55:33] 流星検出 #1` | 流星検出 | 正常 |
| `稼働: 60.0分, 検出: 5個` | 1時間ごとの統計 | 正常 |

#### ダッシュボードのログ

```bash
./meteor-docker.sh logs dashboard
```

**主要メッセージ**:
```
Dashboard starting on port 8080
Cameras: 3
  - camera1 (192.0.2.25): http://localhost:8081
  - camera2 (192.0.2.3): http://localhost:8082
  - camera3 (192.0.2.11): http://localhost:8083

Open http://localhost:8080/ in your browser
```

### ログのフィルタリング

```bash
# エラーのみ表示
./meteor-docker.sh logs camera1 2>&1 | grep ERROR

# 流星検出のみ表示
./meteor-docker.sh logs camera1 2>&1 | grep "流星検出"

# 最新100行のみ表示
docker compose logs camera1 --tail=100
```

---

## 状態確認

### Webブラウザで確認

最も簡単な確認方法:

```
http://localhost:8080/  (ダッシュボード)
```

**確認項目**:
- ストリーム接続状態（緑●: 正常、赤●: 異常）
- 検出処理状態（緑●: 待機中、赤●点滅: 検出中）
- 総検出数
- 最近の検出リスト

### コマンドラインで確認

```bash
# 簡易確認
./meteor-docker.sh status

# 詳細確認
docker compose ps -a
docker stats --no-stream
```

### APIで確認

```bash
# カメラ1の統計情報
curl http://localhost:8081/stats | jq

# ダッシュボードの検出一覧
curl http://localhost:8080/detections | jq
```

---

## ディスク容量管理

### 検出結果のサイズ見積もり

| 項目 | サイズ（1件あたり） |
|-----|-------------------|
| クリップ動画（4秒@30fps） | 約2-5MB |
| コンポジット画像 | 約200-500KB |
| JSON行 | 約200B |

**1日の見積もり**（検出数10件/日の場合）:
- クリップあり: 約30-50MB/日
- クリップなし: 約2-5MB/日

### 容量確認

```bash
# 検出結果のディスク使用量
du -sh ./detections/

# カメラ別の使用量
du -sh ./detections/*/

# ファイル数
find ./detections -type f | wc -l
```

### 自動クリーンアップの設定

#### 方法1: cronで定期実行

```bash
# crontabに追加
crontab -e

# 毎週日曜日の深夜2時に古いファイルを削除
0 2 * * 0 cd /path/to/meteo && find ./detections -type f -mtime +7 -delete
```

#### 方法2: systemdタイマーで実行

```bash
# /etc/systemd/system/meteor-cleanup.service
[Unit]
Description=Meteor Detection Cleanup

[Service]
Type=oneshot
WorkingDirectory=/path/to/meteo
ExecStart=/usr/bin/find ./detections -type f -mtime +7 -delete

# /etc/systemd/system/meteor-cleanup.timer
[Unit]
Description=Meteor Detection Cleanup Timer

[Timer]
OnCalendar=weekly
Persistent=true

[Install]
WantedBy=timers.target

# 有効化
sudo systemctl enable meteor-cleanup.timer
sudo systemctl start meteor-cleanup.timer
```

### 手動クリーンアップ

```bash
# 7日以上前のファイルを削除（対話型）
./meteor-docker.sh clean

# クリップ動画のみ削除（コンポジット画像は残す）
find ./detections -name "*.mp4" -mtime +7 -delete

# 特定カメラのみ削除
find ./detections/camera1 -type f -mtime +7 -delete

# 手動録画ファイルのみ削除（v3.2.0+）
find ./detections -path "*/manual_recordings/*" -mtime +7 -delete
```

手動録画ファイルはダッシュボードの検出一覧の「削除」ボタン（`DELETE /manual_recording/{path}`）でも個別削除できます。

---

## トラブルシューティング

### トラブルシューティングフロー

```mermaid
graph TD
    Start["問題発生"]
    CheckContainer{"コンテナが<br/>起動している？"}
    CheckLogs["ログを確認"]
    CheckRTSP{"RTSP接続<br/>エラー？"}
    CheckDisk{"ディスク容量<br/>不足？"}
    CheckMemory{"メモリ不足？"}

    FixContainer["docker compose up -d"]
    FixRTSP["RTSP URLとネットワークを確認"]
    FixDisk["古いファイル削除<br/>cleanup実行"]
    FixMemory["コンテナ再起動<br/>スケール調整"]

    Resolved["解決"]
    Support["サポートに連絡"]

    Start --> CheckContainer
    CheckContainer -->|"No"| FixContainer
    CheckContainer -->|"Yes"| CheckLogs
    CheckLogs --> CheckRTSP
    CheckRTSP -->|"Yes"| FixRTSP
    CheckRTSP -->|"No"| CheckDisk
    CheckDisk -->|"Yes"| FixDisk
    CheckDisk -->|"No"| CheckMemory
    CheckMemory -->|"Yes"| FixMemory
    CheckMemory -->|"No"| Support

    FixContainer --> Resolved
    FixRTSP --> Resolved
    FixDisk --> Resolved
    FixMemory --> Resolved

    style Start fill:#f8d7da
    style Resolved fill:#dff6e8
    style Support fill:#ffe3c4
```

### よくある問題と解決方法

#### 1. コンテナが起動しない

**症状**:
```bash
./meteor-docker.sh status
# コンテナが表示されない
```

**原因と対策**:

| 原因 | 確認方法 | 対策 |
|-----|---------|------|
| docker-compose.ymlがない | `ls docker-compose.yml` | `python generate_compose.py` |
| Dockerデーモン未起動 | `docker ps` | `sudo systemctl start docker` |
| ポート競合 | `lsof -i :8080` | ポート番号を変更 |
| イメージ未ビルド | `docker images` | `./meteor-docker.sh build` |

**解決手順**:
```bash
# 1. docker-compose.ymlを確認
ls -la docker-compose.yml

# 2. Dockerデーモンを確認
docker ps

# 3. エラーログを確認
docker compose up

# 4. 再ビルドして起動
./meteor-docker.sh build
./meteor-docker.sh start
```

---

#### 2. RTSP接続エラー

**症状**:
```
接続失敗: rtsp://...
```

**原因と対策**:

```bash
# 1. カメラにpingが通るか確認
ping 192.0.2.25

# 2. RTSPポートが開いているか確認
nc -zv 192.0.2.25 554

# 3. ffmpegで直接接続テスト
ffmpeg -i "rtsp://user:pass@192.0.2.25/live" -frames:v 1 test.jpg

# 4. streamersファイルを確認
cat streamers

# 5. 認証情報を確認
# ユーザー名・パスワードが正しいか
```

**チェックリスト**:
- [ ] カメラの電源が入っているか
- [ ] ネットワークケーブルが接続されているか
- [ ] IPアドレスが正しいか
- [ ] ユーザー名・パスワードが正しいか
- [ ] ファイアウォールでポート554が開いているか
- [ ] カメラ側のRTSP機能が有効か

---

#### 3. ディスク容量不足

**症状**:
```
Error: No space left on device
```

**確認**:
```bash
# ディスク使用量を確認
df -h

# 検出結果のサイズ
du -sh ./detections/

# Dockerのディスク使用量
docker system df
```

**対策**:
```bash
# 1. 古い検出結果を削除
./meteor-docker.sh clean

# 2. 未使用Dockerリソースを削除
./meteor-docker.sh cleanup

# 3. クリップ動画を無効化（設定変更）
# docker-compose.ymlで EXTRACT_CLIPS=false

# 4. より積極的なクリーンアップ
docker system prune -a --volumes
```

---

#### 4. メモリ不足・CPUが高い

**症状**:
```bash
./meteor-docker.sh status
# CPU %が常時90%以上
# MEM %が常時80%以上
```

**対策**:

```bash
# 1. コンテナを再起動（メモリリーク対策）
./meteor-docker.sh restart

# 2. 処理スケールを下げる
python generate_compose.py --scale 0.25

# 3. カメラ数を減らす
# streamersファイルからカメラを削除

# 4. リソース制限を設定
# docker-compose.ymlに追加:
#   deploy:
#     resources:
#       limits:
#         cpus: '0.5'
#         memory: 512M
```

---

#### 5. ストリームが表示されない

**症状**:
- ダッシュボードでカメラ映像が「接続中...」のまま

**確認**:
```bash
# カメラコンテナが動いているか
./meteor-docker.sh status

# カメラのログを確認
./meteor-docker.sh logs camera1

# ブラウザで直接アクセス
open http://localhost:8081/
```

**対策**:
```bash
# カメラコンテナを再起動
docker compose restart camera1

# ブラウザのキャッシュをクリア
# Ctrl+Shift+R (強制リロード)
```

---

## バックアップとリストア

### バックアップ対象

1. **検出結果**: `./detections/`
2. **設定ファイル**: `streamers`, `docker-compose.yml`
3. **カスタマイズしたコード**: `*.py`

### バックアップ手順

```bash
# 日付付きバックアップ
DATE=$(date +%Y%m%d)
tar -czf meteor-backup-${DATE}.tar.gz \
    detections/ \
    streamers \
    docker-compose.yml

# リモートサーバーにコピー
scp meteor-backup-${DATE}.tar.gz user@backup-server:/backups/

# クラウドストレージにアップロード（例: AWS S3）
aws s3 cp meteor-backup-${DATE}.tar.gz s3://my-bucket/backups/
```

### 自動バックアップ

```bash
# backup.sh
#!/bin/bash
DATE=$(date +%Y%m%d)
BACKUP_DIR="/path/to/backups"
cd /path/to/meteo

tar -czf ${BACKUP_DIR}/meteor-backup-${DATE}.tar.gz \
    detections/ streamers docker-compose.yml

# 30日以上前のバックアップを削除
find ${BACKUP_DIR} -name "meteor-backup-*.tar.gz" -mtime +30 -delete

# crontabに登録
# 0 3 * * * /path/to/backup.sh
```

### リストア手順

```bash
# システムを停止
./meteor-docker.sh stop

# バックアップを展開
tar -xzf meteor-backup-20260202.tar.gz

# システムを起動
./meteor-docker.sh start
```

---

## パフォーマンス監視

### リアルタイム監視

```bash
# Docker stats（リアルタイム）
docker stats

# top風表示
docker stats --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}"

# htopで監視
htop

# 検出状況の監視（1分ごと）
watch -n 60 './meteor-docker.sh status'
```

### メトリクス収集

```bash
# リソース使用履歴をログに記録
while true; do
    echo "$(date) $(docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemPerc}}')" \
        >> /var/log/meteor-stats.log
    sleep 300  # 5分ごと
done
```

### アラート設定例

```bash
# alert.sh - CPU使用率90%超えで通知
#!/bin/bash
CPU=$(docker stats --no-stream --format "{{.CPUPerc}}" meteor-camera1 | sed 's/%//')
if (( $(echo "$CPU > 90" | bc -l) )); then
    echo "Alert: Camera1 CPU usage is ${CPU}%" | mail -s "Meteor Alert" admin@example.com
fi
```

---

## 定期メンテナンス

### 日次

```bash
# 状態確認
./meteor-docker.sh status

# ログ確認（エラーの有無）
./meteor-docker.sh logs | grep -i error

# ディスク容量確認
df -h
```

### 週次

```bash
# コンテナ再起動（メモリリーク対策）
./meteor-docker.sh restart

# バックアップ実行
./backup.sh

# ローテート済みログの掃除（任意）
rm -f ./logs/*.log.[1-9]
```

### 月次

```bash
# 古い検出結果の削除
./meteor-docker.sh clean

# 未使用Dockerリソースの削除
./meteor-docker.sh cleanup

# 検出統計の確認
find ./detections -name "*.mp4" | wc -l
```

---

## 関連ドキュメント

- [DOCKER_ARCHITECTURE.md](DOCKER_ARCHITECTURE.md) - Docker構成の詳細
- [CONFIGURATION_GUIDE.md](CONFIGURATION_GUIDE.md) - 設定方法
- [SECURITY.md](SECURITY.md) - セキュリティガイド
- [API_REFERENCE.md](API_REFERENCE.md) - API仕様
