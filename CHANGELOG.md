# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.23.0] - 2026-12-21

### Added
- 検出一覧に「日／月」の切替を追加した。「月」でカレンダーの日付を押すと、その月の検出をすべて表示する（選択中の月を強調する）。
- 検出一覧にラベル絞り込み「すべて／流星／それ以外／未ラベル」を追加した。「流星」「それ以外」は人がラベルを付けた検出のみ、「未ラベル」は未確定の検出を表示する。「すべて」以外では手動録画を出さない。絞り込み、全選択、「選択した n 件を削除」を組み合わせて月単位の一括削除ができる。

### Changed
- 「選択した n 件を削除」は、どの表示でも画面でチェックの付いた検出だけを削除する。
- 「それ以外」を付けたときの自動選択が、同じカメラ・同じ時刻の相手を巻き込まないようにした。
- 「流星」を付けたとき、または絞り込みの条件から外れたときは、同時刻の組ごと選択から外す。条件から外れた検出はその場で一覧から消える。

### Fixed
- ラベル更新の応答前に一覧を切り替えると、画面に出ていない検出が選択に入る不具合を修正した（v3.22.2 にもあった経路）。

## [3.22.2] - 2026-12-21

### Changed
- 検出一覧のラベル操作を変更した。未ラベルの検出はラジオをどちらも未選択で表示する（従来は「流星」に印が付いていた）。「それ以外」を押すと選択チェックが入り、「流星」に戻すと外れる。ラベルを付けると（どちらでも）「自動判定：流星でないかも」バッジとAI判定の紫枠を消す。
- 検出ごとの「削除」ボタンと「それ以外を一括削除」ボタンを廃止し、削除は「選択した n 件を削除」に一本化した（手動録画の削除ボタンは残す。API `/bulk_delete_non_meteor` は残置）。
- AI判定プロンプトを v2 にした（`PROMPT_VERSION="v2"`）。雲越しの流星の不規則な途切れと航行灯の規則的な点滅を見分ける記述を追加し、「長くゆっくりした直線」と「点や線は plane を優先」を削除した。検出コアは変更していない。

## [3.22.1] - 2026-12-21

### Fixed
- AI判定の対象から、人のラベル（流星・流星でない）が付いた検出を外した。v3.22.0 ではラベル付きも対象にしていたため、人が確認済みの古い検出が「未判定」として残り、一括判定ボタンを押すたびに費用がかかっていた。`detection_store.py` の `_AI_UNJUDGED_WHERE` に未ラベル条件を加えた。`/ai_judge/status` の `pending` と `/ai_judge/start` の対象件数が減る。検出コアは変更していない。

## [3.22.0] - 2026-12-21

### Added
- 検出画像を Claude Haiku 5.5 に判定させる「AI判定」を追加した（Anthropic API を直接呼び出す方式）。設定画面の「AI判定（Claude Haiku 5.5）」欄でオン/オフと API キーを設定する（既定はオフ。キー未設定ならオンでも無効）。未判定の検出をまとめて判定する一括判定ボタンと、累計・実行ごと・検出ごとの費用表示を追加した。設計・仕様・レビューは `documents/designs/2026-12-21-haiku-ai-judgement.md`、`documents/specs/2026-12-21-haiku-ai-judgement.md`、`documents/reviews/2026-12-21-haiku-ai-judgement.md`、`documents/reviews/2026-12-21-haiku-ai-judgement-2.md`。
- API を追加した: `POST /ai_judge/start`、`GET /ai_judge/status`、`GET` / `POST /ai_judge/settings`、`GET /ai_judge/runs`。
- 判定結果と費用を保存する `detection_ai_judgements` テーブルを追加した（`init_db` で作成）。
- 依存に `anthropic>=2.23,<3` を追加した（`requirements.txt`、`requirements-docker.txt`）。

### Security
- `/image/...` で `detections/runtime_settings/` 配下（API キーの保存先）を、パスの書き方によらず `samefile` で実体を比べて 404 にするようにした。

### Changed
- 検出コアは変更していない。`requirements-docker.txt` はカメラと dashboard の両イメージで共通のため、反映には再ビルド（`./meteor-docker.sh rebuild`）が必要。AI判定を有効にすると dashboard コンテナから Anthropic API への外向き HTTPS 通信が発生する。

## [3.21.1] - 2026-12-14

### Changed
- 「自動判定：流星でないかも」の印が付いた検出を「流星」にすると、バッジを消すようにした（検査結果は残す）。印付きで未ラベルの検出は、通常の日付表示でもラジオボタンを未選択で出し、「流星」を押せるようにした（これまでは「流星」が選択済みに見えて押せなかった）。

## [3.21.0] - 2026-12-05
### Added
- 検査の判定しきい値（「流星でないかも」の印を付ける seg_clean_coverage の上限、既定 0.5）を設定画面から変更できるようにした。`GET` / `POST /inspection/settings` を追加。値は 0〜1 のみ受け付け、それ以外は 400。保存先は `detections/runtime_settings/inspection.json`（無い・壊れているときは 0.5）。設計とレビューは `documents/specs/2026-12-05-inspection-threshold-setting.md`、`documents/reviews/2026-12-05-inspection-threshold-setting.md`。

### Changed
- 印（`auto_suspect`）は、保存済みの `coverage` と今のしきい値から表示時に決めるようにした。しきい値を変えると検査済みの検出にもすぐ反映される（再検査不要）。`detection_inspections.suspect` 列は互換のため残すが、一覧の印には使わない。
- `/detections_mtime` は、しきい値の保存ファイルの方が新しければその更新時刻を返す。
- 検出コアは変更していない。ダッシュボードの再ビルドだけで反映できる。移行スクリプトは `runtime_settings` を運ばないため、移行するとしきい値は 0.5 に戻る。

## [3.20.1] - 2026-12-04
### Changed
- 「検査」ボタンの時間帯制限を廃止した。検出の時間帯（夜間）でも検査を開始でき、途中で時間帯に入っても止まらない。`POST /inspection/start` の 409 `detection time window` を廃止し、`GET /inspection/status` から `stopped_by_window`・`in_detection_window` を削除した。夜間に実行したときの検出への影響（フレーム落ち）は未計測。
- 一括削除（「それ以外を一括削除」）を表示中の日付に限定し、画面に出ていない検出を選択から外すようにした（通常表示・印付き一覧の両方）。
- flake8 の対象からローカル作業用ディレクトリ（`brag-output`・`masks`）を除外した。

## [3.20.0] - 2026-12-04
### Added
- 検出一覧に「検査」ボタンを追加した。未ラベル・未削除・未検査の検出クリップを、ダッシュボード内のバックグラウンドスレッドで1件ずつオフライン検査し、流星らしくないものに「自動判定：流星でないかも」の印を付ける。印を付けるだけで、削除は人が確認して行う。検出の時間帯は開始しない（409）。設計書は `documents/designs/2026-12-04-detection-inspection-button.md`、レビューは `documents/reviews/2026-12-04-detection-inspection-button.md`。
- `dashboard_inspection.py` — 検査の判定ロジックとバックグラウンド実行。
- `POST /inspection/start`、`GET /inspection/status` を追加。
- `GET /detections` の `recent[]` に `auto_suspect` と `labeled` を追加（既存の項目は変更なし）。
- 「最近の検出」に進捗表示、「自動判定：流星でないかも」のバッジ、印付き未ラベル検出の一覧モードを追加。
- `scripts/analyze_track_features.py` — 軌跡の特徴量分析スクリプト（判定の出どころ）。

### Changed
- `detection_store.py` — 自動判定の印を保持する項目を追加。
- 設定変更は不要。検出コア（`meteor_detector_*.py`、`astro_utils.py`）は変更していない。

## [3.17.6] - 2026-10-11
### Fixed
- `meteor_detector_realtime.py` — 検出クリップが止まっては飛ぶように再生される（カクつく）事象を修正した。クリップは届いたフレームをすべて1回ずつ書き出す方式に変えた。あわせて検出の `duration` と速度（px/s）も撮影時刻ベースになる。設計書は `documents/designs/2026-10-11-capture-timestamp.md`。

  **問題**: 2026-10-10〜11の夜、camera3のクリップ4件が再配置の段階で入力の33〜70%を捨て、同じフレームが最大38回（1.9秒）連続していた。

  **原因**: v3.17.5はフレームを20fpsの格子へ自身の時刻で再配置しており、その時刻に `cap.read()` が返った時刻（受信時刻）を使っていた。夜間のTapo C120ではフレームが数ms以内に2〜3枚まとめて届くため、受信時刻で並べると同じスロットを奪い合い、1枚以外が捨てられる。入力枚数はOSDの経過秒あたり約10枚あり、フレーム自体は届いていた。v3.17.5の設計書7.2は「PTS方式へは進まない」と判断していたが、根拠の計測（30フレーム平均の `runtime_fps` と一様±30%の人工ジッタ）は束到着を捉えられなかった。時刻をPTSに替えても、Tapo C120のPTSには癖（同じ値が続く、数フレームまとめて100msずれる）があり、再配置ではその誤差がカクつきとして残った（2026-10-11夜の実測で最大連続4）。

  **対策1（クリップ）**: 再配置を廃止し、リングバッファのフレームをすべて1回ずつ、届いた順に書き出す。カメラやWi-Fiの停滞で本当にフレームが欠けた区間（間隔が普段の3倍かつ0.5秒を超えた所）だけは、直前のフレームを繰り返して時間を埋める。再生fpsは `plan_clip_frames()` が欠落以外の間隔の平均で決める。これで欠落以外の区間は実速度、全体の再生時間は実時間に一致する（9/17以前の失敗は平均ではなく中央値を使ったことによる。欠落を平均に含めると前後がスローになる）。Facebook互換のCFRを保つため、fpsは1フレームの長さがトラック時間単位（1/15360秒）の整数倍になる値に丸める（誤差は10fpsで0.03%、30fpsで0.1%）。書き出し時に `クリップ: N枚 Xfps (Y秒)` をログに出し、欠落を埋めたときは `欠落Kか所を静止で補完(+M枚)` を付ける。実機（West、夜）で、OSD時計の各1秒に10枚ずつ並び、同じフレームの繰り返しがないことを確認した。

  **対策2（フレーム時刻）**: `CaptureClock` を新設し、フレーム時刻をストリームのPTS（`CAP_PROP_POS_MSEC`、カメラが撮影時に付けた時刻）に変えた。PTSは接続ごとに起点が変わるため、`受信時刻 - PTS` の直近30秒の最小値で受信時刻の軸へ合わせ込む。遅れて届いたフレームはこの最小値を動かさないため、束で届いても撮影間隔が保たれる。時刻は再接続をまたいで単調増加する。Tapo C120のPTSは数フレームに1回直前と同じ値が付き次で2格子進むため、同じPTSのフレームとPTSが取得できないフレームは、直近の1フレームあたり間隔だけ進めた時刻と推定する。推定が3フレームを超えて続く場合は受信時刻で代用し、PTSの逆行では合わせ込みをやり直す（いずれも警告ログを出力）。算出状況は1時間ごとに `[INFO] フレーム時刻:` として出力する。受信時刻は `time.time()` から `time.monotonic()` に変えた（壁時計の時刻合わせでフレーム時刻が詰まらないように）。時刻を使う側（`RingBuffer`・`track_objects`・`EventMerger`）は変更していない。

### Changed
- 検出の `duration` と速度が撮影時刻ベースになるため、`min_duration`・`TWILIGHT_MAX_SPEED`・`twilight_min_speed` など受信時刻ベースで調整した閾値の効き方が変わる。検出件数が変わりうる。閾値の再調整は本リリースに含めない。
- `/stats` の `runtime_fps` が撮影時刻ベースの値になる（`documents/API_REFERENCE.md` に追記）。

- 重複フレームがなくなるため（欠落の静止補完を除く）、クリップのファイルサイズと書き出し時間はv3.17.5の約半分に戻る見込み。

### Removed
- `meteor_detector_realtime.py` — `resample_frames_to_cfr()`・`ResampleStats`・`RESAMPLE_DROP_WARN_RATIO` と `[WARN] クリップ再配置` の警告。

### Added
- `tests/test_meteor_detector_realtime.py` — `CaptureClock`・`RTSPReader._read_loop`（偽のVideoCapture）・クリップ計画（fps・欠落補完）・ffmpeg/OpenCV書き出し・`save_meteor_event` のテストを追加し、再配置のテストを削除。

### Known Issues
- クリップの途中で実効fpsが本当に変わる場合は、区間ごとの速さがずれる。夕方に20fpsから10fpsへ切り替わる瞬間を含むクリップでは、20fpsの区間が約0.75倍、10fpsの区間が約1.5倍の速さになる（全体の再生時間は合う）。
- 0.5秒未満の小さな欠落は埋めないため、平均fpsが下がりクリップ全体が遅く見える。1か所なら影響は小さいが、7秒のクリップに0.4秒の欠落が5か所あると0.80倍の速さになる。
- 接続直後に届く束（デコーダが溜めていたフレーム）は古さを判定できず、受信時刻とほぼ同じ時刻になる（計測では接続直後の約1.1秒分が詰まった）。束の短い間隔が平均fpsを押し上げるため、再接続直後のクリップは静止部分を除く全体が早送りになる（再接続の空白と束20枚を含む例で1.38倍）。

## [3.17.5] - 2026-09-17
### Fixed
- `meteor_detector_realtime.py` — 検出クリップの再生速度異常を、fps推定の廃止によって根本対策した。設計書は `documents/designs/2026-09-17-clip-timestamp-faithful-export.md`。

  **問題**: v3.17.2・v3.18.0・v3.17.4で3回修正したにもかかわらず、検出クリップが実際の映像より速く再生される事象が再発していた。2026-09-17にgreeng4上の残存クリップ5件について全フレームのOSD時刻をOCRで実測し、実効10fpsの映像が19.75fps・20fpsで書き出されている例（2倍速）と、10.58fps・11.0fpsで正しく書き出されている例が混在することを確認した。

  **原因**: 設計上の欠陥が2点あった。(1) `RingBuffer` はフレームごとの受信時刻を保持しているのに、書き出し時に `estimate_fps_from_frames()` でクリップ全体を1個のfps値へ潰し、ffmpegへ `-r` で渡していた。実効fpsが一定でないカメラ（Tapo C120は夜間IRモードで20fpsから10fps程度へ低下し、フレーム欠落も起きる）では、どの値を選んでもクリップのどこかで再生速度がずれる。(2) その1個の値をフレーム間隔の**中央値**で推定していた。フレームが等間隔で届かない場合、中央値は平均的な間隔を表さない（間隔が0.05秒・0.05秒・0.2秒の繰り返しなら平均は10fpsだが中央値は0.05秒＝20fpsになる）。過去に観測された19.75fps・108fps・210fps・226fpsはこの形で説明できる。過去3回の修正はいずれもこの推定値の後処理であり、推定の入力が偏っている限り正しい値は得られなかった。

  **対策**: fps推定を廃止した。出力fpsはRTSPネゴシエーション値に固定し、新設した `resample_frames_to_cfr()` が各フレームを自身の受信時刻の位置へ再配置する。実効10fpsの区間では同じフレームが2回ずつ入り、欠落区間は直前のフレームで埋まる。これにより再生時間は常に実時間と一致し（誤差は1格子＝1/out_fps秒以内）、クリップ途中でのfps変化にも追従する。再生速度を決める値が推定値でなくなるため、中央値か平均か・クランプ閾値をいくつにするかという調整項目自体が消える。Facebook互換のCFR要件（`Constrained Baseline` / `15360 tbn` / `avc1` / `force-cfr=1`）は維持している。

  副次的な利点として、`out_fps` が常にネゴシエーション値（整数）になったため、`-r f"{target_fps:.0f}"` の丸めで情報が失われなくなり、`ffprobe` の `r_frame_rate` が再びスモークチェックとして使えるようになった（2026-08-24に「19.5〜20.5fpsが全て `20/1` と表示されるため正常判定の根拠にならない」と判明していた問題）。

- **過去の原因説明の訂正**: v3.17.3・v3.17.4のCHANGELOG本文および `estimate_fps_from_frames()` のdocstringは、本事象の原因を「CPU飽和で `cap.read()` の呼び出し間隔が乱れるため」と記述していた。2026-09-17の事例では、発生時刻のホストCPUはidle約60%・ロードアベレージは4コアに対し2〜3であり（`sar` の記録による）、CPUは飽和していなかった。この説明は少なくとも本事例には当てはまらない。過去の事例（2026-08-16の108fps・117fps、2026-08-23の210fps・226fps、2026-08-25の174fps）については、greeng4に当時の `sar` 記録が残っておらず検証できない。「各カメラコンテナ99%前後」という過去の記述は、`docker stats` の1コア基準の値（4コア機では400%が上限）を飽和と解釈した可能性があるが、当時の測定方法は確認できていない。

### Removed
- `meteor_detector_realtime.py` — `estimate_fps_from_frames()` と `max_ratio_to_fallback` によるクランプ処理を削除（上記対策により不要）。`sanitize_fps()` は `RTSPReader` と書き出し関数が引き続き使用するため残置。

### Added
- `meteor_detector_realtime.py` — `resample_frames_to_cfr()` と `ResampleStats`。再配置の統計（出力フレーム数・使用された入力フレーム数・出力に現れなかった入力フレーム数・同一フレームの最大連続回数）を返す。脱落率が `RESAMPLE_DROP_WARN_RATIO`（0.25）を超えた場合に警告ログを出力する。

  閾値は実測に基づく。受信間隔には常にジッタがあり、格子間隔より短い間隔で届いたフレームは同じスロットを奪い合って一方が脱落するため、`n_dropped=0` は正常時の期待値にならない。2026-09-17にgreeng4のcamera1で実測した受信間隔（公称0.05秒に対し0.031〜0.066秒）を再配置にかけると、正常時でも昼7〜11%・夜1.5%が脱落する一方、同時到着バーストでは33%に達する。両者を分離する値として0.25を採った。
- `tests/test_meteor_detector_realtime.py` — 再配置処理のテストを8件追加（10fps→20fps格子での複製、20fps入力での恒等性、中央値方式が2倍速を生む偏った入力、同時到着バースト、クリップ途中のfps変化、欠落区間の補間、退化入力、out_fpsの正規化）。旧 `estimate_fps_from_frames()` のテスト6件を削除。

### Known Issues
- RTSP再接続直後のバースト（OpenCVがバッファ済みフレームを同一時刻で一括に吐き出す状況）では、それらが1〜2個の出力スロットに集約され、大半が `n_dropped` に計上される。再生時間は実時間どおりになるが、その区間の映像内容は失われる。受信時刻が撮影時刻を表していない入力に対する想定内の挙動であり、根本的な解消にはフレーム時刻をストリームのPTS由来に変える必要がある（設計書7章）。
- 検出側の速度（px/s）と `duration` も同じ受信時刻から計算されるため、検出イベント（0.2〜0.6秒）という短い窓の中で受信時刻が局所的に圧縮されていれば、速度が過大に出る可能性がある。camera2/camera3で運用中の `TWILIGHT_MAX_SPEED=700`（薄明期の鳥除外）に影響し、本物の流星を除外しうる。**未検証**であり、本リリースの範囲外（設計書4.5節）。

## [3.17.4] - 2026-08-23
### Fixed
- `meteor_detector_realtime.py` — `estimate_fps_from_frames()` に `max_ratio_to_fallback`（デフォルト1.5）によるクランプ処理を再適用。v3.18.0（コミット `f4c328e`）で導入されたfps推定クランプは、同コミットに含まれていた他2件（同時刻バースト抑制・終了処理の孤児化修正）が検出処理に問題を起こしたため`3.17.3-rollback`（コミット `dddaa45`）でv3.17.3タグ時点まで丸ごと巻き戻された際に、意図せず一緒に失われていた。

  巻き戻し後の本番機greeng4で2026-08-23未明、CPU飽和時にカメラのネゴシエーション値20fpsに対し210fps・226fpsという非物理的な高fps値でMP4が書き出される事象を再確認した（`/output/camera3/meteor_20260823_001142_85bb108f.mp4`・`/output/camera3/meteor_20260823_005927_a6282853.mp4` を実機上でffprobeにより確認）。これは`sanitize_fps()`の上限（120.0）だけでは弾けない範囲の異常値であり、fps推定クランプの再発防止効果が失われていたことが原因。

  ユーザー承認のもと、v3.18.0のうち今回はfps推定クランプのみを再適用する。同時刻バースト抑制・終了処理の孤児化修正の2件は、検出処理への影響が未整理のため本リリースには意図的に含めていない。

### Added
- `tests/test_meteor_detector_realtime.py` — `estimate_fps_from_frames()` のクランプ処理に対するテストを4件追加（ネゴシエーション値を大幅に超える推定fpsの棄却／sanitize範囲内での棄却／比率上限未満の正常な変動の許容／比率上限直下の値の許容）。

## [3.17.3-rollback] - 2026-08-20
### Changed
- v3.17.3以降にリリースされたv3.18.0（同時刻バースト抑制・fps推定クランプ・終了処理の孤児化修正）、v3.19.0（鳥・コウモリ・飛行機雲対策4方式）、v3.19.1（対策パネルのグルーピング表示）、v3.19.2（UI削除した検出がJSONL再同期で復活する不具合の修正）の変更を全てロールバックし、追跡ファイルの内容をv3.17.3タグ時点とツリーハッシュレベルで完全一致させた。ユーザー指示による本番機greeng4の巻き戻し対応。

### Removed
- 上記4バージョンに伴う設計書・レビュー報告書・リリース記録・`scripts/repair_lost_deletions.py` を削除（v3.17.3時点の状態に復元）。

### Known Issues
- v3.19.2で修正された「UI削除した検出がJSONL再同期で復活する」不具合が本ロールバックにより再発する可能性がある（ユーザー承認済み）。

## [3.17.3] - 2026-08-15
### Changed
- `detection_state.py` — `stream_timeout` のデフォルト値を `10.0` 秒 → `30.0` 秒に変更。
- `meteor_detector_rtsp_web.py` — `STREAM_TIMEOUT` 環境変数で `state.stream_timeout` を上書き可能にした。

本番機greeng4（Intel N100, 4コア）で3カメラ同時稼働時、CPU使用率が各カメラコンテナ99%前後に達しており、まれにOpenCVの`cap.read()`が10秒以上ブロックされることがあった。ダッシュボードのカメラ監視ウォッチドッグ（`stream_alive`判定、`state.last_frame_time`が`stream_timeout`秒更新されないとストールとみなす）がこれを誤ってストリーム断と誤検知し、検出プロセスを強制再起動させていた。再起動の瞬間に内部バッファのフレームが一括で流れ込み、タイムスタンプが極端に圧縮された状態で処理されることで、1回のイベントで6件もの流星が誤って連続検出され、書き出されるMP4のfpsも実際のカメラ映像より大幅に速く（異常値に）なる副作用が生じていた。stream_timeoutを30秒に緩和することで、CPU飽和による一時的な遅延を誤検知しにくくする。

## [3.17.2] - 2026-08-13
### Fixed
- `meteor_detector_realtime.py` — `write_mp4_clip_ffmpeg` 内で実測fpsを常に30.0へ上書きしていたバグを修正（`target_fps = 30.0 if abs(target_fps - 30.0) > 0.01 else 30.0` という三項演算子が両分岐とも30.0を返すため実質無意味な代入になっていた行を削除）。v1.22.0（コミット `86f8586`）から存在していた既存バグで、Tapo C120カメラへの交換をきっかけに顕在化した。Tapo C120は夜間IRモードで実効fpsが10〜20fps程度まで自動低下する仕様のため、実測fpsを無視して常に30fps固定でMP4のタイムスタンプ・GOP長を書き出した結果、検出動画の再生速度が実際の2〜3倍速に見える症状が発生していた。修正後は `sanitize_fps()` が返す実測fpsをそのまま使用する。本関数は全カメラ共通の検出動画書き出しコードのため、影響範囲はカメラ種別を問わず全カメラに及ぶ。

## [3.17.1] - 2026-06-27
### Added
- `dashboard_templates.py` — ダッシュボードWebUIのカメラ一覧画面に「マスクリセット」ボタンを追加（各カメラの除外マスクを画面から無効化可能に）。バックエンドはv3.17.0で追加済みの `POST /camera_mask_reset/{index}` を利用。

## [3.17.0] - 2026-06-27
### Added
- `http_handlers.py` / `dashboard_camera_handlers.py` / `dashboard_routes.py` / `dashboard.py` — カメラ単位のマスクリセット機能を追加（`POST /reset_mask` / `POST /camera_mask_reset/{index}`）。実行中の検出マスクを無効化し、保存済みマスク画像を削除する。既存の `/update_mask` / `/confirm_mask` / `/discard_mask` 系と同じ4レイヤープロキシ構造・レスポンス形式を踏襲。
- プレビュー画面に「マスクリセット」ボタンを追加。
- `tests/test_http_handlers.py` — マスク削除ヘルパー（パストラバーサル防御含む）のテストを追加。
- `documents/API_REFERENCE.md` — `/reset_mask` / `/camera_mask_reset/{index}` のエンドポイント仕様を追記。

## [3.16.0] - 2026-06-19
### Added
- `dashboard.py` / `dashboard_routes.py` — 検出設定を特定の1カメラのみへ適用する新規エンドポイント `POST /camera_settings/apply_one` を追加。リクエスト形式は `{camera, settings}` で、対象カメラは内部名または `camera_index` で指定する。既存の全カメラ一括適用 `apply_all` は無変更で温存（後方互換）。
- `dashboard_camera_handlers.py` — `handle_camera_settings_apply_one` を新設。対象カメラを線形解決し当該カメラのみへ設定を中継する。不正JSON・非object payload・カメラ解決不可・`settings` 非dict の各ケースは中継前に 400 を返し、対象外カメラへは到達しない。
- `dashboard_templates_settings.py` — `/settings` 画面に「対象カメラ」ドロップダウンと「現在値を読み込む」ボタンを追加。`__all__` 選択時は `apply_all`、個別カメラ選択時は `apply_one` を呼ぶ。カメラ表示名・内部名は `html.escape`（value は `quote=True`）でXSS対策済み。
- `tests/test_dashboard_routes.py` / `tests/test_dashboard_templates_settings.py` — `apply_one` の正常系・異常系、`current` の `process_min_dim`、ドロップダウン存在・XSSエスケープを検証するテストを追加。
- `documents/API_REFERENCE.md` / `documents/ARCHITECTURE.md` / `documents/CONFIGURATION_GUIDE.md` — 個別適用エンドポイント・設定反映2経路・対象カメラ選択の推奨手順を追記。

### Changed
- `dashboard_camera_handlers.py` — `GET /camera_settings/current` のレスポンス `results[i]` に `process_min_dim` を追加（既存フィールドは無変更）。これにより個別カメラ選択時に当該カメラの `process_min_dim` を基準に `exclude_edge_ratio` のpx換算ができるようになり精度が向上した。

## [3.15.7] - 2026-06-13
### Fixed
- `dashboard.py` — `/detections_mtime` エンドポイントが常に HTTP 500（`KeyError: 'mtime'`）を返していたバグを修正。Flask ルートが `get_detection_cache_snapshot()` の返り値に存在しない `mtime` キーを参照していたため。既存の `handle_detections_mtime`（`detections.db` の更新時刻を返す正しい実装）へ `_dispatch` で委譲するよう変更した。この 500 によりフロント側の更新ポーリングが毎回 `SyntaxError`（500 の HTML を `r.json()` でパース）で失敗し、バックオフでポーリング間隔が最大 30 秒まで伸び続け、検出一覧・動画の更新が「だんだん遅くなる」症状を引き起こしていた。

## [3.15.6] - 2026-05-15
### Fixed
- `meteor_detector_rtsp_web.py` — 再起動後に永続マスク（`/output/masks/<camera>_mask.png`）が `MASK_IMAGE` 環境変数のマスクで上書きされてしまうバグを修正。永続マスクが存在する場合は常に優先して読み込むよう変更した。

## [3.15.5] - 2026-05-10
### Fixed
- `dashboard_templates.py` — 夜別検出数グラフの合計値ラベル表示で透明traceのy値を合計値から固定値4に変更。棒の上端から常に一定距離の位置にラベルが表示されるようになった。

## [3.15.4] - 2026-05-10
### Fixed
- `dashboard_templates.py` — 夜別検出数グラフの合計値ラベルを透明trace + `cliponaxis: false` 方式に変更。各棒の上端から一定オフセットの位置にラベルが表示されるようになった。

## [3.15.3] - 2026-05-10
### Fixed
- `dashboard_templates.py` — 夜別検出数グラフの合計値ラベルを透明trace方式からannotations方式（`yref: 'paper'` 固定位置）に変更。データ値に関わらず常にグラフ上部の固定位置に表示されるようになった。

## [3.15.2] - 2026-05-10
### Fixed
- `dashboard_templates.py` — 統計グラフ縦軸を自動スケール（`tickmode: 'auto'` + `tickformat: 'd'`）に変更し、データが少ない場合に縦軸ラベルが詰まる問題を修正（夜別・時間帯別両グラフ）。

## [3.15.1] - 2026-05-10
### Fixed
- `dashboard_templates.py` — 統計グラフ縦軸を整数のみ・1刻み表示に修正（`tickmode: 'linear'` + `tickformat: 'd'` + `dtick: 1`、夜別・時間帯別両グラフ）。

### Changed
- `dashboard_templates.py` — 夜別検出数グラフの積み上げ棒上部に合計値を表示（透明trace方式、`hoverinfo: 'skip'`）。

## [3.15.0] - 2026-05-10
### Added
- `dashboard_templates.py` — 統計期間選択に「7夜」ボタンを先頭に追加。
- `tests/test_dashboard_templates.py` — `render_stats_html` の表示・デフォルト動作を検証するテストを4件追加。
- `documents/API_REFERENCE.md` — `/stats` エンドポイントの説明に初期表示7夜（`days=7` で `/stats_data` を呼び出す）の旨を追記。

### Changed
- `dashboard_templates.py` — 統計ビューのデフォルト表示期間を30夜から7夜に変更。

## [3.14.0] - 2026-04-22
### Added
- `dashboard_routes.py` — `compute_nightly_stats()` の各夜の辞書に `night_hours`（日没〜日の出の時間数、小数2桁）フィールドを追加。
- `dashboard_templates.py` — 統計テーブルに「観測時間」（日没〜日の出の時間数）と「検出/時」（時間あたり検出数）列を追加。
- `tests/test_stats.py` — `night_hours` フィールドの計算値・精度を検証するテストを2件追加。
- `documents/API_REFERENCE.md` — `GET /stats_data` レスポンスの `nights` 配列要素に `night_hours` フィールドを追記。

### Changed
- `dashboard_templates.py` — カメラ列クリーンアップ処理をクラスベースのセレクタに改善。

## [3.13.1] - 2026-04-20
### Fixed
- `dashboard_templates.py` — 統計グラフ（夜別）の凡例に `traceorder: 'normal'` を追加し、West→East の逆順表示を修正。
- `dashboard_templates.py` — 統計グラフ（時間帯別）のトレース順序を `cameras` 引数順に統一。

## [3.13.0] - 2026-04-20
### Added
- `dashboard_templates.py` — 検出一覧で同一カメラ・同一時刻の検出を一括連動選択する機能を追加。チェックボックスに `data-camera` / `data-time` 属性を付与し、`toggleSelectItem` に連動選択ロジックを追加。

### Security
- `dashboard_templates.py` — HTML 属性値内の `"` を `&quot;` にエスケープし、XSS リスクを排除。

## [3.12.0] - 2026-04-19
### Added
- `generate_compose.py` — `generate_logrotate_conf()` 関数を新規追加。ログファイルの日次ローテーション・90日保持・圧縮設定を生成する純粋関数。
- `generate_compose.py` — `main()` で `logrotate.conf` を自動生成するようになった。生成後に `cron` 設定例を標準出力に表示する。

## [3.11.3] - 2026-04-19
### Fixed
- `dashboard_templates.py` — 夜別検出統計グラフ（時間帯別）の凡例カラーがカメラ全体のインデックスではなく `hourly.cameras` 内のインデックスで決まっていたバグを修正。`renderHourlyChart` に `cameras` 配列を渡し、`cameras.indexOf(cam)` でカメラ名からグローバルインデックスを取得するよう変更。

## [3.11.2] - 2026-04-18
### Fixed
- `http_handlers.py` — `apply_settings` エンドポイントで手動更新済みマスクが上書きされるバグを修正。`masks/.generated_hashes.json` のハッシュ比較ガード（`_is_mask_manually_modified()`）を追加し、`generate_compose.py` と同等の保護を実現。

## [3.11.1] - 2026-04-18
### Changed
- ドキュメント全面改版: v3.6〜v3.11 の累積変更（SQLite 化・検出エンジン責務分割・マスク自動保護・カメラ名インデックス化）を `documents/` 配下の各リファレンスへ反映。
- `documents/ARCHITECTURE.md`: 削除シーケンス図を実装の順序（アセット参照カウント → 物理削除 → soft_delete）に合わせて修正。JSONL 側と SQLite 側のフィールド差（`clip_path` 等はファイル名のみ / `alternate_clip_paths` は SQLite 層で付与）を明記。
- `documents/DETECTOR_COMPONENTS.md`: v3.6.2 で追加されたモジュール節（`detection_state.py` / `detection_filters.py` / `recording_manager.py` / `http_handlers.py` / `astro_twilight_utils.py`）の見出し階層を H3 に統一し連番（1〜12）を整理。`MeteorEvent.to_dict()` が `id` を含まない点を明記。
- `documents/DOCKER_ARCHITECTURE.md`: `Dockerfile` / `Dockerfile.dashboard` の実体（`FROM python:3.11-slim-bookworm`・`CMD ["python3", "dashboard.py"]`・新規モジュールの COPY 追加）と記述を一致させた。RTSP 例示値を RFC5737 TEST-NET に変更。
- `documents/DETECTION_STORE.md`: `_normalize_detection_record()` が `id` を既存値優先で扱う挙動に修正。`migrate_jsonl_to_sqlite.py` の CLI 例を `DETECTIONS_DIR=./detections python scripts/migrate_jsonl_to_sqlite.py` に統一。
- `documents/SCRIPTS_REFERENCE.md`: `migrate_camera_dirs.py` のデフォルト本実行挙動を警告強化。`merge_detection_directories.py` のデフォルト引数値（`--source=南側` / `--target=camera2_10_0_1_3`）に注意書きを追加。TUI キー操作を箇条書き化。
- `documents/SECURITY.md`: カメラ名マイグレーション節に admonition と具体的なロールバックコマンドを追加。
- `documents/OPERATIONS_GUIDE.md`: v3.11.0 マイグレーション節に admonition・事前バックアップ・ロールバック手順を追記。運用スクリプト一覧を脚注ベースに整理し、`merge_detection_directories.py` の再実行時 JSONL 追記に関する注記を追加。
- `documents/CONFIGURATION_GUIDE.md`: 用語を「内部名（`CAMERA_NAME`）」/「表示名（`CAMERA_NAME_DISPLAY`）」の 2 語に統一。
- `documents/API_REFERENCE.md`: `/detections` の `> **備考:**` を mkdocs-material の admonition (`!!! note`) に変更。削除 API の節に DETECTION_STORE.md のロールバック手順へのリンクを追加。
- `documents/DETECTION_TUNING.md`: 鳥シルエット節のバージョン表記を `（v3.5.0+）` に統一し、opt-in/opt-out に既定有効/無効の補足を追加。
- `documents/ASTRO_UTILS.md`: `astro_twilight_utils.py` 節に明示アンカー `{#astro_twilight_utils}` を付与し、呼び出し箇所の表記揺れを解消。
- `documents/SETUP_GUIDE.md`: `streamers` ファイルの認証情報平文コミットに関する警告を追加。
- `mkdocs.yml`: `DETECTION_STORE.md` / `SCRIPTS_REFERENCE.md` を nav に追加。
- `README.md`: ファイル構成に v3.6.2 以降の新モジュール（`detection_state.py` / `detection_filters.py` / `recording_manager.py` / `http_handlers.py` / `astro_twilight_utils.py` / `detection_store.py` / `migrate_camera_dirs.py`）を反映。`documents/` 配下の新ドキュメント（`DETECTION_STORE.md` / `SCRIPTS_REFERENCE.md`）へのリンクを追加。アップグレード節に v3.6.2 / v3.10.0 / v3.11.0 を追加。

## [3.11.0] - 2026-04-18
### Changed
- `generate_compose.py`: `CAMERA_NAME` をIPベース（例: `camera1_192_168_1_10`）からインデックスベース（例: `camera1`）に変更。IPアドレスが変わってもカメラ名が変わらなくなる。
- `dashboard_config.py`: デフォルト CAMERAS 名をインデックスベースに更新。
- `dashboard_routes.py`: docstring 例をインデックスベース名に更新。
- `documents/API_REFERENCE.md` / `documents/ARCHITECTURE.md` / `documents/CONFIGURATION_GUIDE.md`: サンプル値をインデックスベース名に更新。

### Added
- `migrate_camera_dirs.py` 新規追加: 既存の IP ベースディレクトリを `camera1`/`camera2`/`camera3` に安全移行するスタンドアロンスクリプト（`--dry-run` / `--yes` 対応、DB 更新優先でファイルと DB の不整合を防止）。
- `tests/test_migrate_camera_dirs.py` 新規追加: 移行スクリプトのユニットテスト22件。

## [3.10.0] - 2026-04-14
### Added
- `generate_compose.py`: SHA256ハッシュによるマスク保護機能を追加。`masks/.generated_hashes.json` にハッシュを記録し、ダッシュボードで手動更新済みのマスクを `generate_compose.py` 再実行時に上書きしないよう保護する。
- `generate_compose.py`: `--force-overwrite-masks` フラグを追加。保護対象のマスクを強制上書きする場合に使用する。
- `generate_compose.py`: マスクあり時のみ `MASK_BUILD_DIR` 環境変数と `./masks:/app/masks_build` ボリュームマウントを docker-compose.yml に追記するよう変更。
- `http_handlers.py`: `/confirm_mask_update` でのホスト側 `masks/` への書き込みを追加（`MASK_BUILD_DIR` 環境変数経由）。パストラバーサル防止のため書き込み先を `MASK_BUILD_DIR` 直下に限定。
- `documents/ARCHITECTURE.md`: マスクライフサイクル（ビルド時マスク・ランタイムマスクの2段階管理、ダッシュボードからのマスク更新フロー）の説明を追加。
- `documents/CONFIGURATION_GUIDE.md`: マスク保護機能・`MASK_BUILD_DIR` 環境変数の説明を追加。
- `tests/test_generate_compose.py`: ハッシュ管理・マスク判定テストを9件追加。
- `tests/test_http_handlers.py`: 新規作成（3件）。

## [3.9.0] - 2026-04-13
### Added
- 統計ページに時間帯×カメラの検出数グループ棒グラフ（Plotly.js）を追加。
- `compute_hourly_stats()` 追加: 5秒グリーディー重複除去後、ローカル時刻の時単位で集計。
- `/stats_data` レスポンスに `hourly` キー（時間帯別検出数）を追加。
- `tests/test_stats.py`: 時間帯統計に関するテスト12件を追加。
- `documents/API_REFERENCE.md`: `/stats_data` の `hourly` レスポンスフィールド仕様を追記。

## [3.8.0] - 2026-04-13
### Added
- ナビゲーションに `aria-current="page"` を追加（アクセシビリティ改善）。

### Changed
- ダッシュボード UI 全面リニューアル（ライトモード移行）。
- 左固定サイドバーナビゲーション（ダーク）＋アンバーアクセントボーダーを導入。
- フォント刷新: Orbitron（見出し）/ Inter（本文）/ JetBrains Mono（数値）。
- カラーパレット刷新: ロゴタイプブルー `#1a8fc4`・アンバー `#d4860a` を軸に再設計。
- YouTube Live ボタンをカメラヘッダー内に移動。未設定カメラはグレーアウト表示。

## [3.7.0] - 2026-04-13
### Added
- `/stats` ページ: カメラ別・夜別（日没〜翌日の日の出）の流星統計ビューを追加。Plotly.js による積み重ね棒グラフをコンテナ幅フルで表示。
- `/stats_data` API: 重複除去済みの夜別流星統計を JSON で返す新エンドポイントを追加。
- `detection_store.query_detections_for_stats()`: 統計ページ向けクエリメソッドを追加。
- `tests/test_stats.py` 新規作成: `/stats` および `/stats_data` エンドポイントの単体テスト。
- `documents/API_REFERENCE.md`: `/stats` および `/stats_data` エンドポイント仕様を追記。

## [3.6.2] - 2026-04-12
### Changed
- `meteor_detector_rtsp_web.py`: 2,274行のモノリシック実装を責務単位で4ファイルに分割するリファクタリング（機能変更なし）。
- `detection_state.py` 新規作成: グローバル変数60個を `DetectionState` dataclass に集約。
- `detection_filters.py` 新規作成: フィルタ・パラメータ関数群（純粋関数）を分離。
- `recording_manager.py` 新規作成: 録画ジョブ管理・ffmpegプロセス制御を分離。
- `http_handlers.py` 新規作成: `MJPEGHandler` クラス・`ThreadedHTTPServer` を分離。
- `meteor_detector_rtsp_web.py`: エントリポイント・検出ループのみに縮小（2,274行 → 849行）。
- `Dockerfile`: 新規4ファイルの `COPY` を追加。

### Added
- `tests/test_detection_state.py` 新規作成: `DetectionState` の単体テスト。
- `tests/test_detection_filters.py` 新規作成: フィルタ関数群の単体テスト。

## [3.6.1] - 2026-04-12
### Added
- `meteor_detector_rtsp_web.py`: `filter_dark_objects()` 関数を追加。輝度が閾値未満のオブジェクト（鳥シルエット等）を除外する。
- 環境変数 `BIRD_FILTER_ENABLED`（通常時黒点フィルタ、デフォルト無効）を追加。
- 環境変数 `BIRD_MIN_BRIGHTNESS`（通常時除外輝度閾値、デフォルト 80）を追加。
- 環境変数 `TWILIGHT_BIRD_FILTER_ENABLED`（薄明時黒点フィルタ、デフォルト有効）を追加。
- 環境変数 `TWILIGHT_BIRD_MIN_BRIGHTNESS`（薄明時除外輝度閾値、デフォルト 80）を追加。
- `tests/test_filter_dark_objects.py` 新規作成: `filter_dark_objects()` の単体テスト8ケース。
- `documents/CONFIGURATION_GUIDE.md`: 新規環境変数4件の説明を追記。
- `documents/DETECTOR_COMPONENTS.md`: 黒点フィルタを含むフローチャートに更新。

## [3.6.0] - 2026-04-12
### Added
- `detection_store.py` 新規作成: スレッドセーフSQLite操作モジュール（WALモード・JSONL増分同期）。
- `scripts/migrate_jsonl_to_sqlite.py` 新規作成: 既存JSONLデータのSQLite移行スクリプト。
- `tests/test_detection_store.py` 新規作成: `detection_store` の単体テスト。

### Changed
- `dashboard_routes.py`: JSONL全行読み込みをSQLiteクエリに置換。削除・ラベル操作もSQLiteベースに変更。
- `tests/test_dashboard_routes.py`: SQLite対応フィクスチャを追加。
- `documents/ARCHITECTURE.md`: SQLiteストレージアーキテクチャを追記。
- `documents/CONFIGURATION_GUIDE.md`: SQLite関連環境変数・設定項目を追記。
- `documents/API_REFERENCE.md`: SQLite移行に伴うAPI変更点を追記。

## [3.5.1] - 2026-04-12
### Fixed
- `meteor_detector_rtsp_web.py`: flake8 E221（複数スペース）エラーを修正。

### Changed
- `generate_compose.py`: 薄明設定環境変数（`TWILIGHT_DETECTION_MODE` / `TWILIGHT_TYPE` / `TWILIGHT_SENSITIVITY` / `TWILIGHT_MIN_SPEED`）をコンテナテンプレートに追加。未設定でも機能が動作しなかった欠陥を修正。
- `meteor_detector_rtsp_web.py`: 薄明パラメータ切り替えロジックを `build_twilight_params()` ヘルパー関数として切り出し。
- `.coveragerc`: カバレッジ計測設定を追加。`build_twilight_params()` がカバレッジ対象になるよう調整。

### Added
- `.github/workflows/ci.yml`: カバレッジ閾値 `--cov-fail-under=70` を追加。
- `tests/`: `TestBuildTwilightParams`・朝方薄明 True 分岐・薄明環境変数出力検証など18件のテストを追加（合計157件）。

## [3.5.0] - 2026-04-12
### Added
- 薄明時の鳥誤認識抑制機能を追加（`astro_twilight_utils.py`）。
  - 薄明期間（civil / nautical / astronomical）を自動判定し、検出感度を自動切り替え。
  - `TWILIGHT_DETECTION_MODE=reduce`: 薄明時に厳しい感度プリセットで検出継続（鳥の低速移動を排除）。
  - `TWILIGHT_DETECTION_MODE=skip`: 薄明時に検出を完全停止。
  - 60秒キャッシュで薄明判定のコストを最小化。
  - `/stats` レスポンスに `twilight_active` / `twilight_detection_mode` / `twilight_type` を追加。
- 薄明設定UIパネルを設定画面（`/settings`）に追加。
- `.github/workflows/ci.yml`: lint / security / unit-tests / dep-audit の4ジョブ構成CIを追加。
- `tests/test_astro_twilight.py`: 薄明計算ユニットテスト10件を追加。

### Changed
- `documents/CONFIGURATION_GUIDE.md`: 薄明設定環境変数4つ（`TWILIGHT_DETECTION_MODE` / `TWILIGHT_TYPE` / `TWILIGHT_SENSITIVITY` / `TWILIGHT_MIN_SPEED`）を追記。
- `documents/API_REFERENCE.md`: `/stats` レスポンス例・`TWILIGHT_SKIP` ステータスを追記。

## [3.4.7] - 2026-04-12
### Security
- `dashboard.py`: `camera_embed` エンドポイントの `display_name` を `html.escape()` でエスケープ（XSS対策）。
- `dashboard_camera_handlers.py`: YouTube ffmpeg エラーログから RTMP URL（ストリームキー）が漏洩しないよう、例外の型名のみをログ出力するよう変更。
- `generate_compose.py`: 無効URL警告ログの RTSP 認証情報をマスク（`***` に置換）。

### Fixed
- `dashboard.py`: `go2rtc_asset` エンドポイントで `URLError` / `ValueError` / `TimeoutError` 発生時に503を返すよう修正。
- `generate_compose.py`: `_replace()` プライベートAPI使用を `urlunparse()` タプル形式に変更。
- `dashboard_templates.py`: 削除ボタンの表示制御を改善。
- `go2rtc.yaml` を git 管理から除外（`.gitignore` 対象だったが追跡が残っていた）。

### Changed
- `generate_compose.py`: 関数内 `import os` をモジュールレベルに移動（PEP 8準拠）。
- `pytest.ini`: `testpaths = tests` を明示し、不要なディレクトリの収集エラーを解消。

### Added
- `tests/`: セキュリティ修正に対応するテスト5件を追加（503エラーハンドリング×3・XSSエスケープ・URLマスク）。

## [3.4.6] - 2026-04-10
### Changed
- 検出結果一覧の全選択UIを常時表示化。
  - 選択モードのトグルボタン（「選択削除」/「キャンセル」）を廃止。
  - チェックボックス・「全選択/全解除」ボタン・「選択した N 件を削除」ボタンを日付選択直後から表示。
  - 誤検出が多い際に選択モードを有効化する手順が不要になった。

### Fixed
- `Dockerfile.dashboard` の apt インストールを改善。
  - BuildKit キャッシュマウント（`--mount=type=cache`）を使用し、並列ビルド時のディスク枯渇を回避。
  - 不要だった `AllowInsecureRepositories` / `--allow-unauthenticated` フラグを削除。

## [3.4.5] - 2026-04-06
### Changed
- YouTube 配信エンコーダのフォールバックを3段階に拡張（QSV → VAAPI → libx264）。
  - Intel QSV 利用可能時: `h264_qsv` 720p 2000kbps（N100 等最新 Intel 向け）。
  - QSV 不可・VAAPI 利用可能時: `h264_vaapi` 720p 2000kbps（旧世代 Intel / AMD GPU 向け）。
  - どちらも不可の場合: `libx264 ultrafast` 720p 2000kbps（CPU エンコード）。
  - VAAPI 判定は `/dev/dri/renderD128` への初回アクセス時にのみ実行し、結果をキャッシュ。
- `generate_compose.py`: OpenCV が利用できない状態でマスク画像を指定した場合、`sys.exit(1)` で即時終了するよう変更。

### Fixed
- `Dockerfile.dashboard` を `ubuntu:24.04` から `python:3.11-slim-bookworm` (Debian 12) ベースに変更。
  - Docker Desktop for Mac の時刻ずれによる GPG 署名検証エラーを `AllowInsecureRepositories` / `--allow-unauthenticated` でバイパス。
  - Ubuntu 専用の `libmfx-gen1.2` パッケージを削除。
  - Python ランタイムをベースイメージから流用しインストール手順を簡略化。

## [3.4.4] - 2026-04-03
### Changed
- YouTube 配信エンコードをマルチプラットフォーム対応に変更。
  - 起動時に Intel QSV が使用可能か自動検出し、利用可能なら `h264_qsv`、そうでなければ `libx264 ultrafast 720p` にフォールバック。
  - Apple Silicon (M2以降) / QSV非対応環境では libx264 ultrafast で動作。
  - `Dockerfile.dashboard` の Intel QSV パッケージインストールを amd64 のみに限定（arm64 環境でのビルドエラーを解消）。
  - `generate_compose.py` の `/dev/dri` デバイスマッピングを `/dev/dri` が存在する環境のみ追加するよう変更。

## [3.4.3] - 2026-04-03
### Fixed
- YouTube Live 配信を Intel QSV ハードウェアエンコードで安定化。
  - `libmfx-gen1.2` と `intel-media-va-driver-non-free` のインストールで N100 の QSV が動作するようになった。
  - `Dockerfile.dashboard` に QSV ドライバーパッケージを追加。
  - `generate_compose.py` の dashboard コンテナに `/dev/dri` デバイスマッピングを追加。
  - h264_qsv (2000kbps) でエンコードし YouTube 推奨ビットレートを満たしつつ CPU 負荷をほぼゼロに。

## [3.4.2] - 2026-04-03
### Fixed
- YouTube Live 配信が切断後に自動復帰しない問題を修正。
  - ffmpeg をバックグラウンドスレッドで監視し、切断時に15秒待機後に自動再接続するループを実装。
  - Intel QSV / VAAPI が N100 環境で動作しなかったため `-c:v copy` に戻した。
  - `generate_compose.py` の dashboard コンテナから `/dev/dri` デバイスマッピングを削除（QSV不使用）。

## [3.4.1] - 2026-04-03
### Fixed
- YouTube Live 配信が頻繁に切断される問題を修正。
  - libx264 再エンコードによる CPU 過負荷（speed < 0.1x）が原因で YouTube 側から切断されていた。
  - エンコード設定を `libx264 ultrafast + 720p + 2000kbps` に変更し、CPU 負荷を大幅に削減。
  - `-c:v copy` モードでは ATOMCAM2 のネイティブビットレート（〜500kbps）が低すぎて YouTube が切断するため再エンコード方式を採用。

## [3.4.0] - 2026-04-02
### Added
- 多地点流星三角測量システムを追加（`triangulation/`, `triangulation_server.py`, `station_reporter.py`）。
  - 複数の観測拠点から同一流星を同時検出し、スキューライン最近接点アルゴリズムで3D軌道（高度・緯度経度・速度）を算出。
  - ピンホールカメラモデルによるピクセル座標 → 方位角・仰角変換（`triangulation/pixel_to_sky.py`）。
  - WGS84 / ECEF / ENU 座標変換（`triangulation/geo_utils.py`）。
  - 時刻±5秒の時間窓 + 角度相関によるイベントマッチング（`triangulation/event_matcher.py`）。
  - Flask 中央サーバ（SQLite 永続化、REST API）と Deck.gl + MapLibre GL による3Dマップ UI。
  - 高度スケール調整（1×〜100×）、観測拠点 FOV 可視化、地表面投影線、信頼度フィルター。
  - `station.json` が存在する場合に `docker-compose.yml` へ `station-reporter` サイドカーを自動追加（`generate_compose.py`）。
  - デモ用スクリプト `demo_triangulation.py`（合成データ3拠点・5流星、ポート8090）。
  - ユニットテスト40件（`tests/test_geo_utils.py`, `test_pixel_to_sky.py`, `test_triangulator.py`, `test_event_matcher.py`）。
  - アーキテクチャ・アルゴリズム・デプロイ手順を Mermaid 図付きで解説（`documents/TRIANGULATION.md`）。

## [3.3.1] - 2026-04-01
### Fixed
- YouTube Live 配信の開始/停止が正しく動作しない問題を修正。
  - go2rtc の ffmpeg 機能はストリーム削除後もプロセスが残留するバグがあったため、
    dashboard コンテナ内で ffmpeg サブプロセスを直接管理する方式に変更。
  - 停止時は `terminate()` → `kill()` で確実に RTMP 接続を切断。
  - 開始時は `-re` フラグでリアルタイム読み込みを強制し、「リアルタイムより高速」送信警告を解消。
  - `-r 20 -maxrate 2000k -bufsize 2000k` による CFR 変換と CBR 制御を追加。
  - 停止後に再開始すると失敗する問題を修正。
- go2rtc.yaml から `publish` セクションおよび `camera{N}_youtube` ストリームを削除（go2rtc 自動配信との競合解消）。

### Changed
- YouTube 配信アーキテクチャを変更: go2rtc の `publish` セクション → dashboard コンテナ内 ffmpeg サブプロセスによる直接 RTMP 送信。
- `Dockerfile.dashboard` に ffmpeg を追加。
- go2rtc の役割をカメラ RTSP 中継と WebRTC 配信のみに限定。

## [3.3.0] - 2026-03-31
### Added
- ダッシュボードからカメラ単位で YouTube Live 配信の開始/停止が可能に。
- `streamers` ファイルの4番目のフィールドに `youtube:STREAM_KEY` を指定すると、ダッシュボードに「YouTube配信」ボタンを表示。
- ダッシュボード API に `POST /youtube_start/{index}`、`POST /youtube_stop/{index}`、`GET /youtube_status/{index}` を追加。
- ダッシュボード環境変数 `CAMERA{i}_YOUTUBE_KEY`、`CAMERA{i}_RTSP_URL`、`GO2RTC_API_URL` を追加。
- 配信中は「配信中 LIVE」ボタンがパルスアニメーションで表示され、10秒間隔で配信状態を自動ポーリング。

## [3.2.5] - 2026-03-22
### Fixed
- ダッシュボードのフッタにあるバージョンリンクから `CHANGELOG.md` を開けない問題を修正し、`CHANGELOG.md` をダッシュボードコンテナへ同梱。

### Changed
- `/changelog` エンドポイントをサーバ側 Markdown レンダリングへ切り替え、モーダル表示を HTML ベースに変更。
- changelog レンダリング用に `Markdown` 依存を追加し、関連するダッシュボードテストを更新。

## [3.2.4] - 2026-03-21
### Changed
- カメラライブ通信方式の既定値を `webrtc` に変更し、`CAMERA*_STREAM_KIND` 未指定時も WebRTC を優先するよう統一。
- `generate_compose.py` の `--streaming-mode` 既定値を `webrtc` に変更し、新規生成される構成で `go2rtc` を前提としたライブ表示を有効化。
- 設定ガイドと関連テストを更新し、既定のライブ表示方式が `webrtc` であることを反映。

## [3.2.3] - 2026-03-21
### Added
- GitHub に新バージョンが push された際に自動で pull & rebuild する `auto_update.sh` を追加。
- msmtp を使ったメール通知に対応。更新完了・失敗時に `[Meteo]` 件名でメールを送信。
- msmtp 設定のサンプルファイル `msmtprc.sample` を追加。

## [3.2.2] - 2026-03-21
### Fixed
- 画像リクエストのパスが検出ディレクトリ外に逸脱するパストラバーサルを修正。

### Changed
- 各種ドキュメント（API リファレンス・アーキテクチャ・設定・Docker・運用・セキュリティ・セットアップ）を v3.2.1 の実装に合わせて改版。

## [3.2.1] - 2026-03-19
### Fixed
- 手動録画で RTSP 音声が `pcm_alaw` の場合に MP4 へ `-c copy` できず録画開始に失敗する問題を修正し、映像のみを MP4 保存するよう改善。
- 手動録画ファイルの探索先を各カメラ出力ディレクトリ配下 `manual_recordings/...` に合わせ、検出一覧カレンダーへ反映されない問題を修正。

### Changed
- 手動録画の完了後にサムネイル JPEG を自動生成し、検出一覧からプレビューしやすい表示へ改善。
- ダッシュボードの検出一覧で手動録画にも「プレビュー」と「削除」を表示し、専用削除 API で MP4/JPEG をまとめて削除できるよう改善。

## [3.2.0] - 2026-03-19
### Added
- カメラライブ画面にカメラ別の「録画予約」UIを追加し、開始時刻と録画秒数を指定して手動録画できるよう改善。
- ダッシュボードに `GET /camera_recording_status/{index}`、`POST /camera_recording_schedule/{index}`、`POST /camera_recording_stop/{index}` を追加。
- カメラ側 API に `GET /recording/status`、`POST /recording/schedule`、`POST /recording/stop` を追加し、RTSP入力を `ffmpeg` で MP4 保存できるよう改善。

### Changed
- カメラ統計レスポンス `/camera_stats/{index}` と `/stats` に録画状態を含め、予約中・録画中・完了・停止をダッシュボードへ反映するよう変更。
- 手動録画の保存先を各カメラ出力ディレクトリ配下 `manual_recordings/<camera>/` に統一。

## [3.1.1] - 2026-03-15
### Changed
- `generate_compose.py` で `--streaming-mode webrtc` を使う際、`go2rtc` の candidate host を既定でローカル IP から自動検出するよう改善。
- WebRTC / go2rtc / candidate 設定まわりの README、セットアップ、運用、API、アーキテクチャ文書を現行構成に合わせて改版。

### Fixed
- OpenCV 未導入環境で昼間画像付き `streamers` を使うと `generate_compose.py` 全体が停止し、`docker-compose.yml` や `go2rtc.yaml` が生成されない問題を修正。
- `generate_compose.py` の警告表示を見直し、OpenCV 未導入時はマスク生成のみスキップすることが分かるメッセージへ改善。

## [3.1.0] - 2026-03-15
### Added
- ダッシュボードのライブ表示方式として `WebRTC` を正式サポートし、`go2rtc` 経由のブラウザ向け低遅延配信を利用可能に。
- `generate_compose.py` に `--streaming-mode webrtc` と `--go2rtc-candidate-host` を追加し、`go2rtc.yaml` の生成と `webrtc.candidates` の明示設定を自動化。

### Changed
- ダッシュボードの WebRTC 埋め込みを専用ページ化し、`go2rtc` アセットのプロキシ配信とホスト名ベースの WebSocket 接続へ変更。
- Docker 配下で WebRTC が `MSE` にフォールバックしやすかった構成を見直し、`go2rtc` がブラウザから到達可能な candidate を返せる運用手順とサンプル設定へ更新。

### Fixed
- `go2rtc` が Docker/NAT 配下で不達な candidate を返し、ブラウザ表示が `MSE` にフォールバックする問題を修正。
- ダッシュボードの WebRTC オーバーレイ表示と `visibility` 復帰処理がライブ映像を覆ってしまう問題を修正。

## [3.0.0] - 2026-03-15
### Removed
- 標準の MP4 直出力に対して実効性のなかった旧互換オプション `fb_normalize` / `fb_delete_mov` を削除。
- カメラ設定 UI、`generate_compose.py`、`install.sh`、Docker 起動オプションから `fb_normalize` / `fb_delete_mov` の設定経路を削除。

### Changed
- 関連ドキュメントとサンプル設定を、MP4 直出力を前提とした現行仕様に更新。

## [2.0.0] - 2026-03-15
### Changed
- ダッシュボードの未使用な `GET /camera_stream/{index}` 中継ルートを削除し、ブラウザから各カメラの `/stream` へ直接接続する構成に整理。
- 設定画面 HTML 生成 (`render_settings_html`) を `dashboard_templates_settings.py` へ分割し、ダッシュボード画面テンプレートとの責務を分離。
- マスク生成ロジック（除外マスク / ノイズ帯マスク）を `meteor_mask_utils.py` へ分割し、`meteor_detector_rtsp_web.py` と `generate_compose.py` で共通利用する構成に整理。
- カメラ操作系ハンドラ（snapshot/mask/restart/settings反映）を `dashboard_camera_handlers.py` へ分割し、`dashboard_routes.py` はルーティング調停と監視系処理に集中する構成へ整理。
- カメラ設定一括反映で、成功時に「反映完了: X / Y 台」ダイアログを表示するよう改善。

### Fixed
- カメラ設定画面で API が `HTTP 200` かつ `success: false` を返した場合に `Error: HTTP 200` と表示される問題を修正し、API の失敗理由を優先表示するよう改善。
- カメラコンテナの起動時に `meteor_mask_utils` が見つからず再起動ループに入る問題を修正し、Docker イメージへ `meteor_mask_utils.py` を同梱。

## [1.24.1] - 2026-03-14
### Added
- ダッシュボードに `GET /health` を追加し、コンテナやリバースプロキシ配下からの疎通確認をしやすく改善。

### Changed
- `dashboard.py` を Flask のアプリファクトリ構成へ整理し、`app = create_app()` を公開して WSGI 配備やコンテナ運用で扱いやすい構成へ変更。
- 監視スレッドの起動を初回リクエスト時にも行うよう見直し、`python dashboard.py` 以外の起動経路でもカメラ監視・検出監視が有効になるよう改善。
- ダッシュボード関連レスポンスの no-cache ヘッダー付与を共通化。

### Fixed
- Flask アプリとして import して起動した場合に、バックグラウンド監視が開始されないケースを修正。

## [1.24.0] - 2026-03-14
### Added
- 検出データの運用整備として、ID ベース移行・孤立ファイル救済・検出ディレクトリ統合を行う各種スクリプトを追加。
- カメラ側 `/stats` とランタイム設定に `detection_enabled` を反映し、ダッシュボードから全カメラの検出停止・再開を制御できるよう改善。
- RTSP 接続障害の切り分けをしやすくする診断ログと到達性確認ロジックを追加。

### Changed
- 検出 ID の生成規則を、`timestamp` に加えて `start_time` / `end_time` / `start_point` / `end_point` を含む現行形式へ統一し、保存ファイル名もその ID 断片を含む形式へ更新。
- `faint` 感度プリセットの現行実装値 (`diff_threshold=16`, `min_brightness=150`, `min_area=5`, `max_distance=90`) と、RTSP Webでの追跡輝度自動調整（`min_brightness_tracking=120`）に合わせて、README と技術ドキュメントの記述を更新。
- `CAMERA_NAME_DISPLAY` は UI 表示専用であり、保存先ディレクトリ・マスク保存名・ランタイム設定ファイル名には内部名を使い続ける点を、README と運用/設定ドキュメントへ追記。

### Fixed
- 孤立検出ファイルの救済で新規追加されるレコードの `id` が独自規則になっていた問題を修正し、本流の検出 ID 管理と一致する形式へ是正。

## [1.23.1] - 2026-03-09
### Changed
- ダッシュボードの検出インディケータを、検出中・期間外・期間内だが停止疑い・状態確認中で判別できる表示へ変更。
- カメラサーバの `Detect` 表示を `IDLE` 一括表示から見直し、`DETECTING` / `OUT_OF_WINDOW` / `WAITING_FRAME` / `STREAM_LOST` を返せるよう改善。

### Fixed
- 検出時間帯の計算ロジックを修正し、定義どおり「当日日没から翌日の日出まで」を夜間ウィンドウとして扱うよう是正。
- 検出時間帯判定まわりとダッシュボード表示まわりの回帰テストを追加。

## [1.23.0] - 2026-03-09
### Added
- 短く暗い流星の取りこぼし低減を目的とした新しい感度プリセット `faint` を追加。既存の `medium` / `high` を崩さず、設定UIやランタイム設定から切り替え可能に。

### Changed
- `README.md`、検出チューニング、構成ガイド、Docker関連ドキュメントを改版し、感度プリセットに `faint` を反映。

### Fixed
- カレンダービューに追加していた夜間天気表示を撤去し、API仕様上の期間制限で `--` 表示に落ちる問題を解消。

## [1.22.0] - 2026-03-08
### Added
- ダッシュボードにカメラ専用ページ `GET /cameras` を追加し、検出一覧中心のトップページとライブカメラ表示を分離。
- 最近の検出表示をカレンダービュー化し、日付単位で検出件数と対象イベントを追いやすく改善。
- ダッシュボード最上部に Meteo ロゴと `Meteor Detection Dashboard` ヘッダーを追加。

### Changed
- ダッシュボードのトップページ `/` を検出一覧中心の構成へ見直し、カメラライブ表示は `/cameras` 側へ集約。
- ブラウザからのライブ表示で、条件が合う場合はダッシュボード中継ではなく各カメラの `/stream` へ直接接続するよう変更し、表示の安定性を改善。
- カメラ内部名と表示名の扱いを整理し、UIでは表示名を優先しつつ、ディレクトリ名・API・ファイル参照では内部名を維持。
- 単体カメラおよびダッシュボードのマスク更新フローを、プレビュー生成後に適用・破棄を選べる確認方式へ統一。
- 検出画像と動画の参照を、ログ記録値よりも実在ファイルを優先して解決するよう改善。
- 検出クリップの標準出力形式を `.mov` から `.mp4` へ変更し、`isom` / `avc1` / `Constrained Baseline` / `30fps` / `15360 tbn` を満たす MP4 を直接出力するよう変更。
- クリップ保存処理を `ffmpeg` 直書き優先へ変更し、従来の MOV 中間ファイル経由を不要化。

### Fixed
- カレンダービューのテンプレート展開不備を修正し、月別グリッドが正しく描画されるよう改善。
- ダッシュボードでのストリーム再接続処理を簡素化し、不要な再試行や画面遷移時の不安定さを軽減。
- MP4 直接出力経路で常に OpenCV フォールバックへ落ちていた保存処理を修正し、意図した `ffmpeg` エンコード条件が実際に適用されるよう改善。

## [1.20.4] - 2026-03-06
### Fixed
- ダッシュボードの「それ以外」一括削除 API (`POST /bulk_delete_non_meteor/<camera>`) で、パス解析のオフバイワンによりカメラ名先頭1文字が欠落し、対象ディレクトリを特定できず削除できない問題を修正。
- 一括削除ルートの回帰テストを追加し、通常のカメラ名と実運用形式（例: `camera1_10_0_1_25`）の両方で正しく処理されることを検証。

## [1.20.3] - 2026-03-06
### Fixed
- ダッシュボードのライブストリーム復帰安定性を改善。バックグラウンド復帰後に `通信遅延を検知（再接続中）` と `接続中` を往復し続けるケースに対し、再接続の多重発行抑止・段階的リカバリウェーブ・ウォームアップ期間中の過剰再試行抑制を追加。
- ストリーム表示で白いプレースホルダ矩形が見える問題を軽減。再接続時にプレースホルダ画像への差し替えを挟まないよう変更し、視覚的なチラつきを抑制。
- `stream_alive` が正常な場合にフロント側の生存時刻を更新するよう修正し、`onload` 取りこぼし時の誤判定再接続ループを抑制。
- `fb_normalize` / `fb_delete_mov` 利用時に `.mov` しか残らない問題への対策として、カメラコンテナに `ffmpeg` を同梱。あわせて `ffmpeg` / `ffprobe` 未導入時の警告ログを明確化。

## [1.20.2] - 2026-02-25
### Fixed
- 日本語名のカメラ（例: 東側）でスナップショット保存が失敗する問題を修正。Pythonの `str.isalnum()` は日本語文字に対しても `True` を返すため、ダウンロードファイル名に日本語が含まれると HTTP ヘッダーの `latin-1` エンコードで `UnicodeEncodeError` が発生し、レスポンスが壊れてダウンロードできなかった。`c.isascii()` も条件に追加することで ASCII 文字のみをファイル名に使用するよう修正。

## [1.20.1] - 2026-02-25
### Fixed
- 日本語名のカメラディレクトリ（例: 東側、西側）で画像が表示されない問題を修正。`handle_image` でURLパスのカメラ名をURLデコードしていなかったため、`%E6%9D%B1%E5%81%B4` のようなエンコード済み文字列でファイルを検索して見つからなくなっていた。
- 同じ原因で、日本語名カメラの検出を削除しても「0個のファイルを削除しました」となる問題を修正。`handle_delete_detection` でもカメラ名をURLデコードするよう修正。

## [1.20.0] - 2026-02-25
### Added
- streamersファイルの第3パラメータとしてカメラ表示名を追加し、UI上でIPアドレス表記ではなく分かりやすい名称（例: 東側、南側、西側）で表示可能に。
- 環境変数 `CAMERA_NAME_DISPLAY` を新設し、UI表示専用の名称を設定可能に（システム内部では従来通り `CAMERA_NAME` を使用）。
- generate_compose.py でstreamersファイルの3番目のパラメータを `display_name` として解析し、Docker Compose設定に `CAMERA_NAME_DISPLAY` を自動生成。

### Changed
- ダッシュボードのカメラカード、再起動確認ダイアログでカメラ表示名を使用するよう改善。
- カメラサーバのWebページタイトルとヘッダーでカメラ表示名を使用するよう改善。
- docker-compose.ymlのコメントをIPアドレス表記から表示名に変更し、可読性を向上。

### Fixed
- 一時的にCAMERA_NAMEに表示名を設定していた実装を修正し、ディレクトリ名・ファイルパス・API通信では従来通りのカメラ名（例: camera1_10_0_1_25）を使用するよう是正。
- スクリーンショットのダウンロードファイル名が正しく生成されない問題を、CAMERA_NAMEとCAMERA_NAME_DISPLAYの分離により解決。

## [1.19.0] - 2026-02-25
### Changed
- 最近の検出リストの表示方法を、カメラ別グループ化から時系列順（日付内で新しい順）に変更し、全カメラの検出を一覧で確認しやすく改善。
- 検出アイテムの時刻表示にカメラ名を追加（例: `2026-02-25 05:30:00 | camera1_10_0_1_25`）し、時系列表示でもどのカメラの検出かが即座に判別可能に。
- カメラ別の「それ以外を一括削除」ボタンを日付ヘッダーに移動し、時系列表示でもカメラごとの一括削除が可能。

### Changed
- すべてのUIボーダー（カメラカード、日付グループ、検出グループタイトル等）を統一スタイル（3px solid #4a6f9f）に変更し、視認性を向上。

## [1.18.0] - 2026-02-24
### Added
- ダッシュボードに「それ以外」ラベルが付いた検出の一括削除機能を追加し、カメラごとに非流星イベントを効率的に削除可能化。
- 検出リストの各カメラグループタイトルに「それ以外を一括削除」ボタンを追加し、該当件数を表示。
- favicon.svg を追加し、マスコットのカメラレンズ部分をベースにしたブランドアイコンを提供。

### Fixed
- 検出ラベルを「それ以外」に変更した時点で一括削除ボタンが即座に表示されない問題を修正し、リロードなしで UI を更新するよう改善。

## [1.17.0] - 2026-02-23
### Added
- ダッシュボードのカメラカードに「カメラサーバ生存」インディケータを追加し、サーバ監視状態（応答あり/応答なし/判定保留）を可視化。
- 各インディケータ（ストリーム接続・カメラサーバ生存・検出処理・マスク適用）にホバー時ヘルプメッセージを追加。

### Changed
- インディケータ表示を `monitor_stop_reason` と連動させ、サーバ未到達時は赤、初期/一時停止時は灰で表示するよう改善。

## [1.16.0] - 2026-02-19
### Added
- 検出パラメータに `exclude_edge_ratio`（画面四辺の周辺除外率）を追加し、端部ノイズを検出対象から除外できるよう改善。
- 全カメラ設定画面に `exclude_edge_ratio` の入力欄とHELP説明を追加。
- 全カメラ設定画面で、デフォルト値から変更された入力項目を赤枠表示する差分ハイライトを追加。

### Changed
- `POST /apply_settings` とランタイム設定保存に `exclude_edge_ratio` を追加し、再起動後も設定が維持されるよう改善。

## [1.15.0] - 2026-02-19
### Added
- 全カメラ設定画面に「デフォルト値に戻す」ボタンを追加し、既定値をフォームへ即時反映できるように改善。
- 全カメラ設定画面の各セクション（運用プリセット、基本検出、追跡・結合、誤検出抑制）に、折りたたみ式 HELP を追加。

### Changed
- 全カメラ設定画面の `sensitivity` 入力を自由入力から選択式（`low` / `medium` / `high` / `fireball`）へ変更。
- 全カメラ設定画面の `select` 高さを他フォームと統一し、UIの視認性を改善。
- ランタイム設定の保存先を共通パス（`/output/runtime_settings/<camera>.json`）優先に変更し、従来パスとの互換読み込みを維持。
- `POST /apply_settings` 適用時の保存処理を強化し、再起動後も変更パラメータを復元できるように改善。

## [1.14.0] - 2026-02-19
### Added
- ダッシュボードの全カメラ設定UIに、録画前後マージン設定（`clip_margin_before` / `clip_margin_after`）を追加。
- 各設定項目に日本語説明を追加し、項目名の末尾にパラメータ名を併記する表示へ変更。
- 関連ドキュメントに誤検出抑制機能（nuisance mask系）とランタイム設定反映手順を追記。

### Changed
- ダッシュボードから適用した設定をカメラプロセスへ即時反映できる項目を拡張し、再ビルド不要で主要パラメータを変更可能化。
- カメラ側 `POST /apply_settings` で `clip_margin_before` / `clip_margin_after` を受け付け、保存動画の前後余白時間を運用時に調整可能化。
- `save_meteor_event` 呼び出し時の固定余白値を設定値連動へ変更し、複合クリップ（`composite_after`）にも反映。

## [1.13.0] - 2026-02-19
### Added
- ダッシュボードに全カメラ設定ページ `GET /settings` を追加し、検出パラメータを一括編集できるUIを実装。
- ダッシュボードに設定APIを追加:
  - `GET /camera_settings/current`（現在値取得）
  - `POST /camera_settings/apply_all`（全カメラへ一括適用）
- カメラ側にランタイム設定反映API `POST /apply_settings` を追加。
- ダッシュボードの設定機能に関するルート/テンプレートテストを追加。

### Changed
- ダッシュボードのヘッダーに「全カメラ設定」への導線を追加。
- `POST /apply_settings` で、基本検出・追跡/結合・誤検出抑制（nuisance関連）・マスク系パスの即時反映に対応。
- `/stats` の `settings` に、一括設定UIで扱う主要パラメータ（`diff_threshold`、`min_linearity`、`nuisance_*` など）を含めるよう拡張。

## [1.12.0] - 2026-02-18
### Added
- RTSP検出に電線・部分照明向けのノイズ帯マスク機能を追加（`nuisance_mask`）。
- 夜間基準画像からノイズ帯を抽出する処理を追加（`Canny + HoughLinesP + dilate`）。
- RTSP CLIに以下を追加:
  - `--nuisance-mask-image`
  - `--nuisance-from-night`
  - `--nuisance-dilate`
  - `--nuisance-overlap-threshold`
- 誤検出抑制のユニットテスト `tests/test_meteor_detector_nuisance.py` を追加。

### Changed
- `DetectionParams` に誤検出抑制パラメータを追加:
  - `nuisance_overlap_threshold`
  - `nuisance_path_overlap_threshold`
  - `min_track_points`
  - `max_stationary_ratio`
  - `small_area_threshold`
- 候補物体段階で、ノイズ帯との重なり率が高い小領域を除外する判定を追加。
- トラック確定時に、追跡点数不足・高静止率・ノイズ帯経路重なりを除外する判定を追加。
- 誤検出抑制のデバッグログ（`rejected_by=...`）を出力するよう変更。

### Changed
- `documents/DETECTION_TUNING.md` に、電線・部分照明の誤検出を減らすための新オプション説明と推奨チューニング手順を追記。

## [1.11.18] - 2026-02-10
### Fixed
- ダッシュボード上部ステータスバー（総検出数/カメラ数/System CPU/稼働時間/検出時間帯）の値・ラベルのベースラインずれを修正。
- `stats-bar` を下端基準で揃えるレイアウトへ変更し、フォントサイズ差がある項目間でも視覚的に整列するよう改善。

## [1.11.17] - 2026-02-10
### Changed
- `GET /dashboard_stats` の `cpu_percent` を、ダッシュボードプロセスCPUではなくシステム全体CPU使用率を返す仕様へ変更。
- Linux環境では `/proc/stat` 差分でCPU使用率を算出し、取得不可時は `getloadavg()` ベースの近似へフォールバックするよう変更。
- ダッシュボード上部メトリクス表示ラベルを `Dashboard CPU` から `System CPU` に変更。

## [1.11.16] - 2026-02-10
### Changed
- カメラ監視の責務をダッシュボードのブラウザJavaScriptから `dashboard` プロセス側へ移管し、サーバー常駐スレッドで `camera*/stats` を定期監視して停止判定するよう変更。
- `GET /camera_stats/{index}` はカメラへ都度プロキシする方式から、サーバー監視キャッシュを返す方式へ変更。
- ダッシュボードUI側の自動復旧ロジック（自動トグル/自動再起動要求）を撤去し、UIは監視状態表示と操作に専念する構成へ整理。

### Added
- サーバー側カメラ監視制御を追加（`start_camera_monitor` / `stop_camera_monitor`）。
- 監視メタ情報を `camera_stats` レスポンスへ追加（`monitor_enabled` / `monitor_checked_at` / `monitor_error` / `monitor_stop_reason` / `monitor_last_restart_at` / `monitor_restart_count` / `monitor_restart_triggered`）。
- カメラ監視用の環境変数を追加（`CAMERA_MONITOR_ENABLED` / `CAMERA_MONITOR_INTERVAL` / `CAMERA_MONITOR_TIMEOUT` / `CAMERA_RESTART_TIMEOUT` / `CAMERA_RESTART_COOLDOWN_SEC`）。

## [1.11.15] - 2026-02-09
### Changed
- ダッシュボードの自動復旧を段階化し、`stream_alive` 低下時はまず「常時表示」の自動再適用（`OFF -> ON`）を実施してから、必要時のみ自動再起動へフォールバックするよう変更。

### Added
- 自動復旧の進行状況を開発者コンソールへ構造化ログ（`[auto-recovery]`）として出力する計測を追加。
- ダッシュボードテンプレートテストに、自動トグル復旧ロジックとログ出力コードの存在確認を追加。

## [1.11.14] - 2026-02-08
### Fixed
- ダッシュボード初期表示時のストリーム接続を `2秒` 間隔の段階接続に変更し、同時接続による表示途切れを抑制。

## [1.11.13] - 2026-02-08
### Fixed
- ダッシュボードの `GET /camera_stream/{index}` プロキシで MJPEG 読み取りタイムアウトを `300s` に延長し、30秒ごとの切断を抑制。
- MJPEG 中継チャンクサイズを `4KB` から `64KB` に拡大し、ストリーム転送効率を改善。
- クライアント切断時（`BrokenPipeError` / `ConnectionResetError`）の例外処理を追加し、不要なエラー応答を抑制。

## [1.11.12] - 2026-02-08
### Added
- ダッシュボード自身のCPU使用率を返す `GET /dashboard_stats` を追加。
- ダッシュボード上部の統計バーに `Dashboard CPU` 表示を追加し、5秒ごとに更新するよう変更。

### Changed
- 監視スレッドでダッシュボードCPU使用率のサンプル更新を行うよう変更。
- ルートテストに `GET /dashboard_stats` の検証を追加。

## [1.11.11] - 2026-02-08
### Added
- ダッシュボードのカメラ操作行に「常時表示」チェックボックスを追加し、カメラごとにライブストリーム常時表示のON/OFFを選択可能に変更。

### Changed
- 「常時表示」OFFのカメラはストリーム接続と再接続を停止し、カード上で `常時表示オフ` を表示するよう変更（検出統計取得と操作は継続）。
- ストリーム常時表示の選択状態を `localStorage` に保存し、ページ再読み込み後も設定を維持するよう変更。

## [1.11.10] - 2026-02-08
### Changed
- ダッシュボードの検出キャッシュ監視間隔（`DETECTION_MONITOR_INTERVAL`）のデフォルトを `0.5s` から `2.0s` に変更。
- ダッシュボードの検出一覧ポーリング基準（`detectionPollBaseDelay`）を `3s` から `5s` に変更。

## [1.11.9] - 2026-02-08
### Fixed
- iPad Safari でダッシュボード再読み込み時に表示が途中で止まるように見える問題を改善。
- 初期描画時のMJPEG同時接続を避けるため、ストリーム接続をページ初期化後の段階的開始へ変更。

## [1.11.8] - 2026-02-08
### Changed
- ダッシュボードに検出情報キャッシュ監視スレッドを追加し、`detections.jsonl` とラベルの差分監視を常駐化。
- `GET /detections` と `GET /detections_mtime` をキャッシュ参照に変更し、リクエストごとのファイル全走査を削減。
- ダッシュボード起動・終了時に検出監視スレッドを開始/停止する制御を追加。

## [1.11.7] - 2026-02-08
### Fixed
- ダッシュボードの「スナップショット保存」でストリーム表示や他API取得に影響が出る問題を修正。
- スナップショット保存処理をブラウザダウンロード方式へ変更し、連続取得時の失敗を軽減。
- ストリーム再接続の保険処理を対象カメラ限定に変更し、`/detections_mtime` 取得失敗（`Load failed`）を抑制。

## [1.11.6] - 2026-02-08
### Fixed
- ダッシュボードのライブプレビューが一度失敗すると復帰しない問題を修正し、ストリーム画像の自動再接続（指数バックオフ）を追加。
- `camera_stream` プロキシのタイムアウトを調整し、MJPEG中継時の耐性を改善。
- クエリ付きパス（例: `/camera_stream/0?t=...`）でカメラインデックス解析に失敗しないよう修正。

## [1.11.5] - 2026-02-08
### Changed
- ダッシュボードの検出時間帯計算で、ブラウザ位置情報の取得を廃止し、サーバー設定（`LATITUDE` / `LONGITUDE`）を常時使用するよう変更。

### Changed
- README の検出時間帯説明を、ブラウザ位置情報ではなくサーバー設定座標を使用する内容へ更新。

## [1.11.4] - 2026-02-08
### Fixed
- ダッシュボード「最近の検出」の分類ラジオボタン文言を、`流星` / `それ以外` に変更し、判定意図が直感的に分かるよう改善。

## [1.11.3] - 2026-02-08
### Changed
- README 冒頭に、ATOM Cam 2（水平画角120度）前提での流星検出しきい値の直感的な換算目安（km / km/s）を追加。
- `documents/CONFIGURATION_GUIDE.md` に、`min_length=20px` / `min_speed=50px/s` を距離別（100/200/300km）で読み替える表を追加。

## [1.11.2] - 2026-02-08
### Changed
- ダッシュボード「最近の検出」の認識分類UIをプルダウンからラジオボタンへ変更し、`検出` / `後検出` の2択に統一。
- ラベルAPIの許可値を `detected` / `post_detected` のみへ整理し、既存の旧ラベル値は表示時に `detected` へ正規化。

## [1.11.1] - 2026-02-07
### Changed
- ダッシュボード「最近の検出」の操作行を2段構成（表示系 / 管理系）に整理し、誤タップしづらいレイアウトへ調整。
- `VIDEO` / `合成` / `元画像` / ラベル選択 / `削除` のタップ領域を拡張し、押しやすさを改善。

## [1.11.0] - 2026-02-07
### Added
- ダッシュボードでストリーム停止を検知した際に、対象カメラへ自動で再起動要求（`POST /camera_restart/{index}`）を送る自動復旧処理を追加。
- 自動再起動後も復旧しない場合に「カメラの電源が入っていないかハングアップしています」とダイアログ表示する通知を追加。
- ダッシュボードHTML生成テスト `tests/test_dashboard_templates.py` を追加。

## [1.10.0] - 2026-02-07
### Added
- ダッシュボードの「最近の検出」にラベル分類機能を追加（`未分類` / `誤検出` / `要確認` / `真検出`）。
- ラベル更新API `POST /detection_label` を追加。
- ルートテストにラベルAPIおよび検出一覧へのラベル反映テストを追加。

### Changed
- 検出一覧API `GET /detections` が各検出に `label` を含むよう変更。
- 更新検知API `GET /detections_mtime` がラベルファイル更新も監視するよう変更。
- 検出削除時に対応ラベルを同時に削除するよう変更。

## [1.9.0] - 2026-02-07
### Added
- `meteor_detector_rtsp_web.py` の `/stats` に `runtime_fps`（実効FPS）を追加。
- ダッシュボードのカメラ情報に FPS 表示を追加（`runtime_fps` 優先、未計測時は `source_fps`）。
- `tests/test_meteor_detector_realtime.py` を追加（FPS正規化/推定のテスト）。

### Changed
- クリップ保存FPSを固定値ではなく、フレーム時刻差から推定した実効FPSに変更。
- Facebook正規化時の30fps固定を廃止し、入力クリップFPSに追従するよう変更。

### Changed
- API/アーキテクチャ資料の `/stats` 仕様を `runtime_fps` / `settings.source_fps` に対応。

## [1.8.0] - 2026-02-07
### Added
- ダッシュボードにカメラ単位の「再起動」ボタンを追加（`POST /camera_restart/{index}`）。
- ダッシュボードにカメラ単位の「スナップショット保存」ボタンを追加（`GET /camera_snapshot/{index}`）。
- カメラAPIに `GET /snapshot`（現在フレームJPEG取得）と `POST /restart`（再起動要求）を追加。

### Changed
- ダッシュボードHTTPサーバーに `do_POST` を追加し、カメラ操作系API（マスク更新/再起動）を正式サポート。

### Changed
- API/アーキテクチャ/運用/READMEを新エンドポイントとUI操作に合わせて改版。

## [1.7.0] - 2026-02-06
### Added
- Facebook向けにH.264 MP4へ正規化するオプションを `meteor_detector_rtsp_web.py` に追加（`--fb-normalize` / `--fb-delete-mov`）。
- `convert_detections_mp4_to_mov.py` をFacebook互換MP4出力に対応（H.264 baseline, 30fps, faststart）。

## [1.6.0] - 2026-02-05

### Added
- `meteor_detector.py` に `--realtime` を追加し、Web版と同じ検出ロジックでファイル再検出が可能に

### Changed
- クリップ動画の拡張子を `.mov` に変更（H.264互換を優先）
- ダッシュボードの稼働時間表示をサーバ起動時刻基準に変更
- ダッシュボードの動画配信を `.mov` / `.mp4` 両対応に拡張

## [1.5.0] - 2026-02-05

### Added
- 検出共通ユーティリティ（`meteor_detector_common.py`）を追加してRTSP実装を共通化
- 基本ユニットテストを追加

### Changed
- RTSP検出のバッファを検出前後1秒 + 最大検出時間に合わせて自動調整
- 追跡時の輝度閾値を感度プリセットに連動
- 天文薄暮期間の判定をキャッシュし、再計算頻度を抑制

### Removed
- 未使用のフレームバッファを削除

## [1.4.0] - 2026-02-05

### Added
- Webプレビュー（単体カメラ）にマスク表示/更新ボタンとオーバーレイ表示を追加
- Webプレビュー（単体カメラ）にストリーム/検出/マスク状態のステータス表示を追加

## [1.3.0] - 2026-02-04

### Added
- ダッシュボードに動画モーダル表示を追加（MP4の範囲リクエスト対応、画像/動画切り替え）
- 流星検出に追跡モードを追加（低い閾値を使用、`detect_bright_objects` に `tracking_mode` を追加）
- `dashboard_templates.py` を追加（カメラグリッドや統計情報のHTMLテンプレート）
- `mask_none.jpg` を追加

### Changed
- 流星切り出しマージンを `margin_before` / `margin_after` に分割し処理範囲を最適化
- RTSP検出のマージン制御を調整し、`max_gap_time` のデフォルトを `1.0s` に延長、イベント開始時刻を修正
- 天文薄暮期間の検出制限をデフォルト有効化（`ENABLE_TIME_WINDOW=true`）し `docker-compose.yml` と関連スクリプトへ反映
- `docker-compose.yml` のボリュームを書き込み可能に変更（read-only削除）、`generate_compose.py` も更新
- `.gitignore` にカメラ画像とマスクファイルを追加（`/camera*.jpg`、`/masks/camera*_mask.png`）
- ダッシュボードのレイアウト/スタイルを調整（アイテム表示サイズ、動画リンク統合）

### Fixed
- `generate_compose.py` の引数伝播を `$@` で修正
- `cv2.VideoWriter` の初期化で複数のFourCCを試行し、失敗時に警告を出力

### Changed
- README にデプロイ手順を追加（サーバー展開、ファイアウォール、自動起動、リバースプロキシ、移行手順）

## [1.2.0] - 2026-02-03

### Added
- streamersの各行に`RTSP URL | 昼間画像パス`を指定し、マスクを自動生成してコンテナに同梱する機能
- 事前生成マスクを優先適用する`MASK_IMAGE`と、マスク永続化（`/output/masks/<camera>_mask.png`）
- ダッシュボードにマスク更新ボタンを追加（現在フレームからマスク再生成）
- カメラAPIに`POST /update_mask`を追加
- ダッシュボードに検出処理中インディケータを追加（赤点滅：検出処理中、グレー：停止中）
- `meteor_detector_rtsp_web.py`の`/stats` APIに`is_detecting`フィールドを追加

### Changed
- 検出ロジックに除外マスク適用を追加（差分画像でマスク領域を除外）
- マスク生成アルゴリズムを改良（空の最下端より下を除外）
- `generate_compose.py`がマスク自動生成・同梱を行うよう拡張
- ダッシュボードのカメラカード右上に2つのインディケータを配置（ストリーム接続状態と検出処理状態）

### Changed
- マスク機能とstreamersの拡張形式、API/設定/運用手順を追加

## [1.1.0] - 2026-02-02

### Added
- 天文薄暮期間の検出制限機能（緯度・経度・タイムゾーンを考慮した検出期間の設定）
- 実行オプションおよび環境変数による検出期間の制御機能

### Changed
- 著作権表記を「MIT License」に統一
- `.gitignore` にユーザー固有設定（`streamers`）を追加
- サンプルストリーマー設定ファイル（`streamers.sample`）を作成

### Changed
- READMEの改善（`meteor-docker.sh`の安全性に関する詳細を追記）
- `cleanup`コマンドの動作説明を改善

## [1.0.0] - 2026-02-01

### Added
- RTSPストリームから流星をリアルタイム検出する `meteor_detector_rtsp.py`
- MP4動画から流星を検出する `meteor_detector.py`
- 全カメラのプレビューを1ページで表示するダッシュボード機能
- Webプレビュー機能（カメラごとのストリーム表示）
- Docker対応（複数カメラの自動構成）
- `generate_compose.py` によるdocker-compose.yml自動生成機能
- `meteor-docker.sh` による簡単起動スクリプト
- `--extract-clips` / `--no-clips` オプションでクリップ保存の制御機能
- ダッシュボードにカメラ設定情報（感度・解像度スケール・クリップ設定）の表示
- タイムゾーン設定（Asia/Tokyo）
- 著作権情報とライセンス（MIT License）の明記
- プロジェクトドキュメント（README.md）
- ダッシュボードスクリーンショット画像

### Changed
- `.gitignore` の設定を最適化（.claude、.ideaディレクトリを除外）

### Removed
- 未使用の constellation_drawer.py と constellation_drawer_astrometry.py を削除

[Unreleased]: https://github.com/Masakai/meteo/compare/v3.3.0...HEAD
[3.3.0]: https://github.com/Masakai/meteo/compare/v3.2.5...v3.3.0
[3.2.5]: https://github.com/Masakai/meteo/compare/v3.2.4...v3.2.5
[3.2.4]: https://github.com/Masakai/meteo/compare/v3.2.3...v3.2.4
[3.2.3]: https://github.com/Masakai/meteo/compare/v3.2.2...v3.2.3
[3.2.2]: https://github.com/Masakai/meteo/compare/v3.2.1...v3.2.2
[3.2.1]: https://github.com/Masakai/meteo/compare/v3.2.0...v3.2.1
[3.2.0]: https://github.com/Masakai/meteo/compare/v3.1.1...v3.2.0
[3.1.1]: https://github.com/Masakai/meteo/compare/v3.1.0...v3.1.1
[3.1.0]: https://github.com/Masakai/meteo/compare/v3.0.0...v3.1.0
[3.0.0]: https://github.com/Masakai/meteo/compare/v2.0.0...v3.0.0
[2.0.0]: https://github.com/Masakai/meteo/compare/v1.24.1...v2.0.0
[1.24.1]: https://github.com/Masakai/meteo/compare/v1.24.0...v1.24.1
[1.24.0]: https://github.com/Masakai/meteo/compare/v1.23.1...v1.24.0
[1.23.1]: https://github.com/Masakai/meteo/compare/v1.23.0...v1.23.1
[1.23.0]: https://github.com/Masakai/meteo/compare/v1.22.0...v1.23.0
[1.22.0]: https://github.com/Masakai/meteo/compare/v1.20.4...v1.22.0
[1.20.4]: https://github.com/Masakai/meteo/compare/v1.20.3...v1.20.4
[1.20.3]: https://github.com/Masakai/meteo/compare/v1.20.2...v1.20.3
[1.20.2]: https://github.com/Masakai/meteo/compare/v1.20.1...v1.20.2
[1.20.1]: https://github.com/Masakai/meteo/compare/v1.20.0...v1.20.1
[1.20.0]: https://github.com/Masakai/meteo/compare/v1.19.0...v1.20.0
[1.19.0]: https://github.com/Masakai/meteo/compare/v1.18.0...v1.19.0
[1.18.0]: https://github.com/Masakai/meteo/compare/v1.17.0...v1.18.0
[1.17.0]: https://github.com/Masakai/meteo/compare/v1.16.0...v1.17.0
[1.16.0]: https://github.com/Masakai/meteo/compare/v1.15.0...v1.16.0
[1.15.0]: https://github.com/Masakai/meteo/compare/v1.14.0...v1.15.0
[1.14.0]: https://github.com/Masakai/meteo/compare/v1.13.0...v1.14.0
[1.13.0]: https://github.com/Masakai/meteo/compare/v1.12.0...v1.13.0
[1.12.0]: https://github.com/Masakai/meteo/compare/v1.11.18...v1.12.0
[1.11.18]: https://github.com/Masakai/meteo/compare/v1.11.17...v1.11.18
[1.11.17]: https://github.com/Masakai/meteo/compare/v1.11.16...v1.11.17
[1.11.16]: https://github.com/Masakai/meteo/compare/v1.11.15...v1.11.16
[1.11.15]: https://github.com/Masakai/meteo/compare/v1.11.14...v1.11.15
[1.11.14]: https://github.com/Masakai/meteo/compare/v1.11.13...v1.11.14
[1.11.13]: https://github.com/Masakai/meteo/compare/v1.11.12...v1.11.13
[1.11.12]: https://github.com/Masakai/meteo/compare/v1.11.11...v1.11.12
[1.11.11]: https://github.com/Masakai/meteo/compare/v1.11.10...v1.11.11
[1.11.10]: https://github.com/Masakai/meteo/compare/v1.11.9...v1.11.10
[1.11.9]: https://github.com/Masakai/meteo/compare/v1.11.8...v1.11.9
[1.11.8]: https://github.com/Masakai/meteo/compare/v1.11.7...v1.11.8
[1.11.7]: https://github.com/Masakai/meteo/compare/v1.11.6...v1.11.7
[1.11.6]: https://github.com/Masakai/meteo/compare/v1.11.5...v1.11.6
[1.11.5]: https://github.com/Masakai/meteo/compare/v1.11.4...v1.11.5
[1.11.4]: https://github.com/Masakai/meteo/compare/v1.11.3...v1.11.4
[1.11.3]: https://github.com/Masakai/meteo/compare/v1.11.2...v1.11.3
[1.11.2]: https://github.com/Masakai/meteo/compare/v1.11.1...v1.11.2
[1.11.1]: https://github.com/Masakai/meteo/compare/v1.11.0...v1.11.1
[1.11.0]: https://github.com/Masakai/meteo/compare/v1.10.0...v1.11.0
[1.10.0]: https://github.com/Masakai/meteo/compare/v1.9.0...v1.10.0
[1.9.0]: https://github.com/Masakai/meteo/compare/v1.8.0...v1.9.0
[1.8.0]: https://github.com/Masakai/meteo/compare/v1.7.0...v1.8.0
[1.7.0]: https://github.com/Masakai/meteo/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/Masakai/meteo/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/Masakai/meteo/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/Masakai/meteo/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/Masakai/meteo/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Masakai/meteo/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/Masakai/meteo/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Masakai/meteo/releases/tag/v1.0.0

## Project Information

**Copyright**: © 2026 Masanori Sakai
**License**: MIT License
**Company**: 株式会社リバーランズ・コンサルティング
