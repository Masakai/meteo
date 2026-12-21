"""Unit tests for detection_store.py."""

import json
import sqlite3
from pathlib import Path

import pytest

import detection_store


@pytest.fixture()
def db(tmp_path):
    """Return a path string for a fresh, initialized SQLite DB."""
    db_path = str(tmp_path / "detections.db")
    detection_store.init_db(db_path)
    return db_path


@pytest.fixture(autouse=True)
def reset_thread_local():
    """Clear the thread-local connection cache between tests."""
    yield
    if hasattr(detection_store._local, "conn"):
        detection_store._local.conn.close()
        del detection_store._local.conn
    if hasattr(detection_store._local, "db_path"):
        del detection_store._local.db_path


def _make_normalize_fn():
    """Return a trivial normalize function that uses the raw record as-is."""
    def normalize(camera_name, cam_dir, raw):
        return {
            "id": raw["id"],
            "timestamp": raw.get("timestamp", "2024-01-01T00:00:00"),
            "confidence": raw.get("confidence"),
            "base_name": raw.get("base_name", ""),
            "clip_path": raw.get("clip_path", ""),
            "image_path": raw.get("image_path", ""),
            "composite_original_path": raw.get("composite_original_path", ""),
            "alternate_clip_paths": raw.get("alternate_clip_paths", []),
            "label": raw.get("label", ""),
        }
    return normalize


class TestInitDb:
    def test_creates_detections_table(self, tmp_path):
        db_path = str(tmp_path / "test.db")
        detection_store.init_db(db_path)
        conn = sqlite3.connect(db_path)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        conn.close()
        assert "detections" in tables

    def test_creates_jsonl_sync_state_table(self, tmp_path):
        db_path = str(tmp_path / "test.db")
        detection_store.init_db(db_path)
        conn = sqlite3.connect(db_path)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        conn.close()
        assert "jsonl_sync_state" in tables

    def test_creates_required_columns(self, tmp_path):
        db_path = str(tmp_path / "test.db")
        detection_store.init_db(db_path)
        conn = sqlite3.connect(db_path)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(detections)").fetchall()}
        conn.close()
        expected = {"id", "camera", "timestamp", "confidence", "base_name",
                    "clip_path", "image_path", "composite_original_path",
                    "alternate_clip_paths", "label", "deleted", "raw_json"}
        assert expected.issubset(cols)

    def test_idempotent(self, tmp_path):
        db_path = str(tmp_path / "test.db")
        detection_store.init_db(db_path)
        detection_store.init_db(db_path)  # should not raise


class TestSyncCameraFromJsonl:
    def _write_jsonl(self, path: Path, records: list) -> None:
        with open(path, "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")

    def _append_jsonl(self, path: Path, records: list) -> None:
        with open(path, "a", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")

    def test_initial_sync_inserts_records(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        self._write_jsonl(cam_dir / "detections.jsonl", [
            {"id": "a1", "timestamp": "2024-01-01T00:00:00"},
            {"id": "a2", "timestamp": "2024-01-01T00:01:00"},
        ])
        n = detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        assert n == 2
        rows = detection_store.query_detections(db, camera="cam1")
        assert len(rows) == 2

    def test_offset_advances_on_append(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        jsonl = cam_dir / "detections.jsonl"
        self._write_jsonl(jsonl, [{"id": "a1", "timestamp": "2024-01-01T00:00:00"}])
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        # Append new record
        self._append_jsonl(jsonl, [{"id": "a2", "timestamp": "2024-01-01T00:01:00"}])
        n = detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        assert n == 1
        rows = detection_store.query_detections(db, camera="cam1")
        assert len(rows) == 2

    def test_no_duplicate_on_repeated_sync(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        self._write_jsonl(cam_dir / "detections.jsonl", [
            {"id": "a1", "timestamp": "2024-01-01T00:00:00"},
        ])
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        n = detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        assert n == 0

    def test_file_shrink_triggers_full_reread(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        jsonl = cam_dir / "detections.jsonl"
        self._write_jsonl(jsonl, [
            {"id": "a1", "timestamp": "2024-01-01T00:00:00"},
            {"id": "a2", "timestamp": "2024-01-01T00:01:00"},
        ])
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        # Rewrite with only one (different) record — file is smaller
        self._write_jsonl(jsonl, [{"id": "a3", "timestamp": "2024-01-02T00:00:00"}])
        n = detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        assert n == 1
        ids = {r["id"] for r in detection_store.query_detections(db, camera="cam1")}
        assert "a3" in ids

    def test_skips_empty_lines(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        jsonl = cam_dir / "detections.jsonl"
        with open(jsonl, "w", encoding="utf-8") as f:
            f.write("\n")
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
            f.write("\n")
        n = detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        assert n == 1

    def test_skips_parse_error_lines(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        jsonl = cam_dir / "detections.jsonl"
        with open(jsonl, "w", encoding="utf-8") as f:
            f.write("not valid json\n")
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
        n = detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        assert n == 1

    def test_offset_advances_past_bad_lines(self, db, tmp_path):
        """After syncing bad lines, re-sync should not re-process them."""
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        jsonl = cam_dir / "detections.jsonl"
        with open(jsonl, "w", encoding="utf-8") as f:
            f.write("bad json\n")
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        # Append another record and verify only it is returned as new
        with open(jsonl, "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a2", "timestamp": "2024-01-01T00:01:00"}) + "\n")
        n = detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        assert n == 1


class TestSoftDelete:
    def test_soft_deleted_record_not_returned(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        jsonl = cam_dir / "detections.jsonl"
        with open(jsonl, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        detection_store.soft_delete(db, "a1")
        rows = detection_store.query_detections(db)
        assert all(r["id"] != "a1" for r in rows)

    def test_soft_deleted_record_returned_when_deleted_flag_true(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        jsonl = cam_dir / "detections.jsonl"
        with open(jsonl, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        detection_store.soft_delete(db, "a1")
        rows = detection_store.query_detections(db, deleted=True)
        assert any(r["id"] == "a1" for r in rows)


class TestCountAssetReferences:
    def _insert(self, db, detection_id, clip_path="", image_path="", composite_original_path="", alternate=None):
        conn = sqlite3.connect(db)
        alt_str = json.dumps(alternate or [])
        conn.execute(
            """
            INSERT INTO detections
                (id, camera, timestamp, clip_path, image_path, composite_original_path,
                 alternate_clip_paths, label, deleted, raw_json)
            VALUES (?,?,?,?,?,?,?,?,0,?)
            """,
            (detection_id, "cam1", "2024-01-01T00:00:00",
             clip_path, image_path, composite_original_path, alt_str, "", "{}"),
        )
        conn.commit()
        conn.close()

    def test_counts_clip_path_reference(self, db):
        self._insert(db, "a1", clip_path="cam1/clip.mp4")
        assert detection_store.count_asset_references(db, "cam1/clip.mp4") == 1

    def test_counts_image_path_reference(self, db):
        self._insert(db, "a1", image_path="cam1/img.jpg")
        assert detection_store.count_asset_references(db, "cam1/img.jpg") == 1

    def test_counts_composite_original_path_reference(self, db):
        self._insert(db, "a1", composite_original_path="cam1/comp.jpg")
        assert detection_store.count_asset_references(db, "cam1/comp.jpg") == 1

    def test_counts_alternate_clip_paths_reference(self, db):
        self._insert(db, "a1", alternate=["cam1/alt.mp4"])
        assert detection_store.count_asset_references(db, "cam1/alt.mp4") == 1

    def test_excludes_specified_id(self, db):
        self._insert(db, "a1", clip_path="cam1/clip.mp4")
        self._insert(db, "a2", clip_path="cam1/clip.mp4")
        assert detection_store.count_asset_references(db, "cam1/clip.mp4", exclude_id="a1") == 1

    def test_empty_path_returns_zero(self, db):
        assert detection_store.count_asset_references(db, "") == 0

    def test_no_reference_returns_zero(self, db):
        self._insert(db, "a1", clip_path="cam1/other.mp4")
        assert detection_store.count_asset_references(db, "cam1/clip.mp4") == 0

    def test_deleted_record_not_counted(self, db):
        self._insert(db, "a1", clip_path="cam1/clip.mp4")
        conn = sqlite3.connect(db)
        conn.execute("UPDATE detections SET deleted=1 WHERE id='a1'")
        conn.commit()
        conn.close()
        assert detection_store.count_asset_references(db, "cam1/clip.mp4") == 0

    def test_percent_in_path_does_not_wildcard_match(self, db):
        self._insert(db, "a1", alternate=["cam1/100%_clip.mp4"])
        # A path with a literal '%' should not match a different path
        assert detection_store.count_asset_references(db, "cam1/100%_clip.mp4") == 1
        assert detection_store.count_asset_references(db, "cam1/100x_clip.mp4") == 0

    def test_underscore_in_path_does_not_wildcard_match(self, db):
        self._insert(db, "a1", alternate=["cam1/clip_a.mp4"])
        # A literal '_' in the path should not match any single character
        assert detection_store.count_asset_references(db, "cam1/clip_a.mp4") == 1
        assert detection_store.count_asset_references(db, "cam1/clipXa.mp4") == 0


class TestResetSyncState:
    def test_resets_offset_and_mtime_to_zero(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        jsonl = cam_dir / "detections.jsonl"
        with open(jsonl, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        # Verify sync state was recorded (non-zero)
        conn = sqlite3.connect(db)
        row = conn.execute(
            "SELECT offset, mtime FROM jsonl_sync_state WHERE camera='cam1'"
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] > 0

        detection_store.reset_sync_state(db, "cam1")

        conn = sqlite3.connect(db)
        row = conn.execute(
            "SELECT offset, mtime FROM jsonl_sync_state WHERE camera='cam1'"
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == 0
        assert row[1] == 0.0

    def test_reset_for_nonexistent_camera_inserts_zero_row(self, db):
        detection_store.reset_sync_state(db, "cam_new")
        conn = sqlite3.connect(db)
        row = conn.execute(
            "SELECT offset, mtime FROM jsonl_sync_state WHERE camera='cam_new'"
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == 0
        assert row[1] == 0.0


class TestSetLabel:
    def test_label_update_reflected_in_query(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        with open(cam_dir / "detections.jsonl", "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        detection_store.set_label(db, "a1", "meteor")
        rows = detection_store.query_detections(db, camera="cam1")
        assert len(rows) == 1
        assert rows[0]["label"] == "meteor"

    def test_label_update_to_empty_string(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        with open(cam_dir / "detections.jsonl", "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        detection_store.set_label(db, "a1", "meteor")
        detection_store.set_label(db, "a1", "")
        rows = detection_store.query_detections(db, camera="cam1")
        assert rows[0]["label"] == ""


class TestGetDetectionById:
    def _insert_via_jsonl(self, db, tmp_path, records):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir(exist_ok=True)
        with open(cam_dir / "detections.jsonl", "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

    def test_returns_existing_detection(self, db, tmp_path):
        self._insert_via_jsonl(db, tmp_path, [{"id": "a1", "timestamp": "2024-01-01T00:00:00"}])
        result = detection_store.get_detection_by_id(db, "a1")
        assert result is not None
        assert result["id"] == "a1"

    def test_returns_none_for_nonexistent_id(self, db, tmp_path):
        self._insert_via_jsonl(db, tmp_path, [{"id": "a1", "timestamp": "2024-01-01T00:00:00"}])
        result = detection_store.get_detection_by_id(db, "nonexistent")
        assert result is None

    def test_returns_deleted_record(self, db, tmp_path):
        self._insert_via_jsonl(db, tmp_path, [{"id": "a1", "timestamp": "2024-01-01T00:00:00"}])
        detection_store.soft_delete(db, "a1")
        result = detection_store.get_detection_by_id(db, "a1")
        assert result is not None
        assert result["deleted"] == 1


class TestQueryDetectionsForStats:
    def _insert_direct(self, db, records):
        import sqlite3 as _sqlite3
        conn = _sqlite3.connect(db)
        for rec in records:
            conn.execute(
                "INSERT INTO detections (id, camera, timestamp, deleted, raw_json) VALUES (?,?,?,0,?)",
                (rec["id"], rec["camera"], rec["timestamp"], "{}"),
            )
        conn.commit()
        conn.close()

    def test_returns_only_id_camera_timestamp(self, db):
        self._insert_direct(db, [
            {"id": "a1", "camera": "cam1", "timestamp": "2024-01-01T01:00:00"},
        ])
        rows = detection_store.query_detections_for_stats(db, "2024-01-01T00:00:00", "2024-01-01T06:00:00")
        assert len(rows) == 1
        assert set(rows[0].keys()) == {"id", "camera", "timestamp"}

    def test_filters_by_timestamp_range(self, db):
        self._insert_direct(db, [
            {"id": "a1", "camera": "cam1", "timestamp": "2024-01-01T02:00:00"},
            {"id": "a2", "camera": "cam1", "timestamp": "2024-01-01T08:00:00"},
        ])
        rows = detection_store.query_detections_for_stats(db, "2024-01-01T00:00:00", "2024-01-01T06:00:00")
        assert len(rows) == 1
        assert rows[0]["id"] == "a1"

    def test_excludes_deleted(self, db):
        self._insert_direct(db, [
            {"id": "a1", "camera": "cam1", "timestamp": "2024-01-01T02:00:00"},
        ])
        import sqlite3 as _sqlite3
        conn = _sqlite3.connect(db)
        conn.execute("UPDATE detections SET deleted=1 WHERE id='a1'")
        conn.commit()
        conn.close()
        rows = detection_store.query_detections_for_stats(db, "2024-01-01T00:00:00", "2024-01-01T06:00:00")
        assert len(rows) == 0

    def test_returns_ascending_order(self, db):
        self._insert_direct(db, [
            {"id": "a2", "camera": "cam1", "timestamp": "2024-01-01T03:00:00"},
            {"id": "a1", "camera": "cam1", "timestamp": "2024-01-01T01:00:00"},
        ])
        rows = detection_store.query_detections_for_stats(db, "2024-01-01T00:00:00", "2024-01-01T06:00:00")
        assert [r["id"] for r in rows] == ["a1", "a2"]


class TestQueryDetectionsLimit:
    def test_limit_restricts_result_count(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        records = [
            {"id": f"a{i}", "timestamp": f"2024-01-01T00:{i:02d}:00"}
            for i in range(5)
        ]
        with open(cam_dir / "detections.jsonl", "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        rows = detection_store.query_detections(db, limit=3)
        assert len(rows) == 3

    def test_limit_none_returns_all(self, db, tmp_path):
        cam_dir = tmp_path / "cam1"
        cam_dir.mkdir()
        records = [
            {"id": f"a{i}", "timestamp": f"2024-01-01T00:{i:02d}:00"}
            for i in range(5)
        ]
        with open(cam_dir / "detections.jsonl", "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())

        rows = detection_store.query_detections(db, limit=None)
        assert len(rows) == 5


def _sync_records(db, tmp_path, records):
    cam_dir = tmp_path / "cam1"
    cam_dir.mkdir(exist_ok=True)
    with open(cam_dir / "detections.jsonl", "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")
    detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
    return cam_dir


class TestInspections:
    def test_init_db_adds_table_to_old_schema(self, tmp_path):
        db_path = str(tmp_path / "old.db")
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE detections (id TEXT PRIMARY KEY, camera TEXT NOT NULL, timestamp TEXT NOT NULL,"
                     " confidence REAL, base_name TEXT, clip_path TEXT DEFAULT '', image_path TEXT DEFAULT '',"
                     " composite_original_path TEXT DEFAULT '', alternate_clip_paths TEXT DEFAULT '',"
                     " label TEXT DEFAULT '', deleted INTEGER DEFAULT 0, raw_json TEXT NOT NULL)")
        conn.execute("INSERT INTO detections (id, camera, timestamp, raw_json) VALUES ('x', 'cam1', 't', '{}')")
        conn.commit()
        conn.close()

        detection_store.init_db(db_path)
        detection_store.init_db(db_path)

        conn = sqlite3.connect(db_path)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        count = conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
        conn.close()
        assert "detection_inspections" in tables
        assert count == 1

    def test_list_uninspected_filters_and_orders(self, db, tmp_path):
        _sync_records(db, tmp_path, [
            {"id": "old", "timestamp": "2024-01-01T00:00:00", "clip_path": "cam1/old.mp4"},
            {"id": "new", "timestamp": "2024-01-03T00:00:00"},
            {"id": "meteor", "timestamp": "2024-01-02T00:00:00", "label": "detected"},
            {"id": "other", "timestamp": "2024-01-02T00:00:00", "label": "post_detected"},
            {"id": "deleted", "timestamp": "2024-01-02T00:00:00"},
            {"id": "done", "timestamp": "2024-01-02T00:00:00"},
            {"id": "nulllabel", "timestamp": "2024-01-02T00:00:00"},
        ])
        detection_store.soft_delete(db, "deleted")
        detection_store.save_inspection(db, "done", "ok", 0.9, 0, "", "v")
        conn = sqlite3.connect(db)
        conn.execute("UPDATE detections SET label = NULL WHERE id = 'nulllabel'")
        conn.commit()
        conn.close()

        rows = detection_store.list_uninspected(db)
        assert [r["id"] for r in rows] == ["new", "nulllabel", "old"]
        assert rows[2]["clip_path"] == "cam1/old.mp4"
        assert json.loads(rows[2]["raw_json"])["id"] == "old"
        assert detection_store.count_uninspected(db) == 3

    def test_save_inspection_does_not_overwrite(self, db):
        detection_store.save_inspection(db, "a1", "ok", 0.2, 1, "", "seg_clean_v1")
        detection_store.save_inspection(db, "a1", "error", None, 0, "boom", "seg_clean_v1")
        conn = sqlite3.connect(db)
        row = conn.execute("SELECT status, coverage, suspect, algo_version, inspected_at"
                           " FROM detection_inspections WHERE detection_id='a1'").fetchone()
        conn.close()
        assert row[:4] == ("ok", 0.2, 1, "seg_clean_v1")
        assert row[4]

    def test_save_inspection_does_not_touch_label(self, db, tmp_path):
        _sync_records(db, tmp_path, [{"id": "a1", "timestamp": "2024-01-01T00:00:00"}])
        detection_store.save_inspection(db, "a1", "ok", 0.1, 1, "", "v")
        assert detection_store.get_detection_by_id(db, "a1")["label"] == ""

    def test_get_inspection_flags_uses_coverage_and_threshold(self, db):
        # suspect 列ではなく coverage < しきい値 で決まる。NULL（判定不能・エラー）は含めない
        detection_store.save_inspection(db, "s", "ok", 0.1, 1, "", "v")
        detection_store.save_inspection(db, "n", "ok", 0.9, 0, "", "v")
        detection_store.save_inspection(db, "m", "ok", 0.5, 0, "", "v")
        detection_store.save_inspection(db, "e", "error", None, 0, "x", "v")
        detection_store.save_inspection(db, "k", "skipped", None, 0, "no_points", "v")
        assert detection_store.get_inspection_flags(db, 0.5) == {"s"}
        assert detection_store.get_inspection_flags(db, 0.05) == set()
        assert detection_store.get_inspection_flags(db, 0.6) == {"s", "m"}
        assert detection_store.get_inspection_flags(db, 1.0) == {"s", "m", "n"}

    def test_count_inspection_flags(self, db, tmp_path):
        _sync_records(db, tmp_path, [
            {"id": "a", "timestamp": "2024-01-01T00:00:00"},
            {"id": "labeled", "timestamp": "2024-01-01T00:00:00", "label": "detected"},
            {"id": "deleted", "timestamp": "2024-01-01T00:00:00"},
            {"id": "high", "timestamp": "2024-01-01T00:00:00"},
            {"id": "err", "timestamp": "2024-01-01T00:00:00"},
        ])
        detection_store.soft_delete(db, "deleted")
        for det_id in ("a", "labeled", "deleted"):
            detection_store.save_inspection(db, det_id, "ok", 0.2, 1, "", "v")
        detection_store.save_inspection(db, "high", "ok", 0.8, 0, "", "v")
        detection_store.save_inspection(db, "err", "error", None, 0, "x", "v")
        assert detection_store.count_inspection_flags(db, 0.5) == {"unlabeled": 1, "all": 3}
        assert detection_store.count_inspection_flags(db, 0.9) == {"unlabeled": 2, "all": 4}
        assert detection_store.count_inspection_flags(db, 0.1) == {"unlabeled": 0, "all": 0}

    def test_results_survive_jsonl_resync(self, db, tmp_path):
        cam_dir = _sync_records(db, tmp_path, [
            {"id": "a1", "timestamp": "2024-01-01T00:00:00"},
            {"id": "a2", "timestamp": "2024-01-02T00:00:00"},
        ])
        detection_store.save_inspection(db, "a1", "ok", 0.1, 1, "", "v")
        with open(cam_dir / "detections.jsonl", "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a1", "timestamp": "2024-01-01T00:00:00"}) + "\n")
        detection_store.reset_sync_state(db, "cam1")
        detection_store.sync_camera_from_jsonl("cam1", cam_dir, db, _make_normalize_fn())
        assert detection_store.get_inspection_flags(db, 0.5) == {"a1"}
        assert detection_store.get_detection_by_id(db, "a1") is not None


def _ai_row(det_id, run_id="2024-02-01T00:00:00", status="ok", input_tokens=1000, output_tokens=100, cost=0.001,
            judged_at="2024-02-01T00:00:05"):
    return {
        "detection_id": det_id, "run_id": run_id, "status": status,
        "label": "meteor" if status == "ok" else None, "confidence": 0.9 if status == "ok" else None,
        "reason": "r", "detail": "", "model": "claude-haiku-5-5", "prompt_version": "v1",
        "input_tokens": input_tokens, "output_tokens": output_tokens, "cost_usd": cost, "judged_at": judged_at,
    }


class TestAiJudgements:
    def test_list_ai_unjudged_filters_and_orders(self, db, tmp_path):
        _sync_records(db, tmp_path, [
            {"id": "old", "timestamp": "2024-01-01T00:00:00", "composite_original_path": "cam1/old.jpg"},
            {"id": "new", "timestamp": "2024-01-04T00:00:00"},
            {"id": "meteor", "timestamp": "2024-01-03T00:00:00", "label": "detected"},
            {"id": "deleted", "timestamp": "2024-01-02T00:00:00"},
            {"id": "done", "timestamp": "2024-01-02T00:00:00"},
        ])
        detection_store.soft_delete(db, "deleted")
        detection_store.save_ai_judgement(db, _ai_row("done"))
        rows = detection_store.list_ai_unjudged(db, 50)
        # ラベル付きは含める。削除済み・判定済みは除く
        assert [r["id"] for r in rows] == ["new", "meteor", "old"]
        assert rows[2]["composite_original_path"] == "cam1/old.jpg"
        assert set(rows[0]) == {"id", "camera", "composite_original_path", "raw_json"}
        assert [r["id"] for r in detection_store.list_ai_unjudged(db, 2)] == ["new", "meteor"]
        assert detection_store.count_ai_unjudged(db) == 3

    def test_second_save_is_ignored(self, db):
        detection_store.save_ai_judgement(db, _ai_row("a", cost=0.001))
        detection_store.save_ai_judgement(db, _ai_row("a", status="failed", cost=0.5))
        assert detection_store.get_ai_judgements(db)["a"]["status"] == "ok"
        assert detection_store.sum_ai_costs(db)["cost_usd"] == pytest.approx(0.001)

    def test_get_ai_judgements(self, db):
        detection_store.save_ai_judgement(db, _ai_row("a"))
        assert detection_store.get_ai_judgements(db) == {"a": {
            "status": "ok", "label": "meteor", "confidence": 0.9, "reason": "r", "detail": "",
            "input_tokens": 1000, "output_tokens": 100, "cost_usd": 0.001,
        }}

    def test_totals_and_runs(self, db, tmp_path):
        _sync_records(db, tmp_path, [{"id": "a", "timestamp": "2024-01-01T00:00:00"}])
        assert detection_store.sum_ai_costs(db) == {"count": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0}
        assert detection_store.list_ai_runs(db) == []
        r1, r2 = "2024-02-01T00:00:00", "2024-02-02T00:00:00"
        detection_store.save_ai_judgement(db, _ai_row("a", r1, judged_at="2024-02-01T00:00:03"))
        detection_store.save_ai_judgement(db, _ai_row("b", r1, status="refused", judged_at="2024-02-01T00:00:09"))
        detection_store.save_ai_judgement(db, _ai_row("c", r2, status="skipped", input_tokens=0, output_tokens=0,
                                                      cost=0))
        detection_store.save_ai_judgement(db, _ai_row("d", r2, status="failed"))
        # 検出を論理削除しても費用の累計は減らない
        detection_store.soft_delete(db, "a")
        totals = detection_store.sum_ai_costs(db)
        assert (totals["count"], totals["input_tokens"], totals["output_tokens"]) == (4, 3000, 300)
        assert totals["cost_usd"] == pytest.approx(0.003)
        runs = detection_store.list_ai_runs(db)
        assert [r["run_id"] for r in runs] == [r2, r1]
        assert {k: runs[1][k] for k in ("count", "ok", "refused", "failed", "skipped", "input_tokens",
                                         "output_tokens", "finished_at")} == {
            "count": 2, "ok": 1, "refused": 1, "failed": 0, "skipped": 0, "input_tokens": 2000,
            "output_tokens": 200, "finished_at": "2024-02-01T00:00:09",
        }
        assert runs[0]["cost_usd"] == pytest.approx(0.001)
        assert [r["run_id"] for r in detection_store.list_ai_runs(db, limit=1)] == [r2]
