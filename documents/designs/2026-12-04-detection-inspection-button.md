# 設計書: 検出一覧の「検査」ボタン（未ラベル検出のオフライン自動判定と、印付き検出の確認・削除）

- 作成日: 2026-12-04
- ステータス: 設計済み・未実装
- 対象プロジェクト: meteo (Meteor Event Tracking and Early Observation)
- 要件トレーサビリティ: ユーザー要件（2026-12-04）「検査ボタンで未ラベルの検出クリップをまとめて検査し、流星らしくないものに『自動判定：流星でないかも』の印を付ける。一覧で確かめて一括削除する。リアルタイム判定・自動削除はしない」
- 判定アルゴリズムの出典: `scripts/analyze_track_features.py`（未コミット）の `read_frames` / `blobs_per_frame` / `segment_clean_coverage`。12/1〜12/4 のラベル付き73件で完全分離（流星の最小 0.617、非流星の最大 0.424）
- 変更禁止ファイルへの変更: なし（`meteor_detector_common.py` / `meteor_detector_realtime.py` / `astro_utils.py` は読み取りのみ）

---

## 1. 背景・目的

鳥・コウモリ・航空機などの誤検出が多く、ユーザーが1件ずつ動画を見て「それ以外」にラベルを付け、削除している。オフライン調査で、特徴量 `seg_clean_coverage` を 0.5 で切ると、ラベル付き73件の流星と非流星が完全に分かれた。

この判定をダッシュボードから実行できるようにする。目的は次の2つ。

1. 未ラベルの検出に「自動判定：流星でないかも」の印を付け、ユーザーの確認と削除の手間を減らす。
2. 印を人のラベルと別の列に保存し、2週間後に人のラベルと突き合わせて精度を検証できるようにする。

リアルタイム判定はしない。自動削除もしない。削除は常にユーザーの操作で行う。

## 2. 要件

### 2.1 機能要件

| ID | 要件 |
|---|---|
| F1 | 検出一覧に「検査」ボタンを置く。押すと未ラベル・未検査の検出をバックグラウンドで1件ずつ検査する |
| F2 | 検査対象は DB 上で `label = ''`（NULL も含む）かつ `deleted = 0` で、検査結果がまだ無い検出 |
| F3 | 一度検査した検出は、結果（判定不能・エラーを含む）を保存し、再検査しない |
| F4 | 検査結果（値・判定・検査日時・アルゴリズムの版・判定不能の理由）を `detections.db` に保存する |
| F5 | 印は人のラベル（`label` 列）とは別に保存し、`label` 列には一切書き込まない |
| F6 | 進捗（対象件数・済み件数・印の件数・判定不能件数・エラー件数）を画面で見られる |
| F7 | 二重起動を防ぐ（実行中に押しても新しい検査は始まらない） |
| F8 | 印の付いた未ラベル検出を、日付をまたいで一覧表示できる |
| F9 | 一覧上で印付きの検出を選び、ユーザーの確認後に削除できる |

### 2.2 非機能要件

| ID | 要件 |
|---|---|
| N1 | 判定はダッシュボードコンテナで行う。変更禁止ファイルには触れない |
| N2 | 本番 greeng4（Intel N100、検出コンテナ3台稼働）で検出処理を妨げない。検査スレッドは nice 19・デコード1スレッド・1件ごとの休止で動かす（6.1「CPU の使い方」） |
| N3 | 判定値はオフライン調査スクリプトと同じ値になる（移植で数値を変えない） |
| N4 | クリップのパスは `DETECTIONS_DIR` 配下に収まることを確認してから開く（SECURITY.md のパストラバーサル対策に従う） |
| N5 | 既存 API・既存の DB を壊さない。既存 DB は再起動だけで新しいテーブルが追加される |
| N6 | 新しい設定項目（環境変数）は追加しない。閾値・版は定数で持つ |

## 3. 現状の確認結果（コードで確認した事実）

設計の前提にした事実。行番号は 2026-12-04 時点。

| 項目 | 確認結果 | 根拠 |
|---|---|---|
| 依存ライブラリ | `requirements-docker.txt` に `opencv-python-headless>=4.5.0` と `numpy>=1.20.0` がある | `requirements-docker.txt` |
| ダッシュボードイメージへの導入 | `Dockerfile.dashboard` が `pip install -r requirements-docker.txt` を実行する。ソースは `COPY dashboard*.py .` と `COPY detection_store.py .` | `Dockerfile.dashboard` |
| ダッシュボードの cv2 利用 | 現状 `dashboard*.py` は cv2 を import していない | `grep "import cv2" dashboard*.py` が 0 件 |
| サーバ構成 | Flask の `app.run(threaded=True, use_reloader=False)` で単一プロセス | `dashboard.py:426` |
| スキーマ変更の流儀 | `ALTER TABLE` もバージョン管理も無い。`_SCHEMA_SQL` の `CREATE TABLE IF NOT EXISTS` を `init_db()` が毎回 `executescript` する | `detection_store.py:19-63` |
| DB 接続 | スレッドローカル接続・WAL。別スレッドからは別接続になる | `detection_store.py:45-56` |
| 未ラベルの表現 | DB の `label` は `''`（既定）/ `detected` / `post_detected`。`_build_detections_payload` は `''` を `detected` に丸めて返すため、画面では未ラベルも「流星」が選択済みに見える | `dashboard_routes.py:315-319`, `:333-371`, `dashboard_templates.py:3632` |
| 個別ラベル更新 | `POST /detection_label` は `detected` / `post_detected` のみ受け付ける | `dashboard_routes.py:1058` |
| 既存の一括削除 | `POST /bulk_delete_non_meteor/{camera}` は、そのカメラの **全日付** の `post_detected` を削除し JSONL を書き直す。一方で画面のボタンの件数は **選択中の日付** の件数だけを数える | `dashboard_routes.py:1242-1323`, `dashboard_templates.py:3608-3621` |
| 既存の選択削除 | 「全選択 / 全解除」はリストに表示中のチェックボックスをすべて切り替える。「選択した N 件を削除」は確認ダイアログの後、`selectedDetectionIds`（Set）の **全キー** について `DELETE /detection/{camera}/{id}` を順に呼ぶ。カレンダーで日付を切り替えても `selectedDetectionIds` は消えない（`clear()` は削除完了時の1か所だけ）。つまり、画面に出ていない検出も選択に残っていれば消える | `dashboard_templates.py:3223-3313`, `:3429` |
| 個別削除 | `DELETE /detection/{camera}/{id}` は参照数 0 のファイルだけを消し（`resolve()` と `DETECTIONS_DIR` 配下の確認あり）、DB は論理削除（`deleted=1`）。行は残る | `dashboard_routes.py:929-997` |
| クリップと JSONL の書き込み順 | クリップ・合成画像を書き終えてから JSONL に1行追記する。DB に現れた検出のクリップは書き込み済み | `meteor_detector_realtime.py:1046-1100`（読み取りのみ） |
| クリップ形式 | ローカル DB（4月時点）で `.mp4` 715件、`.mov` 21件 | `detections/detections.db` を sqlite3 で集計 |
| `start_point` / `end_point` | DB の `raw_json` に入っている（フル解像度 px） | `detections/detections.db` の `raw_json` |
| コンテナ内テスト | カメラ用 `Dockerfile` は `tests/` も `dashboard*.py` もコピーしない。`docker-compose.yml` のカメラ・ダッシュボードはソースをマウントしない。CLAUDE.md の `docker compose run --rm <camera名> pytest -q` のままでは新しいテストは走らない | `Dockerfile:36-45`, `docker-compose.yml` |
| CI | `pip install -r requirements.txt`（`opencv-python` を含む）の上で `pytest --cov-fail-under=70` | `.github/workflows/ci.yml:85-89` |

## 4. 設計概要

```
[ブラウザ]                         [dashboard コンテナ（単一プロセス）]
 「検査」ボタン ── POST /inspection/start ──► dashboard_routes.handle_inspection_start
                                              └► dashboard_inspection.start()
                                                   Lock で二重起動を防ぎ、検査スレッドを1本起動
 進捗表示 ◄── GET /inspection/status（3秒ごと）   検査スレッド（os.nice(19)）
                                                   1. detection_store.list_uninspected() で対象を取得
                                                   2. 1件ずつ inspect_clip() → save_inspection()
 一覧の印 ◄── GET /detections                      ※ label 列には書かない
   （auto_suspect / labeled を追加）
 印付き一覧 → 全選択 → 既存の「選択した N 件を削除」── DELETE /detection/{camera}/{id}（既存）
```

- 判定ロジックは新モジュール `dashboard_inspection.py` に移植する。名前を `dashboard_` で始めるので `Dockerfile.dashboard` の `COPY dashboard*.py .` で入り、Dockerfile の変更は要らない。
- 検査結果は新テーブル `detection_inspections` に保存する。既存の `CREATE TABLE IF NOT EXISTS` の流儀に合わせ、マイグレーションスクリプトは作らない。
- 削除は新しい削除 API を作らず、既存の「選択削除」を使う。印付き一覧を表示する画面モードを1つ足すだけにする（判断の理由は 5.1）。

## 5. 検討した選択肢と却下理由

### 5.1 印の付いた検出の一括処理（ユーザー指定の比較項目）

| 案 | 内容 | 判断 |
|---|---|---|
| A | 印の付いた未ラベル検出を「それ以外」（`post_detected`）に一括で変え、既存の「それ以外を一括削除」で消す | 却下 |
| B | 印の付いた検出だけを消すサーバー側の一括削除 API を新設する | 却下 |
| **C（採用）** | 印の付いた未ラベル検出を日付をまたいで一覧表示するモードを足す。ユーザーは動画・画像を見て、流星だったものを「流星」にし、残りを既存の「全選択」と「選択した N 件を削除」で消す | 採用 |

**A を却下した理由**

1. ラベル列に機械の判定が入る。ユーザーが中身を見ずにボタンを押すと、印がそのまま `post_detected` に転記される。2週間後に印と人のラベルを突き合わせると、自分自身との比較になり、精度が実際より高く出る。「人の判断と混ぜない」という確定済みの方針に反する。
2. 既存の一括削除は、ボタンに出る件数（選択日の件数）と実際に消える範囲（カメラの全日付）が食い違っている。印付きの一括変更を全日付に対して行うと、ユーザーの見ていない日付の検出まで巻き込んで消える。

**B を却下した理由**

1. サーバー側で「印付きを全部消す」と、検査が進行中に新しく印が付いた（画面にまだ出ていない）検出まで消える。ユーザーが確認していないものを消すことになる。
2. JSONL の書き直し・参照数の確認・論理削除という削除処理をもう1本持つことになる。既存の `bulk_delete_non_meteor` と `DELETE /detection` の2本で足りており、削除系のコードを増やす理由がない。

**C を採用した理由**

1. 消えるのは、画面に表示され、ユーザーがチェックを入れた ID だけになる。確認していない検出は消えない。
2. 新しい削除コードが要らない。`DELETE /detection/{camera}/{id}` は参照数の確認・パスの境界確認・論理削除を既に備えている。
3. 論理削除なので、削除後も `detections` の行（`deleted=1`）と `detection_inspections` の行が両方残る。2週間後の検証では「印あり・ユーザーが削除」を数えられる。
4. ユーザーが「流星」を押した検出は `label='detected'` が明示的に記録され、印の誤りとして数えられる（6.5 の表示変更が前提）。

**C の弱点**

- 選択削除は1件ずつ `DELETE` を送り、そのたびに一覧キャッシュを作り直す。数百件をまとめて消すと数十秒かかる可能性がある（N100 で1件あたりの時間は未計測）。初回だけの負担なので許容する。遅すぎる場合は、ID 配列を受け取る一括削除 API を後から検討する（今回は作らない）。

### 5.2 検査結果の保存先

| 案 | 判断 |
|---|---|
| `detections` に列を追加（`ALTER TABLE`） | 却下。既存コードに `ALTER TABLE` の仕組みが無く、「列が無ければ足す」処理を新しく書くことになる。`label` と同じ表に置くと、人の判断と機械の判定が混ざりやすい |
| **別テーブル `detection_inspections`（採用）** | `_SCHEMA_SQL` に `CREATE TABLE IF NOT EXISTS` を足すだけで、既存 DB でも起動時に作られる。`bulk_delete_non_meteor` が JSONL を書き直して同期状態をリセットしても、`detections` は `INSERT OR IGNORE` なので行も ID も変わらず、検査結果との対応は保たれる |

### 5.3 実行方式（スレッドかサブプロセスか）

| 案 | 判断 |
|---|---|
| **ダッシュボードプロセス内のスレッド（採用）** | 進捗と二重起動の管理を、既存の `camera-monitor` / `detections-monitor` スレッドと同じ形（モジュール変数 + `Lock`）で書ける。Linux では `nice(2)` は呼んだスレッドだけに効く（man7.org の nice(2)「adds inc to the nice value for the calling thread」、setpriority(2) BUGS「the nice value is a per-thread attribute」）。ただし nice はコンテナ（cgroup）をまたいでは効かない見込みなので、CPU の抑制はデコード1スレッドと1件ごとの休止で行う（6.1「CPU の使い方」）。重い処理は OpenCV のデコードと numpy の配列演算で、主に C の中で動く |
| サブプロセス（`nice -n 19 python -m ...`） | 却下。GIL・メモリの分離では有利だが、進捗の受け渡し・プロセスの後始末・二重起動の判定を別に作る必要がある。スレッドで GIL の影響が問題になったときの代替案として残す（オープンクエスチョン Q5） |
| 検出コンテナ側で判定 | 却下。変更禁止ファイルに近い経路で、リアルタイム判定は要件外 |

### 5.4 判定ロジックの移植範囲

- 参照スクリプトの `blobs_per_frame` は、`over`（差分が閾値を超えた画素）を作った後に、フレームごとに連結成分を数え、塊ごとに `diff[k][lab == j].sum()` を全画面で計算する。手元の M2 で 1920x1080・77フレームのクリップを測ると、この関数全体で 19.9 秒かかった。
- `seg_clean_coverage` が使うのは `over` だけで、`over` は連結成分のループに入る前に確定している。そこで、`over` を作る部分だけを移植し、連結成分・`sky_median`・`composite_diff` は移植しない。値は変わらない。同じ M2 で `over` だけを作ると 0.3〜0.5 秒だった。
- スクリプトを import して使う案は却下。`scripts/` は未コミットで、ダッシュボードイメージにも入らない。

## 6. 詳細設計

### 6.1 判定モジュール `dashboard_inspection.py`（新規）

#### 定数

| 名前 | 値 | 出典 |
|---|---|---|
| `ALGO_VERSION` | `"seg_clean_v1"` | 新規。結果の行に保存する |
| `DIFF_THR` | `20` | スクリプト `DIFF_THR` |
| `OSD_BOX` | `(0, 0, 470, 70)`（半解像度、x0, y0, x1, y1） | スクリプト `OSD_BOX` |
| `CLEAN_OFFSETS` | `(-30, -20, 20, 30)`（半解像度 px） | スクリプト `CLEAN_OFFSETS` |
| `SUSPECT_BELOW` | `0.5` | ユーザー確定の閾値 |
| `MIN_UNIQUE_FRAMES` | `5` | スクリプト `analyze()` の `len(frames) < 5` の判定 |

#### 関数（スクリプトからの移植。数値処理は1行も変えない）

1. `read_frames(path) -> (frames, fps)`
   - スクリプトの `read_frames` と同じ処理。グレースケール化 → 2x2 最大値プーリング → 直前フレームとの `absdiff` がどの画素も `DIFF_THR` を超えないフレームを捨てる。
   - 戻り値は検査に要る `frames` と `fps` だけにしてよい（`idx`・`full_size` は不要。幅は `frames[0].shape` から分かる）。
   - スクリプトとの違いは1点だけ。デコードのスレッド数を1に絞るため、`cv2.VideoCapture(path, cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])` で開く（6.1「CPU の使い方」）。デコード結果の画素値はスレッド数で変わらない想定だが、8.3 の同一性確認で確かめる。手元の OpenCV 5.0.0 に `CAP_PROP_N_THREADS` があることは確認済み。PyPI の最新は 5.1.0.95 で、`requirements-docker.txt` は `>=4.5.0` の下限指定のみ。
2. `compute_over(frames) -> np.ndarray[bool]`
   - スクリプト `blobs_per_frame` の先頭から `over &= ~persistent` までをそのまま移植する。
   - 順序: 中央値背景 → int16 差分 → フレームごとの全体中央値を引く → `> DIFF_THR` → OSD 領域を除く（半解像度の幅が 1280 以上のときだけ。条件式 `stack.shape[2] >= 1280` をそのまま使う）→ 30% 超のフレームで光る画素を除く。
   - 連結成分以降は移植しない（5.4）。
   - メモリを減らすために、値が変わらない範囲で中間配列を `del` してよい（例: `np.stack` の後の `frames` リスト）。
3. `segment_clean_coverage(over, start, end) -> float | None`
   - スクリプトの同名関数をそのまま移植する（5x5 膨張、1px ごとの点、対照線4本、`round(..., 3)`、長さ 3px 未満で `None`）。
4. `inspect_clip(clip_abs_path, start_point, end_point) -> dict`
   - 戻り値: `{"status": "ok"|"skipped"|"error", "coverage": float|None, "suspect": 0|1, "detail": str}`
   - 処理:
     1. `start_point` / `end_point` が無い、または要素数が2でない → `skipped` / `detail="no_points"`
     2. `read_frames`。ユニークフレームが `MIN_UNIQUE_FRAMES` 未満、または `fps` が 0 → `skipped` / `"too_few_frames"`
     3. `compute_over` → 始点・終点に 0.5 を掛けて半解像度にする → `segment_clean_coverage`
     4. 結果が `None`（線分 3px 未満）→ `skipped` / `"short_segment"`
     5. それ以外 → `ok`。`suspect = 1 if coverage < SUSPECT_BELOW else 0`
   - 例外は呼び出し側（ワーカー）で捕まえて `error` にする。

#### 検査ワーカー（同じモジュール内）

モジュール変数で状態を持つ（既存の `_camera_monitor_state` と同じ形）。

```
_lock = threading.Lock()
_thread = None
_state = {"running": False, "total": 0, "done": 0, "suspect": 0,
          "skipped": 0, "error": 0, "started_at": None, "finished_at": None}
```

- `start(db_path, detections_dir) -> (started: bool, total: int)`
  - `_lock` の中で `_thread` が生きていれば `(False, 現在の total)` を返す。
  - 生きていなければ、`detection_store.list_uninspected(db_path)` で対象を取り、`_state` をリセットしてスレッド（`name="detection-inspection"`, `daemon=True`）を起動する。
- ワーカー本体
  1. 最初に `os.nice(19)` を呼ぶ。`OSError` は握りつぶしてログだけ出す（nice を上げる方向は権限不要だが、念のため）。
  2. 対象を1件ずつ処理する（新しい検出から順。`ORDER BY timestamp DESC`）。
     - `clip_path` を `(Path(detections_dir).resolve() / clip_path).resolve()` で解決し、`detections_root in abs_path.parents` でなければ `skipped` / `"bad_path"`。存在しなければ `skipped` / `"clip_missing"`。拡張子では弾かない（`.mov` も OpenCV で読めるものは検査する。読めなければ `too_few_frames` か `error` になる）。
     - `raw_json` を `json.loads` して `start_point` / `end_point` を取る。
     - `inspect_clip` → `detection_store.save_inspection(...)`。例外は `error` / `detail=f"{type(e).__name__}: {e}"`（先頭200文字）として保存する。
     - `_state` の件数を `_lock` の中で更新する。
     - 1件の処理にかかった経過時間と同じだけ `time.sleep` してから次の件に進む（6.1「CPU の使い方」）。
  3. 終わったら `running=False`、`finished_at` を入れる。
- `get_status(db_path) -> dict`
  - `_state` のコピーに、`pending`（`detection_store.count_uninspected(db_path)`、検査待ちの未ラベル件数）を足して返す。
- 処理中にユーザーがラベルを付けたり削除したりしても、対象リストは開始時のまま処理する。削除済みでクリップが消えていれば `clip_missing` で記録される。
- ダッシュボードが再起動すると、スレッドは止まる。保存済みの結果は残り、次に「検査」を押すと未検査分から続く。
#### CPU の使い方（低優先度の実現手段）

nice 19 だけでは、検出コンテナより後回しになるとは言えない。理由は次のとおり。

- Linux の CFS は、グループスケジューリング（`CONFIG_FAIR_GROUP_SCHED`）が有効だと、CPU 時間をまず cgroup の間で `cpu.shares`（cgroup v2 では `cpu.weight`）の比で分ける（kernel.org「CFS Scheduler」の Group scheduler extensions 節）。
- Docker はコンテナごとに cgroup を作る。手元の Docker Desktop は cgroup v2（`docker info`）。
- このため、nice はダッシュボードコンテナの中のスレッド同士の配分にしか効かないと考えられる。検出コンテナ3台とダッシュボードは、同じ重みで CPU を取り合う。greeng4 のカーネル設定と cgroup 構成は確認していない（推論）。

そこで、nice 19 に次の2つを足す。

1. **デコードのスレッドを1本にする**（`CAP_PROP_N_THREADS=1`）。手元の M2 で、2560 幅・43 フレームのデコードだけを測ると、既定ではスレッドが並列に動き、経過 0.13 秒・CPU 0.49 秒だった。1 本にすると経過 0.34 秒・CPU 0.31 秒だった。これで、検査が同時に使う CPU はおおむね1コア以内になる。
2. **1件ごとに、処理にかかった時間と同じだけ休む**。平均の CPU 使用を 0.5 コア程度に抑える。そのぶん所要時間は2倍になる（8.1）。

`os.nice(19)` は残す。ダッシュボード内の HTTP 応答スレッドより後回しにする効果はある。Linux の `nice(2)` は呼んだスレッドだけに効く（man7.org nice(2)「adds inc to the nice value for the calling thread」）。

`cv2.setNumThreads(1)` は呼ばない。プロセス全体の設定で、FFmpeg のデコードスレッドは抑えられない。

検出への影響が許容範囲かどうかは、8.4 の 4（検出コンテナの処理状況）で判断する。影響が出る場合は、検出の時間帯の外（昼間）にだけ検査を許す案を検討する（Q9）。

### 6.2 SQLite スキーマ（`detection_store.py`）

`_SCHEMA_SQL` の末尾に追加する。

```sql
CREATE TABLE IF NOT EXISTS detection_inspections (
    detection_id  TEXT PRIMARY KEY,
    status        TEXT NOT NULL,          -- 'ok' | 'skipped' | 'error'
    coverage      REAL,                   -- seg_clean_coverage。ok 以外は NULL
    suspect       INTEGER NOT NULL DEFAULT 0,  -- 1 = 自動判定：流星でないかも
    detail        TEXT DEFAULT '',        -- skipped / error の理由
    algo_version  TEXT NOT NULL,          -- 例 'seg_clean_v1'
    inspected_at  TEXT NOT NULL           -- ISO 8601（ローカル時刻、秒まで）
);
```

- 外部キーは付けない。`detections` の行は論理削除だけで物理削除されないので、対応が切れない。テストで検査結果だけを挿入しやすくするためでもある。
- 既存 DB では、起動時（および各ハンドラ冒頭）の `init_db()` がこのテーブルを作る。マイグレーションスクリプトは不要。
- ロールバックは、旧版のコードに戻すだけでよい（旧版はこのテーブルを読まない）。テーブルが残っても害はない。

#### 追加する関数

| 関数 | 内容 |
|---|---|
| `list_uninspected(db_path) -> list[dict]` | `SELECT d.id, d.camera, d.clip_path, d.raw_json FROM detections d LEFT JOIN detection_inspections i ON i.detection_id = d.id WHERE d.deleted = 0 AND COALESCE(d.label, '') = '' AND i.detection_id IS NULL ORDER BY d.timestamp DESC` |
| `count_uninspected(db_path) -> int` | 上と同じ条件の `COUNT(*)` |
| `save_inspection(db_path, detection_id, status, coverage, suspect, detail, algo_version)` | `INSERT OR IGNORE`（既存の結果は上書きしない。F3）。`inspected_at` は関数内で現在時刻を入れる |
| `get_inspection_flags(db_path) -> set[str]` | `SELECT detection_id FROM detection_inspections WHERE suspect = 1` |

`query_detections` は変更しない（返す列が変わると既存の呼び出し元に影響するため）。

### 6.3 HTTP API（`dashboard_routes.py` / `dashboard.py`）

いずれもパスやファイル名を引数に取らない。クリップのパスは DB からだけ読む。

#### POST /inspection/start

- リクエストボディ: なし（送られても読まない）
- 成功（開始した）: `200 {"success": true, "started": true, "total": 123}`
- 対象 0 件: `200 {"success": true, "started": true, "total": 0}`（スレッドは即終了する）
- 実行中: `409 {"success": false, "started": false, "error": "inspection already running", "total": 123}`
- 例外: `500 {"success": false, "error": "..."}`

#### GET /inspection/status

```json
{
  "running": true,
  "total": 123,
  "done": 40,
  "suspect": 12,
  "skipped": 3,
  "error": 0,
  "pending": 83,
  "started_at": "2026-12-04T10:00:00",
  "finished_at": null
}
```

- `pending` は「今の時点で未ラベル・未検査・未削除の件数」。実行していないときも返るので、ボタンの横に「未検査 N 件」と出せる。
- `Cache-Control: no-store` を付ける（`/detections_mtime` と同じ）。

#### GET /detections（既存）の項目追加

`recent` の各要素（手動録画以外）に2項目を足す。既存の項目は変えない。

| 項目 | 型 | 内容 |
|---|---|---|
| `auto_suspect` | bool | `detection_inspections.suspect = 1` の検出なら true |
| `labeled` | bool | DB の生の `label` が空でなければ true（`label` 項目は従来どおり `''` を `detected` に丸めて返す） |

手動録画の要素には `auto_suspect: false`, `labeled: false` を入れる。

`_build_detections_payload` で `detection_store.get_inspection_flags(db)` を1回呼び、集合で照合する。この関数は2秒ごとの監視ループからも呼ばれるが、`WHERE suspect = 1` の小さいクエリなので負荷は小さい。

#### dashboard.py のルート登録

```python
@app.post("/inspection/start")   -> _dispatch(routes.handle_inspection_start, path="/inspection/start")
@app.get("/inspection/status")   -> _dispatch(routes.handle_inspection_status, path="/inspection/status")
```

既存の `_dispatch` と同じ形にする。

### 6.4 画面（`dashboard_templates.py`）

#### 検査ツールバー（「最近の検出」見出しの下、カレンダーツールバーの上）

```
[検査]  未検査 83 件                          [流星でないかも（未ラベル） 12 件]
 実行中: [検査中…]（無効化）  40 / 123 件（印 12・判定不能 3・エラー 0）
```

- ページ表示時に `GET /inspection/status` を1回呼ぶ。`running` なら3秒ごとにポーリングする。
- 「検査」を押すと `POST /inspection/start`。409 のときは何もしない（ポーリングを始めるだけ）。
- `running` が true から false に変わったら、ポーリングを止めて `updateDetections()` を呼び、一覧の印を反映する。DB は WAL なので、`/detections_mtime`（`detections.db` 本体の mtime を返す）が検査結果の書き込みで変わるとは限らない。完了時の再取得はこのポーリングで行う。
- 右側のボタンは件数（`auto_suspect && !labeled` の数、`detectionRecords` から数える）が 1 以上のときだけ表示し、押すと印付き一覧モードに入る。

#### 印（バッジ）

- 通常の日付表示・印付き一覧の両方で、`auto_suspect` が true の検出に「自動判定：流星でないかも」のバッジを出す。ラベルを付けた後もバッジは残す（機械の判定の記録として見せる）。

#### 印付き一覧モード

- `renderSelectedDetections()` の対象リストを、モードのときだけ `detectionRecords.filter(d => d.auto_suspect && !d.labeled)`（全日付、新しい順）に差し替える。見出しは「自動判定：流星でないかも（未ラベル） N 件」。
- カレンダーの日付を押すとモードを抜けて通常表示に戻る。見出し横に「通常表示に戻る」ボタンも置く。
- **選択の扱い（削除事故の防止）**: 既存の選択削除は、画面に出ていない検出でも `selectedDetectionIds` に残っていれば消す（3章）。そこで次の3か所で選択を外す。
  1. モードに入るとき: `selectedDetectionIds.clear()` → `updateSelectDeleteButton()`。通常表示で選んだ分をモードに持ち込まない。
  2. モードを抜けるとき: 同じく `clear()`。モードで選んだ分を通常表示に持ち出さない。
  3. モード内でラベル更新（6.5）が成功したとき: その検出のキー（`camera::id`）を `selectedDetectionIds` から外す。全選択の後に「流星」を押した検出が、一覧から消えた後も選択に残って削除される経路を塞ぐ。
  - 通常表示で日付を切り替えても選択が残る既存の挙動は変えない（スコープ外。10.1 に記録）。
- このモードでは、既存の「それ以外を一括削除」ボタンを出さない（カメラ全日付の `post_detected` を消すため、モードの範囲と合わない）。
- 「全選択 / 全解除」「選択した N 件を削除」は既存のものをそのまま出す。全選択は表示中のチェックボックスだけを切り替えるので、上の選択の扱いと合わせると、モードで消えるのは印付き未ラベルのうちチェックが付いたものだけになる。
- 削除ボタンの確認ダイアログは既存のまま（「選択した N 件を削除しますか?」）。

#### 6.5 印付き一覧モードでのラベルの表示

既存の画面では、未ラベル（`''`）の検出は「流星」のラジオが選ばれた状態で表示される。この状態で「流星」を押しても `onchange` が起きないため、ユーザーは「確認して流星だった」を記録できない。

印付き一覧モードに限り、`labeled` が false の検出は2つのラジオをどちらも未選択で表示する。ユーザーが「流星」を押すと `POST /detection_label`（既存）で `label='detected'` が保存され、次回の再描画でモードの一覧から外れる。「それ以外」を押した場合も同様に外れる（その後の削除は通常表示の既存機能で行う）。

通常の日付表示は変えない。

### 6.6 2週間後の検証での読み方（参考）

検査結果は削除後も残る。次の SQL で集計できる（`scripts/dump_detections_db.py` は使わず sqlite3 で直接）。

```sql
SELECT i.suspect, d.label, d.deleted, COUNT(*)
FROM detection_inspections i JOIN detections d ON d.id = i.detection_id
WHERE i.status = 'ok' AND i.algo_version = 'seg_clean_v1'
GROUP BY 1, 2, 3;
```

| suspect | label | deleted | 意味 |
|---|---|---|---|
| 1 | `''` | 1 | 印あり・ユーザーが確認して削除（非流星と判断） |
| 1 | `post_detected` | 0/1 | 印あり・ユーザーがモード内で「それ以外」を選んだ（非流星と判断） |
| 1 | `detected` | 0 | 印あり・ユーザーが流星と判断（印の誤り） |
| 1 | `''` | 0 | 印あり・未確認 |
| 0 | `post_detected` | 0/1 | 印なし・ユーザーが非流星と判断（見逃し） |
| 0 | `''` / `detected` | 0 | 印なし・流星または未確認（区別できない。オープンクエスチョン Q1） |

印付き一覧から削除した検出には `post_detected` が付かない。削除という操作そのものを「非流星と判断」と読む。

## 7. 影響範囲

| ファイル | 変更種別 | 変更内容 |
|---|---|---|
| `dashboard_inspection.py` | 新規 | 判定関数（`read_frames` / `compute_over` / `segment_clean_coverage` / `inspect_clip`）と検査ワーカー（`start` / `get_status`） |
| `detection_store.py` | 修正 | `_SCHEMA_SQL` に `detection_inspections` を追加。`list_uninspected` / `count_uninspected` / `save_inspection` / `get_inspection_flags` を追加 |
| `dashboard_routes.py` | 修正 | `handle_inspection_start` / `handle_inspection_status` を追加。`_build_detections_payload` に `auto_suspect` / `labeled` を追加 |
| `dashboard.py` | 修正 | `/inspection/start`（POST）と `/inspection/status`（GET）のルート登録 |
| `dashboard_templates.py` | 修正 | 検査ツールバー、バッジ、印付き一覧モード、モード内のラジオ表示、関連 CSS |
| `tests/test_dashboard_inspection.py` | 新規 | 判定関数とワーカーのテスト |
| `tests/test_detection_store.py` | 修正 | 新テーブル・新関数のテスト |
| `tests/test_dashboard_routes.py` | 修正 | 新ハンドラ・payload 追加項目のテスト |
| `tests/test_dashboard_app.py` | 修正 | ルート登録のテスト |
| `tests/test_dashboard_templates.py` | 修正 | ツールバー・バッジ・モードの HTML/JS 断片のテスト |
| `Dockerfile.dashboard` | 変更なし | `COPY dashboard*.py .` で新モジュールが入る。依存も導入済み |
| `requirements-docker.txt` / `requirements.txt` | 変更なし | opencv / numpy は記載済み |
| `meteor_detector_common.py` / `meteor_detector_realtime.py` / `astro_utils.py` | 変更なし | 変更禁止 |
| `scripts/analyze_track_features.py` | 変更なし | 参照元。コミットするかはユーザー判断（Q6） |

## 8. 実装タスク

developer は次の順で進める。

1. **`detection_store.py`**: `_SCHEMA_SQL` にテーブルを足し、4関数を追加する。既存関数には触れない。
2. **`dashboard_inspection.py` の判定関数**: 6.1 のとおりスクリプトから移植する。数値処理の式・順序・型（`int16`、`round(..., 3)`）は変えない。
3. **移植の同一性確認**（手作業。8.3）: スクリプトと新モジュールで同じクリップの `seg_clean_coverage` が一致することを確かめる。一致しなければ以降に進まない。
4. **検査ワーカー**: `start` / `get_status` とワーカー本体（6.1）。パスの境界確認を入れる。
5. **`dashboard_routes.py`**: 2ハンドラと payload の2項目。レスポンスの書き方は既存ハンドラ（`handler.send_response` + JSON）に合わせる。
6. **`dashboard.py`**: ルート2本の登録。
7. **`dashboard_templates.py`**: ツールバー、ポーリング、バッジ、印付き一覧モード、モード内のラジオ表示（6.4, 6.5）。f-string 内の JS なので `{{` `}}` のエスケープに注意する。
8. **テスト**（9章）を書き、コンテナ内で通す。
9. **ドキュメント改版**（10章）。
10. **greeng4 での受け入れ確認**（8.4）はデプロイ後にユーザーと行う。

### 8.1 処理時間の見積もり

手元の Apple M2 で、`over` を作る経路（移植後と同じ処理）を実測した。`cv2.setNumThreads(1)` のもとでの値。

| クリップ | 幅 | 全/ユニークフレーム | 読み込み | 背景中央値 | 残り | 線分判定 | 計 |
|---|---|---|---|---|---|---|---|
| camera1 4月の検出 | 1920 | 77 / 77 | 0.89 s | 0.18 s | 0.31 s | 0.01 s | 約 1.4 s |
| camera1 4月の検出 | 1920 | 65 / 65 | 0.76 s | 0.15 s | 0.29 s | 0.01 s | 約 1.2 s |
| redetections（8/13 South） | 2560 | 48 / 45 | 0.98 s | 0.14 s | 0.32 s | 0.01 s | 約 1.5 s |
| redetections（8/13 South） | 2560 | 44 / 40 | 0.88 s | 0.11 s | 0.12 s | 0.02 s | 約 1.1 s |
| redetections（8/13 West） | 2560 | 41 / 40 | 0.82 s | 0.11 s | 0.13 s | 0.01 s | 約 1.1 s |

「読み込み」は `read_frames` 全体（デコード・グレースケール化・2x2 最大値縮小・重複フレームの除去）、「残り」は差分〜`over` の確定まで。いずれも経過時間で、OpenCV 既定ではデコードが複数スレッドで動く。そこで CPU 秒（`time.process_time()`）でも測り直した。2560 幅・43 フレームと 41 フレームの2件で、移植後と同じ経路（デコード〜`over`）は経過 1.0〜1.1 秒・CPU 1.33〜1.45 秒。デコードだけを取り出して測ると、既定で経過 0.11〜0.13 秒・CPU 0.46〜0.49 秒、`CAP_PROP_N_THREADS=1` で経過 0.31〜0.34 秒・CPU 0.31 秒だった。読み込みの大半はデコード後の numpy 処理（グレースケール化・縮小・差分）で、こちらは1スレッドで動く。つまり1件あたり CPU 約 1.2〜1.3 秒（約 42 フレーム）。

ここからの外挿（未検証）:

- 2560x1440・80 フレームでは、フレーム数に比例するとして M2 で CPU 約 2.5 秒。
- N100 の単一スレッド性能を M2 の半分程度とすると、1 件あたり CPU 約 5 秒。
- 1件ごとに処理時間と同じだけ休む（6.1）ので、1 件あたりの経過は約 10 秒。greeng4 は検出コンテナ3台で CPU 使用率が高い（過去の計測で 90% 前後）ため、処理そのものが延びて 1 件 15〜20 秒程度になりうる。
- 初回はバックログ全件が対象になる。所要時間 ≒ 未ラベル件数 × 1 件あたりの秒数。たとえば 1,000 件 × 15 秒で約 4.2 時間。本番の未ラベル件数は確認できていない（greeng4 の DB は参照していない）。初回の画面に出る「未検査 N 件」で分かる。
- 2回目以降は、前回の検査以降に増えた未ラベル分だけになる（1晩あたり数十件程度なら数分）。

### 8.2 メモリの見積もり

- 手元の実測で、2560 幅・40〜45 ユニークフレームのクリップの最大 RSS は約 505 MB。cv2 と numpy を import しただけの RSS は約 52 MB なので、検査処理の分は約 450 MB。
- 80 フレームでは比例して約 0.8 GB になる見込み（`frames` リスト、`stack`、int16 の差分とその一時配列、中央値計算のコピー、`over`、膨張後の配列）。中間配列を早めに `del` すれば減らせる。
- 検査は1件ずつなので、ピークは1クリップ分。ダッシュボードコンテナにメモリ制限は無い（`docker-compose.yml` に `mem_limit` / `deploy` なし）。greeng4 の空きメモリは確認できていない（Q4）。
- `dashboard_inspection.py` を `dashboard_routes.py` から import すると、ダッシュボードの常駐メモリが cv2 の分（数十 MB）増える。

### 8.3 移植の同一性確認（手作業）

1. 12/1〜12/4 のラベル付き73件のクリップと JSONL を、調査時と同じ配置で用意する。
2. `scripts/analyze_track_features.py --only ...` で CSV を出す（調査時の CSV が残っていればそれを使う）。
3. 同じクリップに `dashboard_inspection.inspect_clip` を当てる小さな確認用スクリプトを scratchpad で動かし、`seg_clean_coverage` が73件すべて小数第3位まで一致すること、`suspect` が流星13件で 0・非流星60件で 1 になることを確認する。
4. 結果を実装仕様書（`documents/specs/`）に記録する。

### 8.4 greeng4 での受け入れ確認

デプロイ（`./meteor-docker.sh rebuild`、Git 経由）後に次を確認する。サーバー上のファイルを直接書き換えない。

1. 「検査」を押し、進捗が進むこと。もう一度押しても二重に走らないこと（409）。
2. 1 件あたりの所要時間（`started_at` と `done` から計算）を記録し、8.1 の見積もりと比べる。
3. 実行中に `docker exec meteor-dashboard sh -c 'ps -eLo tid,ni,pcpu,comm'`（`ps` が無ければ `/proc/<pid>/task/*/stat` の nice 値）で、検査スレッドの nice が 19 で、CPU を使うスレッドが1本程度であること。nice 19 は検出コンテナに対する優先度の根拠にはならない（6.1）ので、合否は次の 4 で判断する。また `python3 -c "import cv2; print(cv2.__version__)"` でコンテナの OpenCV の版を記録する。
4. 実行中の検出コンテナの処理（カメラの `/stats` のフレーム処理状況、ログの警告）に変化が無いこと。
5. 実行中の `docker stats meteor-dashboard` のメモリ最大値。
6. 印付き一覧モードで数件を確認し、削除と「流星」へのラベル付けができること。

## 9. テスト方針

### 9.1 実行方法（コンテナ内）

カメラ用イメージには `tests/` も `dashboard*.py` も入らず、ソースのマウントも無いため、CLAUDE.md のコマンドのままでは新しいテストが走らない（3章）。ダッシュボードイメージにソースをマウントして実行する。

```bash
docker compose run --rm --no-deps -v "$PWD":/src -w /src dashboard \
  sh -c "pip install -q pytest && pytest -q tests/test_dashboard_inspection.py tests/test_detection_store.py tests/test_dashboard_routes.py tests/test_dashboard_app.py tests/test_dashboard_templates.py"
```

- このコマンドは設計時点で未実行。dashboard イメージで既存テストを含めて通るかは確認していない。対象は今回変更するファイルのテストに絞る。全テスト（`pytest -q`）が通るかは実装時に一度試し、結果を実装仕様書に書く。
- `--no-deps` はカメラコンテナを起動させないため。
- ダッシュボードイメージには opencv-python-headless・numpy・Flask が入っている。
- CI は従来どおり `requirements.txt` の上で `pytest`（カバレッジ 70% 以上）を回す。

### 9.2 判定関数（`tests/test_dashboard_inspection.py`）

合成フレームは半解像度のグレースケール `uint8` 配列のリストとして直接作り、`compute_over` → `segment_clean_coverage` に渡す。動画ファイルを介さない。

| ケース | 作り方 | 期待 |
|---|---|---|
| 筋が1本だけ | 暗い背景（値 10）の 20 フレームのうち8フレームに、線分を8等分した区間を1区間ずつ描く（値 200、太さ 2px）。各フレームに「そのフレームの間に進んだ区間」を描くので、点の移動量が膨張幅を超えても線分全体が埋まる。各画素が光るのは1〜2フレームなので 30% の除外にかからない | coverage ≥ 0.9、suspect 0 |
| 全面ノイズ | 各フレームに振幅 ±40 程度の乱数ノイズを画面全体に加える（乱数シード固定） | coverage < 0.5、suspect 1 |
| 雲が局所的に明るくなる | 20 フレームのうち4フレーム（30% 未満）で、線分と対照線をまとめて覆う範囲（例: 線分の両側 40px）を +50 明るくする。30% 未満なので「光り続ける画素」の除外を通らず、対照線の仕組みで除かれることを確かめる | coverage < 0.5 |
| 自動露出の段差 | 筋1本のケースに、途中から全画面 +30 の段差を加える | 筋1本と同じく coverage ≥ 0.9（全体の中央値のずれを引く処理の確認） |
| 光り続ける画素 | 20 フレームのうち8フレーム（40%）で、線分上の数画素を明るくする（筋は無し）。50% 未満なので背景の中央値は暗いまま、30% 超の除外にかかる | その画素は over から除かれ、coverage が低い |
| OSD 領域（2560 幅） | 幅 1280（半解像度）の画面で、OSD 領域 (0,0)-(470,70) の中だけに筋を描く | coverage が低い（除外される） |
| OSD 領域（1920 幅） | 幅 960 の画面で同じ位置に筋を描く | coverage が高い（1920 幅では除外しない） |
| 短い線分 | 始点と終点の距離が 2px | `segment_clean_coverage` が `None` |
| 画面外の対照線 | 画面の端に沿った線分（対照線の一部が画面外） | 例外にならない |

`inspect_clip` のテスト:

- `read_frames` をモックし、ユニークフレームが4枚 → `skipped` / `too_few_frames`。
- `start_point` が無い → `skipped` / `no_points`。
- 筋1本の合成フレームを返すモック → `ok` / suspect 0。

`read_frames` のテスト（任意）: `cv2.VideoWriter` で一時ディレクトリに小さな動画を書き、同じフレームを3回続けたものが1枚になることを確かめる。コーデックによっては非可逆圧縮で差が出るため、書けない・差が閾値を超える環境では `pytest.skip` する。

### 9.3 ワーカー

- `inspect_clip` をモックし、`threading.Event` で止めた状態で `start()` を2回呼ぶ → 2回目は `started=False`。
- 実行後、`save_inspection` が対象件数ぶん呼ばれ、`get_status` の件数（done / suspect / skipped / error）が合う。
- `inspect_clip` が例外を投げる → `error` として保存され、ワーカーは次の件に進む。
- `clip_path` が `../../etc/passwd` のような値 → `skipped` / `bad_path` で、ファイルを開かない。
- クリップが無い → `skipped` / `clip_missing`。
- `os.nice` はモックする（macOS ではプロセス全体に効くため、ローカル実行で pytest プロセスを nice にしない）。呼ばれたことを確認する。

### 9.4 detection_store（`tests/test_detection_store.py`）

- 旧スキーマ（`detection_inspections` 無し）の DB に `init_db` を呼ぶとテーブルが作られる。2回呼んでも壊れない。
- `list_uninspected` / `count_uninspected`: ラベル付き（`detected` / `post_detected`）・削除済み・検査済みを除き、`label` が `''` と NULL の行を含む。新しい順。
- `save_inspection` を同じ ID で2回呼ぶと、1回目の値が残る。
- `get_inspection_flags` は suspect=1 の ID だけを返す。
- `reset_sync_state` + `sync_camera_from_jsonl` の再読込（既存の一括削除の後に起きる処理）の後も、検査結果と `detections.id` の対応が保たれる。

### 9.5 ルート・画面

- `POST /inspection/start`: 開始時 200、実行中 409（`dashboard_inspection.start` をモック）。
- `GET /inspection/status`: 項目がそろっている。`Cache-Control: no-store`。
- `GET /detections`: `auto_suspect` / `labeled` が付く。`label` は従来どおり（`''` → `detected`）。
- テンプレート: 検査ボタン、`/inspection/start` と `/inspection/status` の呼び出し、「自動判定：流星でないかも」の文言、印付き一覧モードの切り替え関数が HTML に含まれる。モードの出入りの関数に `selectedDetectionIds.clear()` が含まれる（文字列の確認にとどまる。動作は 9.6 の手動確認で見る）。

### 9.6 手動確認

- 8.3（移植の同一性）と 8.4（greeng4 での受け入れ）。
- スマートフォン幅の表示でツールバーが崩れないこと（既存のレスポンシブ対応に合わせる）。
- 選択の扱い（6.4）: (1) 通常表示で数件を選んでからモードに入ると、「選択した 0 件を削除」になる。(2) モードで全選択した後に1件を「流星」にすると、削除ボタンの件数が1減り、削除後もその検出が残る。(3) モードで選んでから通常表示に戻ると、選択が外れている。

## 10. ドキュメント更新が必要なファイル

| ファイル | 更新内容 |
|---|---|
| `documents/API_REFERENCE.md` | バージョン履歴に新版の項目を追加。エンドポイント一覧表に `/inspection/start`・`/inspection/status` を追加。両エンドポイントの節を追加。`GET /detections` のレスポンス項目に `auto_suspect` / `labeled` を追記 |
| `documents/DETECTION_STORE.md` | スキーマ節に `detection_inspections` テーブルと列の説明を追加。主要 API に4関数を追加。運用ポイントに「エラー・判定不能の再検査は該当行を削除する」（`DELETE FROM detection_inspections WHERE status = 'error';`、事前に DB をバックアップ）を追記 |
| `documents/ARCHITECTURE.md` | ダッシュボードのスレッド構成に検査スレッドを追加。API 一覧（387行付近）に `/inspection/*` を追加。検査の処理の流れ（4章の図相当）を追加 |
| `documents/OPERATIONS_GUIDE.md` | 「ダッシュボードからの個別操作」付近に、検査ボタン・印付き一覧・削除の手順、初回は時間がかかること、6.6 の検証用 SQL を追加 |
| `documents/SECURITY.md` | パストラバーサル対策の節に「検査ワーカーは DB の `clip_path` を `resolve()` して `DETECTIONS_DIR` 配下を確認してから開く。`/inspection/*` はパスを受け取らない」を追記 |
| `documents/CONFIGURATION_GUIDE.md` | 変更なし（環境変数を追加しないため） |
| `CHANGELOG.md` | release-manager が追記 |

### 10.1 実装とは別に見つけた、ドキュメントと実装の食い違い（今回は直さない）

スコープ外のため記録だけにする。直すかはユーザーに確認する。

- `documents/DETECTION_STORE.md:75` は `label` の値を `"meteor"` / `"non-meteor"` 等と書いているが、実装は `''` / `detected` / `post_detected`（`dashboard_routes.py:1058`）。
- `documents/API_REFERENCE.md` の `POST /bulk_delete_non_meteor` の成功レスポンス例（`deleted_detections` が `time` と `deleted_files` のオブジェクト配列）は、実装（時刻文字列の配列、`dashboard_routes.py:1290`, `:1308`）と違う。
- 既存の「それ以外を一括削除」ボタンの件数は選択日の件数だが、実際の削除範囲はそのカメラの全日付（3章）。表示と動作が合っていない。
- 通常表示でカレンダーの日付を切り替えても `selectedDetectionIds` が残り、「選択した N 件を削除」が画面に出ていない検出まで消す（3章）。本設計では印付き一覧モードの出入りでだけ選択を外す。

## 11. セキュリティ・互換性・その他の考慮事項

- **パストラバーサル**: 新しいエンドポイントはパスを受け取らない。検査ワーカーは DB の `clip_path` を `resolve()` し、`DETECTIONS_DIR` 配下でなければ開かない（`handle_delete_detection` と同じ確認）。
- **SQL**: すべてプレースホルダで渡す。
- **人のラベルとの分離**: 検査コードは `detections.label` を更新しない。テストでも確認する（9.3: 検査後に `label` が変わっていない）。
- **後方互換**: `GET /detections` は項目の追加だけ。`label` の丸め方は変えない。既存 DB は起動するだけで新テーブルが作られる。旧版に戻してもテーブルが残るだけで動作に影響しない。
- **CPU**: 検査スレッドは nice 19 だが、検出コンテナとは別の cgroup なので、nice で検出が優先されるとは言えない（6.1）。デコード1スレッドと1件ごとの休止で、平均 0.5 コア・瞬間1コア程度に抑える。検出への影響は 8.4 の 4 で確かめる。
- **GIL**: OpenCV のデコードと numpy の大きな配列演算は主に C の中で動くが、GIL を握る区間もある。ダッシュボードの応答が目に見えて遅くなった場合は、サブプロセス方式に切り替える（Q5）。
- **アルゴリズムの版**: 今回は `seg_clean_v1` を保存するだけで、版が変わったときの再検査の仕組みは作らない。
- **再起動中の検査**: 中断しても保存済みの結果は残り、次回は未検査分だけを処理する。
- **CLAUDE.md のテストコマンド**: 9.1 のとおり、現状のコマンドでは新しいテストが走らない。CLAUDE.md の更新は変更禁止ではないが、本設計の範囲外とし、ユーザーに確認する（Q7）。

## 12. オープンクエスチョン

| ID | 内容 | 設計での扱い |
|---|---|---|
| Q1 | 印の付かなかった未ラベル検出は、流星と判断されたのか未確認なのかを DB で区別できない（画面で未ラベルが「流星」選択済みに見えるため）。見逃し率の検証にはこの区別が要る | 今回の範囲外。必要なら通常表示でも未ラベルのラジオを未選択で出す変更を別途検討する |
| Q2 | 印付き一覧から削除した検出には `post_detected` が付かない。検証では「削除＝非流星と判断」と読む前提でよいか | 6.6 の表のとおり、削除を非流星の判断として扱う |
| Q3 | 印付き一覧モードで、未ラベルのラジオを未選択で表示する（6.5）。画面の見た目が通常表示と変わってよいか | 採用として設計。不要なら 6.5 を外す（その場合、流星だった印付き検出を記録する手段が無くなる） |
| Q4 | greeng4 の空きメモリ。80 フレームのクリップで約 0.8 GB を一時的に使う見込み | 8.4 で計測。足りなければ中間配列の `del` を徹底する |
| Q5 | スレッド方式で GIL によりダッシュボードの応答が遅くなるか | 8.4 で確認。問題があればサブプロセス方式に変える |
| Q6 | `scripts/analyze_track_features.py` をリポジトリにコミットするか（移植元として残すか） | 本設計では触れない |
| Q7 | CLAUDE.md のコンテナ内テストコマンドを 9.1 の形に直すか | 本設計の範囲外 |
| Q8 | 判定不能（短い線分・フレーム不足）やエラーの検出を画面に出すか | 今回は件数だけ出し、個別の表示はしない |
| Q9 | nice 19 はコンテナをまたいで効かない見込み（6.1）。デコード1スレッドと1件ごとの休止で足りるか。足りなければ、検出の時間帯（夜間）は検査を始めない・途中で止める、といった制限を入れるか | 8.4 の 4 の結果で判断。今回は制限を入れない |
| Q10 | 10.1 のドキュメントと実装の食い違い（DETECTION_STORE の label 値、bulk_delete のレスポンス例）と、既存の一括削除ボタンの件数と削除範囲の食い違い、通常表示で日付を切り替えても選択が残る挙動を直すか | 本設計では直さない |
