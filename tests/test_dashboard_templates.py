from dashboard_templates import render_dashboard_html, render_stats_html


def test_render_dashboard_uses_server_side_monitoring_ui():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
    )
    assert "document.addEventListener('visibilitychange', syncDashboardVisibilityState);" in html
    assert "バックグラウンド一時停止" in html
    assert "function evaluateAutoRecovery" not in html
    assert "triggerStreamToggleRecovery" not in html
    assert "console.warn('[auto-recovery]'" not in html


def test_render_dashboard_includes_stream_toggle_controls():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
        page_mode="cameras",
    )
    assert "常時表示" in html
    assert "toggleStreamEnabled(0, this.checked)" in html


def test_render_dashboard_includes_settings_link():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
    )
    assert 'href="/settings"' in html


def test_render_dashboard_includes_global_detection_controls():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
    )
    assert "setGlobalDetectionEnabled(false)" in html
    assert "setGlobalDetectionEnabled(true)" in html
    assert 'id="global-detection-control-status"' in html


def test_render_dashboard_includes_camera_server_alive_indicator():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
        page_mode="cameras",
    )
    assert 'id="server-status0"' in html
    assert 'title="カメラサーバ生存"' in html


def test_render_dashboard_includes_indicator_help_messages():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
        page_mode="cameras",
    )
    assert "ストリーム接続状態（緑: 接続中 / 赤: 切断 / 灰: 常時表示オフ）" in html
    assert "カメラサーバ生存状態（緑: 応答あり / 赤: 応答なし / 灰: 判定保留）" in html
    assert "検出処理状態（赤点滅: 検出中 / 緑: 期間外 / 黄: 期間内だが停止疑い / 灰: 状態確認中）" in html
    assert "マスク適用状態（赤: マスク有効 / 灰: マスク無効）" in html


def test_render_dashboard_includes_detection_indicator_state_logic():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
        page_mode="cameras",
    )
    assert "function updateDetectionIndicator(i, data, statsFetchOk)" in html
    assert "検出処理状態（黄: 検出期間内だが停止疑い" in html
    assert "検出処理状態（緑: 検出期間外）" in html


def test_render_dashboard_includes_runtime_fps_warning_logic():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
        page_mode="cameras",
    )
    assert "sourceFps * 0.8" in html
    assert "80%未満" in html
    assert "param-fps-warning" in html


def test_render_dashboard_supports_webrtc_camera_embed():
    html = render_dashboard_html(
        cameras=[
            {
                "name": "cam1",
                "url": "http://localhost:8081",
                "stream_url": "http://localhost:1984/stream.html?src=camera1&mode=webrtc&mode=mse",
                "stream_kind": "webrtc",
            }
        ],
        version="0.0.0",
        server_start_time=0.0,
        page_mode="cameras",
    )
    assert 'id="stream-frame0"' in html
    assert "function isWebRTCStream(i)" in html
    assert "function bindStreamEventHandlers(i)" in html
    assert "stream.html?src=camera1&mode=webrtc&mode=mse" in html


def test_render_dashboard_defaults_camera_stream_kind_to_webrtc():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
        page_mode="cameras",
    )
    assert "return String(cam.stream_kind || 'webrtc').toLowerCase();" in html


def test_render_dashboard_includes_recording_controls():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
        page_mode="cameras",
    )
    assert "録画予約" in html
    assert 'id="recording-panel0"' in html
    assert "function scheduleRecording(i)" in html
    assert "function stopRecording(i)" in html
    assert "camera_recording_schedule" in html


def test_render_dashboard_detection_view_supports_manual_recordings():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
    )
    assert "const isManualRecording = d.source_type === 'manual_recording';" in html
    assert "種別: 手動録画" in html
    assert "deleteManualRecording" in html
    assert "プレビュー" in html


def test_render_stats_html_default_active_button_is_7_days():
    html = render_stats_html("0.0.0")
    assert 'class="range-btn active" data-days="7"' in html


def test_render_stats_html_initial_current_days_is_7():
    html = render_stats_html("0.0.0")
    assert "let _currentDays = 7;" in html


def test_render_stats_html_initial_load_call_uses_7_days():
    html = render_stats_html("0.0.0")
    assert 'loadStats(7, document.querySelector(\'.range-btn[data-days="7"]\'))' in html


def test_render_stats_html_has_five_range_buttons():
    html = render_stats_html("0.0.0")
    assert "7夜" in html
    assert "30夜" in html
    assert "90夜" in html
    assert "180夜" in html
    assert "1年" in html


def test_render_dashboard_includes_inspection_ui():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
    )
    assert 'id="inspection-start-btn"' in html
    assert "onclick=\"startInspection()\"" in html
    assert "fetch('/inspection/start'" in html
    assert "fetch('/inspection/status'" in html
    assert "自動判定：流星でないかも" in html
    assert "検出時間帯のため停止中" not in html
    assert "function enterSuspectMode()" in html
    assert "function exitSuspectMode()" in html
    assert "通常表示に戻る" in html
    enter = html.split("function enterSuspectMode()", 1)[1].split("function exitSuspectMode()", 1)[0]
    exit_ = html.split("function exitSuspectMode()", 1)[1].split("function renderInspectionStatus", 1)[0]
    assert "selectedDetectionIds.clear()" in enter
    assert "selectedDetectionIds.clear()" in exit_
    assert "selectedDetectionIds.delete(`${camera}::${id}`)" in html
    assert "d.auto_suspect && !d.labeled" in html
    # 未ラベルはどちらのラジオも選ばない（未確定）
    assert "const radioLabel = d.labeled ? normalizedLabel : '';" in html
    # ラベルを付けた検出はバッジもAI判定の枠も出さない（描画時とラベル更新時）
    assert "const aiJudgeBox = d.ai_judge && !d.labeled ? renderAiJudgeBox(d.ai_judge) : '';" in html
    update = html.split("function updateDetectionLabel(", 1)[1].split("function renderSelectedDetections()", 1)[0]
    assert "querySelectorAll('.auto-suspect-badge, .ai-judge-box').forEach((el) => el.remove())" in update
    # 「それ以外」は選択に入れ、「流星」は外す
    assert "selectedDetectionIds.add(key);" in update
    assert "selectedDetectionIds.delete(key);" in update
    # 検査結果だけが変わった再取得でも一覧を描き直す（外すと完了後にバッジが出ない）
    assert "|${d.auto_suspect ? 1 : 0}|${d.labeled ? 1 : 0}`" in html
    render = html.split("function renderSelectedDetections()", 1)[1].split("function syncSelectedDetectionDate", 1)[0]
    assert "selectedDetectionIds = new Set([...selectedDetectionIds].filter((key) => shownKeys.has(key)))" in render
    delete = html.split("async function deleteSelected()", 1)[1].split("function setDetectionLabelSelection", 1)[0]
    assert ".detection-select-cb:checked" in delete
    assert "検査が途中で止まりました" in html


def test_render_dashboard_delete_only_by_selection():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
    )
    # 検出の削除は「選択した n 件を削除」だけで行う（検出ごとの削除・それ以外の一括削除は出さない）
    assert "function deleteDetection(" not in html
    assert "bulkDeleteNonMeteor" not in html
    assert "それ以外を一括削除" not in html
    assert 'onclick="deleteSelected()"' in html
    # 手動録画の削除ボタンは残す
    assert "deleteManualRecording(" in html


def test_render_dashboard_prunes_selection_to_visible_detections():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
    )
    render = html.split("function renderSelectedDetections()", 1)[1].split("function syncSelectedDetectionDate", 1)[0]
    # 通常表示でも印付き一覧でも、画面に出ていない検出を選択から外す
    assert "selectedDetectionIds = new Set([...selectedDetectionIds].filter((key) => shownKeys.has(key)))" in render


def test_render_dashboard_month_view_and_label_filter():
    html = render_dashboard_html(
        cameras=[{"name": "cam1", "url": "http://localhost:8081"}],
        version="0.0.0",
        server_start_time=0.0,
    )
    # 日／月の切替と、ラベルの絞り込み
    assert 'id="detection-unit-switch"' in html
    assert 'data-unit="month"' in html
    assert 'id="detection-label-filter"' in html
    for value in ("all", "detected", "post_detected", "unlabeled"):
        assert f'data-filter="{value}"' in html
    # 月表示では日付を押すとその月（YYYY-MM）を選ぶ
    assert "selectedDetectionDate = detectionViewUnit === 'month' ? dateStr.slice(0, 7) : dateStr;" in html
    # 一覧は日付（または月）とラベルの両方で絞る
    assert "d.time.startsWith(selectedDetectionDate) && matchesLabelFilter(d)" in html
    # 未ラベルは人のラベルが無いもの、流星・それ以外はラベル付きのものだけ
    assert "if (detectionLabelFilter === 'unlabeled') return !d.labeled;" in html
    assert "return d.labeled && d.label === detectionLabelFilter;" in html
    # 手動録画はラベルが無いので、「すべて」以外では出さない
    assert "if (d.source_type === 'manual_recording') return false;" in html
    # 日／月を切り替えたら、表示期間の中の日付・月に合わせる
    unit = html.split("#detection-unit-switch .range-btn').forEach((btn)", 1)[1].split("#detection-label-filter", 1)[0]
    assert "selectedDetectionDate = selectedDetectionDate.slice(0, 7);" in unit
    assert "syncSelectedDetectionDate();" in unit
    assert "syncSelectedDateToCalendarRange();" in unit
    update = html.split("function updateDetectionLabel(", 1)[1].split("function renderSelectedDetections()", 1)[0]
    # ラベルを付け替えて条件から外れた検出は、すぐ一覧から外す
    assert "const staysShown = !rec || matchesLabelFilter(rec);" in update
    assert "if (!staysShown) renderSelectedDetections();" in update
    # ラベルの自動選択は本人だけ（同時刻の組の相手を巻き込まない）、今の画面のチェックボックスで判断する
    label_select = update.split("if (suspectMode) {", 1)[1]
    assert "toggleSelectItem(key, true)" not in label_select
    assert "if (normalized === 'post_detected' && cbNow && staysShown) {" in label_select
    assert "cbNow.checked = true;" in label_select
    # 「流星」にした・一覧から外れる検出は、同時刻の組ごと選択から外す
    assert "toggleSelectItem(key, false);" in label_select
    assert "cbNow.checked = false;" in label_select
    # 削除は、どのモードでも画面でチェックの付いた検出だけ
    delete = html.split("async function deleteSelected()", 1)[1].split("function setDetectionLabelSelection", 1)[0]
    assert "if (suspectMode)" not in delete.split(".detection-select-cb:checked", 1)[0]
    assert "selectedDetectionIds = new Set([...selectedDetectionIds].filter((key) => checkedKeys.has(key)));" in delete
