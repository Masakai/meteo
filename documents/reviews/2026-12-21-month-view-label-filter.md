# レビュー報告書: 検出一覧の日／月切替とラベル絞り込み（v3.23.0 予定）

- 作成日: 2026-12-21
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要望「検出画面の日付設定で月を指定して表示。ラベルで選択できる機能も追加」（月指定は日/月の切替ボタン、ラベルは表示の絞り込みと選択の両方）
- 関連実装仕様書: なし
- 関連設計書: なし
- 関連Issue / PR: なし
- レビュー回数: 第1回

## レビュー対象

未コミットの変更（`git diff -- dashboard_templates.py tests/test_dashboard_templates.py documents/OPERATIONS_GUIDE.md`、ベースは 8156abd）

- `dashboard_templates.py`（+79/-11）: `#detection-unit-switch`、`#detection-label-filter`、`.calendar-month.selected`、`matchesLabelFilter`、`dateLabel` の月対応、`syncSelectedDetectionDate`／`syncSelectedDateToCalendarRange` の月対応、切替ボタンのハンドラ
- `tests/test_dashboard_templates.py`（+21）: `test_render_dashboard_month_view_and_label_filter`
- `documents/OPERATIONS_GUIDE.md`（+7）: 「検出一覧の表示単位とラベルの絞り込み（v3.23.0+）」

ステージ済みの `documents/IP_CHANGE_GUIDE.md`・`documents/index.md` は対象外。

## 検証方法

- `render_dashboard_html` の出力を Playwright（グローバル導入版、Chromium）で開き、`page.route` で `/detections` 等を差し替えて操作を実測した。`/detection_label` の差し替えは送られたラベルをデータに反映する。`/detections_mtime` は一定値を返す（根拠は次項）。
- ラベルの書き込みで `detections.db` の mtime が変わるかを実測: 一時 DB に `detection_store.init_db` → 1行挿入・commit → 1.2 秒待って `detection_store.set_label` → 本体ファイルの `st_mtime` は**変わらず**、`-wal` は 107,152 バイト。`detection_store._get_conn` はスレッドごとの接続を開いたまま使い回すので、接続を閉じたときのチェックポイントも起きない。つまり、ラベルを付けても `/detections_mtime` は変わらず、一覧の取り直しは起きない。
- 変更前（HEAD の `dashboard_templates.py` を scratchpad に取り出して描画）と変更後の両方で、指摘2の経路を同じ手順で試した。
- `tests/test_dashboard_templates.py` を .venv で実行: 20 passed。

## 合格項目

- 日／月切替・ラベル切替・期間切替・年指定・カレンダーの日付クリックのハンドラは、どれも最後に `renderSelectedDetections` を呼ぶ。そこで選択を表示中のキー（`shownKeys`）に絞るので、切り替えの前に選んでいた別の月・別のラベルの検出は選択から外れる。ただし例外が2つある。画面に出ているが絞り込み条件から外れた検出（指摘1）と、ラベル更新の応答が切り替えの後に届く場合（指摘2）。
- 月表示での `selectedDetectionDate`（`YYYY-MM`）は、`d.time.startsWith`、`isDateInVisibleCalendar`（`slice(0, 7)` で比較）、`syncSelectedDetectionDate`（`startsWith` に変更）のいずれでも正しく扱われる。日表示の値（10文字）が `.calendar-month.selected` に一致することはない。
- 期間「過去1年」＋月表示で、ポーリングの再描画後も選択した月が維持され、選択中の月だけが強調されることを実測で確認（`.calendar-month.selected` が1件）。
- 印付き一覧モードとの組み合わせ: 日／月切替・ラベル切替は `exitSuspectMode` で選択を空にしてから描画する。印付き一覧では絞り込みを使わない（`suspectMode ? ... : (... && matchesLabelFilter(d))`）。
- `matchesLabelFilter` は人のラベル（`labeled`）で判定しており、v3.22.2 の「未ラベルは未確定」の扱いと一致する。「すべて」以外で手動録画を除外する。
- 要求外の変更は含まれていない。変更禁止ファイル（検出コア3ファイル）は未変更。

## 指摘事項

### 1. [重大度: 高] dashboard_templates.py:3420-3428（updateDetectionLabel の通常表示側）と selectAll（3313-3327）

絞り込み中の一覧でラベルを付け替えると、条件から外れた検出が画面に残る。その状態で「全選択 / 全解除」を押すと、その検出も選択に入って削除される。

実測手順（Playwright）: 「月」＋「それ以外」で 2026年12月の3件（a1, a2, a3）を表示 → a2 を「流星」に付け替え（チェックが外れる）→ 8秒待つ（この間 `/detections` の取り直しは 0 回）→「全選択 / 全解除」→ ボタンは「選択した 3 件を削除」、確認ダイアログも「選択した 3 件を削除しますか?」→ 承認すると `DELETE /detection/camera1/a1`・`a2`・`a3` が送られた。流星に直した a2 が消える。

「未ラベル」で「流星」を付けた検出でも同じ経路になる。

この変更で重大度が上がる理由:
- OPERATIONS_GUIDE は「月」＋「それ以外」＋全選択でその月の「それ以外」をまとめて消せる、と案内している。一覧の見出しも「2026年12月 の検出（それ以外）」になり、利用者は全選択の対象が全部「それ以外」だと受け取る。月表示は件数が多く、付け替えた1件に気づきにくい。確認ダイアログには件数しか出ない。
- 検証方法に書いたとおり、ラベルの書き込みでは `detections.db` の mtime が変わらないので、ラベルの付け替えだけでは一覧は取り直されない。取り直すのは、新しい検出の書き込みなどで mtime が変わったとき（WAL のチェックポイントで本体が書かれたときを含む）、検査・AI判定の完了時、ページの再読み込み。それまで付け替えた検出は一覧に残る。また `pollDetections` は、検出時間帯の設定が有効で時間帯の外にいる間（昼間など）は mtime を取りに行かず、60 秒ごとに次のポーリングを予約するだけ（`dashboard_templates.py:3990`）。OPERATIONS_GUIDE の「次に一覧を取り直したときに消え、チェックも外れます」は、取り直しがいつ起きるかを書いていない。
- 削除は取り消せない。流星を検出するシステムで、人が流星と判断した検出が消える。

「すべて」の日表示で流星に付け替えた検出が全選択に入るのは変更前からの挙動で、この変更が持ち込んだものではない。ただ、「すべて」なら見出しは絞り込みを約束していない。

是正の方向（参考）: 通常表示でも、絞り込み中（`detectionLabelFilter !== 'all'`）にラベルを付けたら印付き一覧と同じく `renderSelectedDetections()` で描き直して、条件から外れた検出を一覧と選択から外す。または `selectAll`／`deleteSelected` で `matchesLabelFilter` に合う検出だけを対象にする。是正の際は、この経路を確かめるテスト（少なくとも該当コードがあるかのアサーション）も足すこと。

### 2. [重大度: 中] dashboard_templates.py:3420-3428（updateDetectionLabel の応答処理）と deleteSelected（3330-3372）

ラベル更新の応答が返る前に一覧を切り替えると、画面にない検出が選択に入る。通常表示の `deleteSelected` は Set をそのまま送るので、その検出も削除される。

実測（`/detection_label` の応答を2秒遅らせる）: 「月」＋「すべて」で未ラベルの u1 に「それ以外」を押す → 応答前に「流星」の絞り込みへ切り替える（一覧は m1 だけ）→ 応答後、画面のチェックは 0 個なのにボタンは「選択した 1 件を削除」→「全選択」で「2 件」→ 承認すると `DELETE /detection/camera1/u1` と `m1` が送られた。

原因: 応答の処理が、切り替えで DOM から外れた `itemEl` のチェックボックスを使って `toggleSelectItem(key, true)` を呼び、画面にないキーを Set に入れる。

この経路は変更前からある。HEAD の版で、日付のクリックで同じ手順を試しても同じ結果（`u1` と `m1` の DELETE）になった。今回の変更は、絞り込みと日／月の切り替えという、応答待ちの間に押せるボタンを増やしている。消えるのは利用者が「それ以外」を押した検出なので、指摘1ほど深刻ではない。それでも見えない検出が消え、ボタンの件数と画面のチェックの数がずれる。

是正の方向（参考）: 応答処理で `itemEl.isConnected` を確かめてから選択に入れる。または、印付き一覧と同じように、通常表示の `deleteSelected` でも画面でチェックの付いたキーに絞る。指摘1と同時に直せる。

### 3. [重大度: 低] dashboard_templates.py:4023-4040（日／月切替のハンドラ）

検出のない月を選んだまま「日」に戻すと、カレンダーの表示期間の外の日付が選ばれる。

実測: 「年指定」2025年 ＋「月」で検出のない 2025年7月を押す →「日」に戻す → 一覧の見出しが「2026年12月20日 の検出」になる。カレンダーは2025年のままで、選択中の日の強調は0件。

原因: その月に検出がないと、`syncSelectedDetectionDate` が全期間の最新日を選ぶ。切替のハンドラはその後に `syncSelectedDateToCalendarRange` を呼ばない（`applyDetectionData` は両方を順に呼ぶ）。`selectedDetectionDate` が空のまま（表示期間に検出がない）「日」→「月」と切り替えたときも、同じ理由で期間外の最新の月が選ばれる（コードから読める経路。こちらは実測していない）。

カレンダーと一覧が別の年を指したまま、全選択や削除ができてしまう。見出しには日付が出るので、重大度は低とした。

### 4. [重大度: 低] documents/OPERATIONS_GUIDE.md:122

「カレンダーの下の「日」「月」で」とある。実際のボタンの行（`dashboard_templates.py:701`）は期間ボタンの行の下、カレンダー（`#calendar-summary`・`#detection-calendar-grid`）の上にある。「期間ボタンの下」などに直す。

### 5. [重大度: 低] tests/test_dashboard_templates.py:241-259

テストは描画した HTML に文字列があるかだけを見ている（このプロジェクトでは容認済みの書き方）。それでも、`syncSelectedDetectionDate` の `startsWith` 化、日／月切替のハンドラ、`matchesLabelFilter` の手動録画除外を見ているアサーションはない。たとえば手動録画除外の行を消してもテストは通る。指摘1・2の是正と合わせて、少なくとも除外の行と是正の行を確かめるアサーションを足すことを勧める。

## セキュリティ検査結果

- XSS: 新しく HTML に入る値は、固定の文字列（`detectionLabelFilterNames`、ボタンの文言）と、数値から組み立てた日付（`data-date`、`monthKey`、`dateLabel` の結果）だけ。`detectionLabelFilter` はボタンの `data-filter`（固定値）から取り、表示には辞書で引いた固定の名前を使う。ユーザー入力が新しく HTML に入る箇所はない。既存の `cameraLabel` 等の未エスケープ箇所は変更前からのもので、対象外。
- パストラバーサル・コマンドインジェクション: サーバー側の変更はなく、該当なし。削除の URL 組み立て（`encodeURIComponent`）は変更なし。
- 認証情報の漏洩: 該当なし。

## ドキュメント整合性

- OPERATIONS_GUIDE の新節は、指摘1（全選択で条件外の検出も入る・取り直しがいつ起きるか）と指摘4（ボタンの位置）を除けば実装と一致する（未ラベル＝人のラベルなし、「すべて」以外で手動録画を出さない、月→日でその月の最新日）。
- API の追加・変更はなく、API_REFERENCE 本文の更新は要らない。参考までに、v3.22.2 の UI 変更（削除導線の一本化など）は OPERATIONS_GUIDE と API_REFERENCE の該当エンドポイントの説明（1250行）にだけ書かれていて、API_REFERENCE・CONFIGURATION_GUIDE のバージョン履歴の節に v3.22.2 の見出しはない（`grep -n "v3.22.2"` で確認）。今回もバージョン履歴の節に追記するかは、release-manager の判断に任せる。

## 総評

- 判定: **要修正**（指摘1が重大度「高」）
- 本機能は未リリースのため、リスク台帳への記録は不要。
- release-managerへの申し送り: 指摘1・2の是正と再レビュー（`2026-12-21-month-view-label-filter-2.md`）が済んでからリリースする。指摘2は v3.22.2 にもある経路なので、是正したら CHANGELOG に修正として書く。

## 是正処置記録（要修正の場合のみ）

| 指摘番号 | 指摘内容の要約 | 是正期限 | 是正担当 | 是正状況 |
|---------|-------------|---------|---------|---------|
| 1 | 絞り込み中にラベルを付け替えた検出が画面に残り、全選択で削除に入る（流星に直した検出が消える） | 2026-12-22 | developer | 未対応 |
| 2 | ラベル更新の応答前に一覧を切り替えると、画面にない検出が選択に入り削除される（変更前からの経路） | 2026-12-22 | developer | 未対応 |
| 3 | 検出のない月から「日」に戻すと表示期間外の日付が選ばれる | 2026-12-22 | developer | 未対応 |
| 4 | OPERATIONS_GUIDE のボタン位置の記述（「カレンダーの下」） | 2026-12-22 | developer | 未対応 |
| 5 | 手動録画除外・是正箇所のテストアサーション追加 | 2026-12-22 | developer | 未対応 |

> 是正完了後、developerは対応内容をチャットで報告し、reviewerが再レビューを実施して本ファイルを更新すること。
> 再レビュー時は同slugで新しいレビュー報告書を作成し（`-2`, `-3`）、「レビュー回数」を増やす。
