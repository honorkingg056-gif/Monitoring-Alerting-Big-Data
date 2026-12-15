"""PostgreSQL storage for Admin and read-only Monitoring workspaces."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
import hashlib
import hmac
import json
import os
import re
import secrets


ROOT = Path(__file__).resolve().parent
SCHEMA_FILE = ROOT / "postgres" / "schema.sql"


def load_environment(path=ROOT / ".env"):
    """Load simple KEY=VALUE settings without overwriting process environment."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def postgres_enabled():
    configured_backend = os.environ.get("DATA_BACKEND", "").strip().lower()
    return configured_backend in ("postgres", "postgresql") or bool(os.environ.get("DATABASE_URL"))


def connect(database=None):
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as error:
        raise RuntimeError("Driver PostgreSQL belum terpasang. Jalankan: python -m pip install -r requirements.txt") from error

    dsn = os.environ.get("DATABASE_URL", "").strip()
    if dsn and database is None:
        return psycopg.connect(dsn, row_factory=dict_row)

    return psycopg.connect(
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=database or os.environ.get("PGDATABASE", "uas_mppl_monitoring"),
        user=os.environ.get("PGUSER", "postgres"),
        password=os.environ.get("PGPASSWORD") or None,
        connect_timeout=5,
        row_factory=dict_row,
    )


def initialize():
    """Apply schema and seed example rows only when explicitly enabled."""
    schema = SCHEMA_FILE.read_text(encoding="utf-8")
    with connect() as connection:
        for statement in schema.split(";"):
            if statement.strip():
                connection.execute(statement)
        connection.execute(
            """INSERT INTO workspaces (workspace_key, display_name, data_mode, expected_period)
               VALUES (%s, %s, 'postgres', NULL)
               ON CONFLICT (workspace_key) DO NOTHING""",
            ("default", "Ruang Kerja Admin"),
        )
        count = connection.execute(
            "SELECT COUNT(*) AS count FROM monitored_tables WHERE workspace_id = "
            "(SELECT id FROM workspaces WHERE workspace_key = %s)",
            ("default",),
        ).fetchone()["count"]
        # Older versions seeded static sample rows and marked them as source=postgres.
        # Preserve those rows, but label them as demo so they cannot look operational.
        connection.execute(
            """UPDATE workspaces SET data_mode = 'demo'
               WHERE workspace_key = 'default' AND data_mode <> 'live'
                 AND EXISTS (
                   SELECT 1 FROM audit_events e
                   WHERE e.workspace_id = workspaces.id
                     AND e.action = 'initialize_workspace'
                     AND e.details->>'source' = 'postgres'
                 )"""
        )
        connection.execute(
            """UPDATE monitoring_snapshots SET is_demo = TRUE
               WHERE table_id IN (SELECT t.id FROM monitored_tables t
                                  JOIN workspaces w ON w.id = t.workspace_id
                                  WHERE w.data_mode = 'demo')"""
        )
        connection.execute(
            """UPDATE incidents SET is_demo = TRUE
               WHERE workspace_id IN (SELECT id FROM workspaces WHERE data_mode = 'demo')"""
        )
        connection.execute(
            """UPDATE check_runs SET is_demo = TRUE
               WHERE workspace_id IN (SELECT id FROM workspaces WHERE data_mode = 'demo')"""
        )
        demo_enabled = os.environ.get("MPPL_DEMO_DATA", "false").strip().lower() in ("1", "true", "yes", "on")
    if not count and demo_enabled:
        seed_initial_data()


def seed_initial_data():
    """Initialize workspace records in PostgreSQL when no monitored tables exist."""
    from server import initial_snapshot

    initial_data = initial_snapshot()
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id, data_mode FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            raise RuntimeError("Workspace default belum tersedia. Inisialisasi schema terlebih dahulu.")
        workspace_id = workspace["id"]
        if connection.execute(
            "SELECT 1 FROM monitored_tables WHERE workspace_id = %s LIMIT 1", (workspace_id,)
        ).fetchone():
            return
        seeded_period = date.fromisoformat(initial_data["tables"][0]["server"]["expected_period"])
        connection.execute(
            "UPDATE workspaces SET data_mode = 'demo', expected_period = %s WHERE id = %s",
            (seeded_period, workspace_id),
        )

        table_ids = {}
        for table in initial_data["tables"]:
            table_row = connection.execute(
                """INSERT INTO monitored_tables (workspace_id, table_name, domain, source_system)
                   VALUES (%s, %s, %s, %s) RETURNING id""",
                (workspace_id, table["name"], table["domain"], table["source"]),
            ).fetchone()
            table_id = table_row["id"]
            table_ids[table["name"]] = table_id
            server = table["server"]
            ctl = table["control_file"]
            anr = table["anr_metadata"]
            base = table["base_quality"]
            connection.execute(
                """INSERT INTO monitoring_snapshots (
                     table_id, data_period, captured_at, is_demo,
                     server_expected_files, server_found_files, server_expected_size_mb, server_actual_size_mb,
                     server_arrival_time, server_expected_arrival, server_duplicate_files,
                     server_checksum_match, server_period,
                     ctl_files, ctl_records, ctl_checksum, ctl_parsed,
                     anr_files, anr_records, anr_checksum, anr_period, anr_parsed,
                     base_files, base_records, base_period, base_duplicate_records, checked_at
                   ) VALUES (
                     %s, %s, NOW(), TRUE, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                     %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                   )""",
                (
                    table_id, date.fromisoformat(server["expected_period"]),
                    server["expected_files"], server["found_files"], server["expected_size_mb"], server["actual_size_mb"],
                    time.fromisoformat(server["arrival_time"]), time.fromisoformat(server["expected_arrival"]), server["duplicate_files"],
                    server["checksum_match"], date.fromisoformat(server["period"]),
                    ctl["file_count"], ctl["record_count"], ctl["checksum"], ctl["parsed"],
                    table["anr_files"], anr["record_count"], anr["checksum"], date.fromisoformat(anr["period"]) if anr["period"] else None, anr["parsed"],
                    table["base_files"], table["base_records"], date.fromisoformat(base["period"]) if base["period"] else None,
                    base["duplicate_records"], time.fromisoformat(table["checked"]) if table["checked"] != "Belum diproses" else None,
                ),
            )

        for incident in initial_data["incidents"]:
            detected_at = datetime.fromisoformat(initial_data["tables"][0]["server"]["expected_period"] + "T" + incident["detected"] + ":00+07:00")
            connection.execute(
                """INSERT INTO incidents (
                     incident_key, workspace_id, table_id, issue, detail, severity,
                     detected_at, owner, status, event_count, is_demo
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
                   ON CONFLICT (incident_key) DO NOTHING""",
                (incident["id"], workspace_id, table_ids[incident["table"]], incident["issue"], incident["detail"],
                 incident["severity"], detected_at, incident["owner"], incident["status"], incident["events"]),
            )

        run = connection.execute(
            "INSERT INTO check_runs (workspace_id, trigger_source, is_demo, completed_at) VALUES (%s, 'seed', TRUE, NOW()) RETURNING id",
            (workspace_id,),
        ).fetchone()
        for check in initial_data["checks"]:
            connection.execute(
                """INSERT INTO check_run_results (
                     run_id, table_id, server_status, delta_ctl_anr_files, delta_ctl_anr_records,
                     delta_anr_base_files, delta_anr_base_records, result, checked_at
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())""",
                (run["id"], table_ids[check["table"]], check["server_status"], check["delta_ctl_anr_files"],
                 check["delta_ctl_anr_records"], check["delta_anr_base_files"], check["delta_anr_base_records"], check["result"]),
            )
        connection.execute(
            """INSERT INTO audit_events (workspace_id, actor, action, entity_type, entity_key, details)
               VALUES (%s, 'Admin lokal', 'initialize_workspace', 'workspace', 'default', %s::JSONB)""",
            (workspace_id, json.dumps({"tables": len(initial_data["tables"]), "source": "demo_seed"})),
        )


def load_source_data():
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id, data_mode, expected_period FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            raise RuntimeError("Workspace default tidak ditemukan di PostgreSQL.")

        rows = connection.execute(
            """SELECT t.id, t.table_name, t.domain, t.source_system,
                      s.data_period, s.server_expected_files, s.server_found_files,
                      s.server_expected_size_mb, s.server_actual_size_mb,
                      s.server_arrival_time, s.server_expected_arrival, s.server_duplicate_files,
                      s.server_checksum_match, s.server_period,
                      s.ctl_files, s.ctl_records, s.ctl_checksum, s.ctl_parsed,
                      s.anr_files, s.anr_records, s.anr_checksum, s.anr_period, s.anr_parsed,
                      s.base_files, s.base_records, s.base_period, s.base_duplicate_records, s.checked_at
               FROM monitored_tables t
               LEFT JOIN LATERAL (
                   SELECT * FROM monitoring_snapshots ms
                   WHERE ms.table_id = t.id
                     AND ((%s = 'demo' AND ms.is_demo = TRUE) OR (%s <> 'demo' AND ms.is_demo = FALSE))
                   ORDER BY ms.data_period DESC, ms.captured_at DESC
                   LIMIT 1
               ) s ON TRUE
               WHERE t.workspace_id = %s AND t.is_active = TRUE
               ORDER BY t.table_name""",
            (workspace["data_mode"], workspace["data_mode"], workspace["id"]),
        ).fetchall()

        tables = []
        server_checks = {}
        base_quality = {}
        expected_period = workspace["expected_period"]
        latest_capture = connection.execute(
            """SELECT MAX(ms.captured_at) AS captured_at
               FROM monitoring_snapshots ms
               JOIN monitored_tables t ON t.id = ms.table_id
               WHERE t.workspace_id = %s AND t.is_active = TRUE
                 AND ((%s = 'demo' AND ms.is_demo = TRUE) OR (%s <> 'demo' AND ms.is_demo = FALSE))""",
            (workspace["id"], workspace["data_mode"], workspace["data_mode"]),
        ).fetchone()["captured_at"]
        for row in rows:
            period = row["data_period"] or expected_period or date.today()
            table = {
                "name": row["table_name"], "domain": row["domain"], "source": row["source_system"],
                "ctl_files": row["ctl_files"], "ctl_records": row["ctl_records"],
                "anr_files": row["anr_files"], "anr_records": row["anr_records"],
                "base_files": row["base_files"], "base_records": row["base_records"],
                "status": "Menunggu ANR", "checked": row["checked_at"].strftime("%H:%M:%S") if row["checked_at"] else "Belum diproses",
                "ctl_checksum": row["ctl_checksum"], "ctl_parsed": row["ctl_parsed"],
                "ctl_period": period.isoformat(),
                "anr_checksum": row["anr_checksum"], "anr_parsed": row["anr_parsed"],
                "anr_period": row["anr_period"].isoformat() if row["anr_period"] else None,
                "base_period": row["base_period"].isoformat() if row["base_period"] else None,
            }
            tables.append(table)
            server_checks[table["name"]] = {
                "expected_files": row["server_expected_files"] or 0,
                "found_files": row["server_found_files"] or 0,
                "expected_size_mb": row["server_expected_size_mb"] or 0,
                "actual_size_mb": row["server_actual_size_mb"] or 0,
                "arrival_time": row["server_arrival_time"].strftime("%H:%M") if row["server_arrival_time"] else "00:00",
                "expected_arrival": row["server_expected_arrival"].strftime("%H:%M") if row["server_expected_arrival"] else "23:59",
                "duplicate_files": row["server_duplicate_files"] or 0,
                "period": row["server_period"].isoformat() if row["server_period"] else period.isoformat(),
                "checksum_match": row["server_checksum_match"] if row["server_checksum_match"] is not None else True,
            }
            base_quality[table["name"]] = {
                "duplicate_records": row["base_duplicate_records"] or 0,
            }

        incidents = connection.execute(
            """SELECT i.incident_key, t.table_name, i.issue, i.detail, i.severity,
                      i.detected_at, i.owner, i.status, i.event_count
               FROM incidents i JOIN monitored_tables t ON t.id = i.table_id
               WHERE i.workspace_id = %s AND t.is_active = TRUE
                 AND ((%s = 'demo' AND i.is_demo = TRUE) OR (%s <> 'demo' AND i.is_demo = FALSE))
               ORDER BY i.detected_at DESC""",
            (workspace["id"], workspace["data_mode"], workspace["data_mode"]),
        ).fetchall()
        checks = connection.execute(
            """SELECT t.table_name, r.server_status, r.delta_ctl_anr_files, r.delta_ctl_anr_records,
                      r.delta_anr_base_files, r.delta_anr_base_records, r.result, r.checked_at
               FROM check_run_results r
               JOIN monitored_tables t ON t.id = r.table_id
               JOIN check_runs cr ON cr.id = r.run_id
               WHERE cr.workspace_id = %s AND t.is_active = TRUE
                 AND ((%s = 'demo' AND cr.is_demo = TRUE) OR (%s <> 'demo' AND cr.is_demo = FALSE))
               ORDER BY r.checked_at DESC LIMIT 48""",
            (workspace["id"], workspace["data_mode"], workspace["data_mode"]),
        ).fetchall()

    incident_rows = [{
        "id": row["incident_key"], "table": row["table_name"], "issue": row["issue"],
        "detail": row["detail"], "severity": row["severity"],
        "detected": row["detected_at"].strftime("%H:%M"), "owner": row["owner"],
        "status": row["status"], "events": row["event_count"],
    } for row in incidents]
    check_rows = [{
        "table": row["table_name"], "server_status": row["server_status"],
        "delta_ctl_anr_files": row["delta_ctl_anr_files"], "delta_ctl_anr_records": row["delta_ctl_anr_records"],
        "delta_anr_base_files": row["delta_anr_base_files"], "delta_anr_base_records": row["delta_anr_base_records"],
        "result": row["result"], "time": row["checked_at"].strftime("%H:%M:%S"),
    } for row in checks]
    return {
        "table_records": tables, "server_checks": server_checks, "base_quality": base_quality,
        "incidents": incident_rows, "checks": check_rows,
        "expected_period": expected_period.isoformat() if expected_period else None,
        "mode": {"demo": "Demo - data contoh", "live": "Live - API ingest"}.get(workspace["data_mode"], "PostgreSQL"),
        "schedule": {"demo": "Data contoh statis", "live": "Diperbarui oleh konektor sumber"}.get(workspace["data_mode"], "Menunggu konfigurasi sumber"),
        "updated_label": latest_capture.strftime("%Y-%m-%d %H:%M:%S %Z") if latest_capture else "Belum ada snapshot",
    }


def _snapshot_findings(item, data_period):
    server_issues = []
    if item["server_found_files"] < item["server_expected_files"]:
        server_issues.append("File server kurang")
    if item["server_duplicate_files"]:
        server_issues.append("File server duplikat")
    if item["server_actual_size_mb"] != item["server_expected_size_mb"]:
        server_issues.append("Ukuran file berbeda")
    if item["server_period"] != data_period:
        server_issues.append("Periode file berbeda")
    if not item["server_checksum_match"]:
        server_issues.append("Checksum berbeda")
    if item["server_arrival_time"] and item["server_expected_arrival"] and item["server_arrival_time"] > item["server_expected_arrival"]:
        server_issues.append("File terlambat")

    delta_ctl_anr_files = None
    delta_ctl_anr_records = None
    delta_anr_base_files = None
    delta_anr_base_records = None
    if item["ctl_files"] is not None and item["anr_files"] is not None:
        delta_ctl_anr_files = item["ctl_files"] - item["anr_files"]
    if item["ctl_records"] is not None and item["anr_records"] is not None:
        delta_ctl_anr_records = item["ctl_records"] - item["anr_records"]
    if item["anr_files"] is not None and item["base_files"] is not None:
        delta_anr_base_files = item["anr_files"] - item["base_files"]
    if item["anr_records"] is not None and item["base_records"] is not None:
        delta_anr_base_records = item["anr_records"] - item["base_records"]

    deltas = (delta_ctl_anr_files, delta_ctl_anr_records, delta_anr_base_files, delta_anr_base_records)
    if item["ctl_files"] is None or item["ctl_records"] is None:
        result = "Menunggu CTL"
    elif item["anr_files"] is None or item["anr_records"] is None:
        result = "Menunggu ANR"
    elif item["base_files"] is None or item["base_records"] is None:
        result = "Menunggu BASE"
    else:
        result = "Sesuai" if all(delta == 0 for delta in deltas) else "Selisih"

    comparison_issues = []
    for label, value in (
        ("Delta file CTL-ANR", delta_ctl_anr_files),
        ("Delta record CTL-ANR", delta_ctl_anr_records),
        ("Delta file ANR-BASE", delta_anr_base_files),
        ("Delta record ANR-BASE", delta_anr_base_records),
    ):
        if value not in (None, 0):
            comparison_issues.append("{}: {:+,}".format(label, value))
    if item["base_duplicate_records"]:
        comparison_issues.append("Record BASE duplikat: {:,}".format(item["base_duplicate_records"]))

    return {
        "server_status": "Anomali" if server_issues else "Sesuai",
        "deltas": deltas,
        "result": result,
        "server_issues": server_issues,
        "comparison_issues": comparison_issues,
    }


def ingest_snapshot_batch(batch_id, data_period, tables, payload_hash):
    """Store one normalized source batch exactly once; reject retries with changed content."""
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id, data_mode FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            raise RuntimeError("Workspace default tidak ditemukan di PostgreSQL.")
        workspace_id = workspace["id"]
        existing = connection.execute(
            """SELECT payload_hash, table_count FROM ingestion_batches
               WHERE workspace_id = %s AND batch_id = %s""",
            (workspace_id, batch_id),
        ).fetchone()
        if existing:
            if not hmac.compare_digest(existing["payload_hash"], payload_hash):
                raise ValueError("batch_id ini sudah dipakai dengan isi yang berbeda.")
            return {"duplicate": True, "tables": existing["table_count"]}

        inserted_batch = connection.execute(
            """INSERT INTO ingestion_batches
               (workspace_id, batch_id, payload_hash, data_period, table_count)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (workspace_id, batch_id) DO NOTHING
               RETURNING id""",
            (workspace_id, batch_id, payload_hash, data_period, len(tables)),
        ).fetchone()
        if not inserted_batch:
            existing = connection.execute(
                """SELECT payload_hash, table_count FROM ingestion_batches
                   WHERE workspace_id = %s AND batch_id = %s""",
                (workspace_id, batch_id),
            ).fetchone()
            if existing and hmac.compare_digest(existing["payload_hash"], payload_hash):
                return {"duplicate": True, "tables": existing["table_count"]}
            raise ValueError("batch_id ini sudah dipakai dengan isi yang berbeda.")
        if workspace["data_mode"] == "demo":
            connection.execute(
                "UPDATE monitored_tables SET is_active = FALSE, updated_at = NOW() WHERE workspace_id = %s",
                (workspace_id,),
            )
        run = connection.execute(
            "INSERT INTO check_runs (workspace_id, trigger_source) VALUES (%s, 'ingest') RETURNING id",
            (workspace_id,),
        ).fetchone()
        for item in tables:
            table_id = connection.execute(
                """INSERT INTO monitored_tables (workspace_id, table_name, domain, source_system, is_active)
                   VALUES (%s, %s, %s, %s, TRUE)
                   ON CONFLICT (workspace_id, table_name) DO UPDATE
                     SET domain = EXCLUDED.domain, source_system = EXCLUDED.source_system,
                         is_active = TRUE, updated_at = NOW()
                   RETURNING id""",
                (workspace_id, item["name"], item["domain"], item["source"]),
            ).fetchone()["id"]
            connection.execute(
                """INSERT INTO monitoring_snapshots (
                     table_id, data_period, captured_at,
                     server_expected_files, server_found_files, server_expected_size_mb, server_actual_size_mb,
                     server_arrival_time, server_expected_arrival, server_duplicate_files,
                     server_checksum_match, server_period,
                     ctl_files, ctl_records, ctl_checksum, ctl_parsed,
                     anr_files, anr_records, anr_checksum, anr_period, anr_parsed,
                     base_files, base_records, base_period, base_duplicate_records, checked_at
                   ) VALUES (
                     %s, %s, NOW(), %s, %s, %s, %s, %s, %s, %s, %s, %s,
                     %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                   )""",
                (
                    table_id, data_period,
                    item["server_expected_files"], item["server_found_files"],
                    item["server_expected_size_mb"], item["server_actual_size_mb"],
                    item["server_arrival_time"], item["server_expected_arrival"],
                    item["server_duplicate_files"], item["server_checksum_match"], item["server_period"],
                    item["ctl_files"], item["ctl_records"], item["ctl_checksum"], item["ctl_parsed"],
                    item["anr_files"], item["anr_records"], item["anr_checksum"], item["anr_period"], item["anr_parsed"],
                    item["base_files"], item["base_records"], item["base_period"],
                    item["base_duplicate_records"], item["checked_at"],
                ),
            )
            findings = _snapshot_findings(item, data_period)
            connection.execute(
                """INSERT INTO check_run_results (
                     run_id, table_id, server_status, delta_ctl_anr_files, delta_ctl_anr_records,
                     delta_anr_base_files, delta_anr_base_records, result
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (run["id"], table_id, findings["server_status"], *findings["deltas"], findings["result"]),
            )

            incident_key = "ING-" + hashlib.sha256("{}:{}".format(table_id, data_period.isoformat()).encode("utf-8")).hexdigest()[:24]
            issues = findings["server_issues"] + findings["comparison_issues"]
            if issues:
                critical = any(issue in findings["server_issues"] for issue in ("File server kurang", "Checksum berbeda"))
                connection.execute(
                    """INSERT INTO incidents (
                         incident_key, workspace_id, table_id, issue, detail, severity, status, event_count
                       ) VALUES (%s, %s, %s, %s, %s, %s, 'Baru', 1)
                       ON CONFLICT (incident_key) DO UPDATE SET
                         issue = EXCLUDED.issue, detail = EXCLUDED.detail, severity = EXCLUDED.severity,
                         status = CASE WHEN incidents.status IN ('Selesai', 'Ditunda') THEN 'Baru' ELSE incidents.status END,
                         event_count = incidents.event_count + 1, updated_at = NOW()""",
                    (incident_key, workspace_id, table_id, "; ".join(issues), "Periode {}: {}".format(data_period.isoformat(), "; ".join(issues)), "Kritis" if critical else "Peringatan"),
                )
            else:
                connection.execute(
                    """UPDATE incidents SET status = 'Selesai', updated_at = NOW()
                       WHERE incident_key = %s AND status NOT IN ('Selesai', 'Ditunda')""",
                    (incident_key,),
                )

        connection.execute(
            """UPDATE workspaces SET data_mode = 'live',
                 expected_period = GREATEST(COALESCE(expected_period, %s), %s), updated_at = NOW()
               WHERE id = %s""",
            (data_period, data_period, workspace_id),
        )
        connection.execute("UPDATE check_runs SET completed_at = NOW() WHERE id = %s", (run["id"],))
        connection.execute(
            """INSERT INTO audit_events (workspace_id, actor, action, entity_type, entity_key, details)
               VALUES (%s, 'Source connector', 'ingest_snapshot', 'ingestion_batch', %s, %s::JSONB)""",
            (workspace_id, batch_id, json.dumps({"tables": len(tables), "period": data_period.isoformat()})),
        )
    return {"duplicate": False, "tables": len(tables)}


def record_check_run(tables):
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id, data_mode FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            raise RuntimeError("Workspace default tidak ditemukan di PostgreSQL.")
        run = connection.execute(
            "INSERT INTO check_runs (workspace_id, trigger_source, is_demo) VALUES (%s, 'admin', %s) RETURNING id",
            (workspace["id"], workspace["data_mode"] == "demo"),
        ).fetchone()
        for table in tables:
            table_row = connection.execute(
                "SELECT id FROM monitored_tables WHERE workspace_id = %s AND table_name = %s",
                (workspace["id"], table["name"]),
            ).fetchone()
            if not table_row:
                continue
            connection.execute(
                """INSERT INTO check_run_results (
                     run_id, table_id, server_status, delta_ctl_anr_files, delta_ctl_anr_records,
                     delta_anr_base_files, delta_anr_base_records, result
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (run["id"], table_row["id"], table["server"]["status"], table["delta_ctl_anr_files"],
                 table["delta_ctl_anr_records"], table["delta_anr_base_files"], table["delta_anr_base_records"], table["status"]),
            )
        connection.execute("UPDATE check_runs SET completed_at = NOW() WHERE id = %s", (run["id"],))
        connection.execute(
            """INSERT INTO audit_events (workspace_id, actor, action, entity_type, entity_key, details)
               VALUES (%s, 'Admin lokal', 'check_run', 'check_run', %s, %s::JSONB)""",
            (workspace["id"], str(run["id"]), json.dumps({"tables_checked": len(tables)})),
        )


def load_report_history(period_limit=17):
    """Return the latest capture for each table and period, for Telegram reports."""
    period_limit = min(90, max(1, int(period_limit)))
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id, data_mode FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            return []
        rows = connection.execute(
            """WITH latest_rows AS (
                   SELECT DISTINCT ON (t.id, s.data_period)
                          t.id AS table_id, t.table_name, s.data_period,
                          s.ctl_files, s.ctl_records, s.anr_files, s.anr_records,
                          s.base_files, s.base_records, s.captured_at, s.id AS snapshot_id
                   FROM monitored_tables t
                   JOIN monitoring_snapshots s ON s.table_id = t.id
                   WHERE t.workspace_id = %s AND t.is_active = TRUE
                     AND ((%s = 'demo' AND s.is_demo = TRUE) OR (%s <> 'demo' AND s.is_demo = FALSE))
                   ORDER BY t.id, s.data_period, s.captured_at DESC, s.id DESC
               ), recent_periods AS (
                   SELECT data_period FROM latest_rows
                   GROUP BY data_period ORDER BY data_period DESC LIMIT %s
               )
               SELECT r.table_name, r.data_period, r.ctl_files, r.ctl_records,
                      r.anr_files, r.anr_records, r.base_files, r.base_records
               FROM latest_rows r
               JOIN recent_periods p ON p.data_period = r.data_period
               ORDER BY r.data_period ASC, r.table_name ASC""",
            (workspace["id"], workspace["data_mode"], workspace["data_mode"], period_limit),
        ).fetchall()
    return [{**row, "period": row["data_period"].isoformat()} for row in rows]


def update_incident_status(incident_key, status):
    with connect() as connection:
        incident = connection.execute(
            """UPDATE incidents SET status = %s, updated_at = NOW()
               WHERE incident_key = %s RETURNING workspace_id, table_id""",
            (status, incident_key),
        ).fetchone()
        if not incident:
            return False
        connection.execute(
            """INSERT INTO audit_events (workspace_id, actor, action, entity_type, entity_key, details)
               VALUES (%s, 'Admin lokal', %s, 'incident', %s, %s)""",
            (incident["workspace_id"], "incident_" + status.lower(), incident_key, json.dumps({"status": status})),
        )
        return True


def load_admin_settings():
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            return {}
        rows = connection.execute(
            "SELECT setting_key, setting_value FROM admin_settings WHERE workspace_id = %s",
            (workspace["id"],),
        ).fetchall()
    return {row["setting_key"]: row["setting_value"] for row in rows}


def save_admin_settings(settings):
    if not isinstance(settings, dict):
        raise ValueError("Isi pengaturan harus berupa objek JSON.")
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            raise RuntimeError("Workspace default tidak ditemukan di PostgreSQL.")
        workspace_id = workspace["id"]
        for key, value in settings.items():
            if not isinstance(key, str) or not key or len(key) > 100:
                raise ValueError("Nama pengaturan tidak valid.")
            connection.execute(
                """INSERT INTO admin_settings (workspace_id, setting_key, setting_value)
                   VALUES (%s, %s, %s::JSONB)
                   ON CONFLICT (workspace_id, setting_key)
                   DO UPDATE SET setting_value = EXCLUDED.setting_value, updated_at = NOW()""",
                (workspace_id, key, json.dumps(value, ensure_ascii=False)),
            )
        connection.execute(
            """INSERT INTO audit_events (workspace_id, actor, action, entity_type, entity_key, details)
               VALUES (%s, 'Admin lokal', 'save_settings', 'admin_settings', NULL, %s)""",
            (workspace_id, json.dumps({"keys": list(settings.keys())}, ensure_ascii=False)),
        )


def get_notification_state(notification_key):
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            return None
        state = connection.execute(
            "SELECT state_fingerprint FROM notification_state WHERE workspace_id = %s AND notification_key = %s",
            (workspace["id"], notification_key),
        ).fetchone()
    return state["state_fingerprint"] if state else None


def save_notification_state(notification_key, fingerprint):
    with connect() as connection:
        workspace = connection.execute(
            "SELECT id FROM workspaces WHERE workspace_key = %s", ("default",)
        ).fetchone()
        if not workspace:
            raise RuntimeError("Workspace default tidak ditemukan di PostgreSQL.")
        connection.execute(
            """INSERT INTO notification_state (workspace_id, notification_key, state_fingerprint)
               VALUES (%s, %s, %s)
               ON CONFLICT (workspace_id, notification_key)
               DO UPDATE SET state_fingerprint = EXCLUDED.state_fingerprint, updated_at = NOW()""",
            (workspace["id"], notification_key, fingerprint),
        )


PASSWORD_ITERATIONS = 600_000
SESSION_HOURS = 12


def user_count():
    with connect() as connection:
        return connection.execute("SELECT COUNT(*) AS count FROM app_users").fetchone()["count"]


def _password_digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS).hex()


def create_initial_users(admin_username, admin_password, monitor_username, monitor_password):
    if not isinstance(admin_username, str) or not isinstance(monitor_username, str):
        raise ValueError("Username harus berupa teks.")
    users = [
        (admin_username.strip().lower(), admin_password, "admin"),
        (monitor_username.strip().lower(), monitor_password, "monitoring"),
    ]
    for username, password, role in users:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,31}", username):
            raise ValueError("Username harus 3–32 karakter: huruf kecil, angka, titik, garis bawah, atau minus.")
        if not isinstance(password, str) or len(password) < 10 or len(password) > 128:
            raise ValueError("Password harus 10–128 karakter.")
    if users[0][0] == users[1][0]:
        raise ValueError("Username Admin dan Monitoring harus berbeda.")

    with connect() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("uas_mppl_initial_user_setup",))
        count = connection.execute("SELECT COUNT(*) AS count FROM app_users").fetchone()["count"]
        if count:
            raise ValueError("Setup akun awal sudah selesai. Minta Admin membuat atau mengubah akun.")
        for username, password, role in users:
            salt = secrets.token_bytes(16)
            connection.execute(
                """INSERT INTO app_users (username, password_salt, password_hash, role)
                   VALUES (%s, %s, %s, %s)""",
                (username, salt.hex(), _password_digest(password, salt), role),
            )
        connection.execute(
            """INSERT INTO audit_events (workspace_id, actor, action, entity_type, entity_key, details)
               SELECT id, 'Bootstrap lokal', 'initial_users_created', 'app_users', NULL, %s::JSONB
               FROM workspaces WHERE workspace_key = 'default'""",
            (json.dumps({"roles": ["admin", "monitoring"]}),),
        )


def reset_admin_password(username, password):
    username = _normalize_username(username)
    _validate_password(password)
    salt = secrets.token_bytes(16)
    password_hash = _password_digest(password, salt)
    with connect() as connection:
        user = connection.execute(
            "SELECT id, role, is_active FROM app_users WHERE username = %s", (username,)
        ).fetchone()
        if not user:
            raise ValueError("Username tersebut tidak ditemukan.")
        if user["role"] != "admin":
            raise ValueError("Akun tersebut bukan akun Admin.")
        if not user["is_active"]:
            raise ValueError("Akun Admin sedang nonaktif; reset password tidak mengaktifkan akun.")
        connection.execute(
            """UPDATE app_users
               SET password_salt = %s, password_hash = %s, updated_at = NOW()
               WHERE id = %s""",
            (salt.hex(), password_hash, user["id"]),
        )
        connection.execute(
            "UPDATE app_sessions SET revoked_at = NOW() WHERE user_id = %s AND revoked_at IS NULL",
            (user["id"],),
        )
        connection.execute(
            """INSERT INTO audit_events (workspace_id, actor, action, entity_type, entity_key, details)
               SELECT id, 'Password recovery CLI', 'admin_password_reset', 'app_users', %s, %s::JSONB
               FROM workspaces WHERE workspace_key = 'default'""",
            (str(user["id"]), json.dumps({"username": username})),
        )
    return username


def authenticate_user(username, password):
    username = username.strip().lower() if isinstance(username, str) else ""
    password = password if isinstance(password, str) else ""
    with connect() as connection:
        user = connection.execute(
            "SELECT id, username, password_salt, password_hash, role, is_active "
            "FROM app_users WHERE username = %s",
            (username,),
        ).fetchone()
    if not user:
        _password_digest(password or "invalid", bytes.fromhex("6a" * 16))
        return None
    candidate = _password_digest(password, bytes.fromhex(user["password_salt"]))
    if not user["is_active"] or not hmac.compare_digest(candidate, user["password_hash"]):
        return None
    return {"id": user["id"], "username": user["username"], "role": user["role"]}


def create_session(user_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    expires_at = datetime.now().astimezone() + timedelta(hours=SESSION_HOURS)
    with connect() as connection:
        connection.execute(
            "INSERT INTO app_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
            (token_hash, user_id, expires_at),
        )
    return token, SESSION_HOURS * 60 * 60


def get_session_user(token):
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
    with connect() as connection:
        user = connection.execute(
            """SELECT u.id, u.username, u.role
               FROM app_sessions s JOIN app_users u ON u.id = s.user_id
               WHERE s.token_hash = %s AND s.revoked_at IS NULL
                 AND s.expires_at > NOW() AND u.is_active = TRUE""",
            (token_hash,),
        ).fetchone()
        if user:
            connection.execute(
                "UPDATE app_sessions SET last_seen_at = NOW() WHERE token_hash = %s",
                (token_hash,),
            )
    return user


def revoke_session(token):
    if not token:
        return
    token_hash = hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
    with connect() as connection:
        connection.execute(
            "UPDATE app_sessions SET revoked_at = NOW() WHERE token_hash = %s AND revoked_at IS NULL",
            (token_hash,),
        )


def _normalize_username(username):
    if not isinstance(username, str):
        raise ValueError("Username harus berupa teks.")
    normalized = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,31}", normalized):
        raise ValueError("Username harus 3-32 karakter: huruf kecil, angka, titik, garis bawah, atau minus.")
    return normalized


def _validate_password(password):
    if not isinstance(password, str) or len(password) < 10 or len(password) > 128:
        raise ValueError("Password harus 10-128 karakter.")


def _account_result(row):
    return {
        "id": row["id"],
        "username": row["username"],
        "is_active": row["is_active"],
        "created_at": row["created_at"].isoformat(),
        "updated_at": row["updated_at"].isoformat(),
    }


def _write_admin_user_audit(connection, actor, action, user_id, details):
    connection.execute(
        """INSERT INTO audit_events (workspace_id, actor, action, entity_type, entity_key, details)
           SELECT id, %s, %s, 'monitoring_account', %s, %s::JSONB
           FROM workspaces WHERE workspace_key = 'default'""",
        (actor, action, str(user_id), json.dumps(details, ensure_ascii=False)),
    )


def _lock_monitoring_account_changes(connection):
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("uas_mppl_monitoring_account_changes",),
    )


def _raise_username_conflict(error):
    if getattr(error, "sqlstate", None) == "23505":
        raise ValueError("Username tersebut sudah digunakan.") from error
    raise error


def list_monitoring_users():
    with connect() as connection:
        rows = connection.execute(
            """SELECT id, username, is_active, created_at, updated_at
               FROM app_users WHERE role = 'monitoring' ORDER BY username"""
        ).fetchall()
    return [_account_result(row) for row in rows]


def create_monitoring_user(username, password, actor):
    username = _normalize_username(username)
    _validate_password(password)
    salt = secrets.token_bytes(16)
    try:
        with connect() as connection:
            _lock_monitoring_account_changes(connection)
            row = connection.execute(
                """INSERT INTO app_users (username, password_salt, password_hash, role)
                   VALUES (%s, %s, %s, 'monitoring')
                   RETURNING id, username, is_active, created_at, updated_at""",
                (username, salt.hex(), _password_digest(password, salt)),
            ).fetchone()
            _write_admin_user_audit(connection, actor, "create_monitoring_account", row["id"], {"username": username})
    except Exception as error:
        _raise_username_conflict(error)
    return _account_result(row)


def update_monitoring_user(user_id, username, password, is_active, actor):
    if not isinstance(is_active, bool):
        raise ValueError("Status akun tidak valid.")
    username = _normalize_username(username)
    password_changed = password not in (None, "")
    if password_changed:
        _validate_password(password)

    with connect() as connection:
        _lock_monitoring_account_changes(connection)
        current = connection.execute(
            "SELECT id, username, password_salt, password_hash, is_active FROM app_users WHERE id = %s AND role = 'monitoring'",
            (user_id,),
        ).fetchone()
        if not current:
            return None
        if current["is_active"] and not is_active:
            active_count = connection.execute(
                "SELECT COUNT(*) AS count FROM app_users WHERE role = 'monitoring' AND is_active = TRUE"
            ).fetchone()["count"]
            if active_count <= 1:
                raise ValueError("Buat atau aktifkan akun Monitoring lain sebelum menonaktifkan akun aktif terakhir.")

        salt = secrets.token_bytes(16) if password_changed else bytes.fromhex(current["password_salt"])
        password_hash = _password_digest(password, salt) if password_changed else current["password_hash"]
        try:
            row = connection.execute(
                """UPDATE app_users
                   SET username = %s, password_salt = %s, password_hash = %s,
                       is_active = %s, updated_at = NOW()
                   WHERE id = %s AND role = 'monitoring'
                   RETURNING id, username, is_active, created_at, updated_at""",
                (username, salt.hex(), password_hash, is_active, user_id),
            ).fetchone()
        except Exception as error:
            _raise_username_conflict(error)
        if not is_active or password_changed:
            connection.execute(
                "UPDATE app_sessions SET revoked_at = NOW() WHERE user_id = %s AND revoked_at IS NULL",
                (user_id,),
            )
        changes = {"username": username, "is_active": is_active, "password_changed": password_changed}
        _write_admin_user_audit(connection, actor, "update_monitoring_account", user_id, changes)
    return _account_result(row)


def delete_monitoring_user(user_id, actor):
    with connect() as connection:
        _lock_monitoring_account_changes(connection)
        current = connection.execute(
            "SELECT id, username, is_active FROM app_users WHERE id = %s AND role = 'monitoring'",
            (user_id,),
        ).fetchone()
        if not current:
            return None
        if current["is_active"]:
            active_count = connection.execute(
                "SELECT COUNT(*) AS count FROM app_users WHERE role = 'monitoring' AND is_active = TRUE"
            ).fetchone()["count"]
            if active_count <= 1:
                raise ValueError("Buat atau aktifkan akun Monitoring lain sebelum menghapus akun aktif terakhir.")
        _write_admin_user_audit(
            connection, actor, "delete_monitoring_account", user_id,
            {"username": current["username"], "is_active": current["is_active"]},
        )
        connection.execute("DELETE FROM app_users WHERE id = %s AND role = 'monitoring'", (user_id,))
    return {"id": current["id"], "username": current["username"]}


def record_monitor_activity(user, action, details=None):
    if not user or user.get("role") != "monitoring":
        raise ValueError("Aktivitas hanya dapat dicatat untuk akun Monitoring.")
    details = details if isinstance(details, dict) else {}
    with connect() as connection:
        connection.execute(
            """INSERT INTO user_activity (user_id, username, action, details)
               VALUES (%s, %s, %s, %s::JSONB)""",
            (user["id"], user["username"], action, json.dumps(details, ensure_ascii=False)),
        )


def list_monitoring_activity(limit=200):
    limit = max(1, min(int(limit), 500))
    with connect() as connection:
        rows = connection.execute(
            """SELECT id, username, action, details, occurred_at
               FROM user_activity ORDER BY occurred_at DESC, id DESC LIMIT %s""",
            (limit,),
        ).fetchall()
    return [{
        "id": row["id"],
        "username": row["username"],
        "action": row["action"],
        "details": row["details"],
        "occurred_at": row["occurred_at"].isoformat(),
    } for row in rows]
