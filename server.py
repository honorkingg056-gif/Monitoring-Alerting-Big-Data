"""Web monitoring service for CTL -> ANR -> BASE (Hive), using Python's standard library."""

from datetime import date, datetime, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlparse
import hashlib
import hmac
import json
import os
import threading
import database
import telegram_alerts
import telegram_report


ROOT = Path(__file__).resolve().parent
database.load_environment(ROOT / ".env")
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes", "on")

# Data awal workspace: setiap baris mewakili satu tabel.
# Urutan aliran: CTL -> ANR -> BASE (Hive).
TABLES = [
    {"name": "tabel_01", "domain": "Operasional", "source": "CTL", "ctl_files": 50, "ctl_records": 6000000, "base_files": 50, "base_records": 6000000, "anr_files": 48, "anr_records": 5752500, "status": "Selisih", "checked": "10:42:08"},
    {"name": "tabel_02", "domain": "Operasional", "source": "CTL", "ctl_files": 40, "ctl_records": 180000, "base_files": 40, "base_records": 180000, "anr_files": 40, "anr_records": 178800, "status": "Selisih", "checked": "10:42:06"},
    {"name": "tabel_03", "domain": "Operasional", "source": "CTL", "ctl_files": 80, "ctl_records": 420000, "base_files": 80, "base_records": 420000, "anr_files": 78, "anr_records": 416000, "status": "Selisih", "checked": "10:42:05"},
    {"name": "tabel_04", "domain": "Operasional", "source": "CTL", "ctl_files": 24, "ctl_records": 120000, "base_files": 24, "base_records": 120000, "anr_files": 24, "anr_records": 120000, "status": "Sesuai", "checked": "10:42:04"},
    {"name": "tabel_05", "domain": "Operasional", "source": "CTL", "ctl_files": 12, "ctl_records": 40000, "base_files": 12, "base_records": 40000, "anr_files": 12, "anr_records": 40000, "status": "Sesuai", "checked": "10:42:03"},
    {"name": "tabel_06", "domain": "Operasional", "source": "CTL", "ctl_files": 50, "ctl_records": 9200000, "base_files": 50, "base_records": 9200000, "anr_files": 50, "anr_records": 9200000, "status": "Sesuai", "checked": "10:42:03"},
    {"name": "tabel_07", "domain": "Operasional", "source": "CTL", "ctl_files": 24, "ctl_records": 82400, "base_files": 24, "base_records": 82400, "anr_files": 24, "anr_records": 82400, "status": "Sesuai", "checked": "10:42:02"},
    {"name": "tabel_08", "domain": "Operasional", "source": "CTL", "ctl_files": 96, "ctl_records": 1840000, "base_files": 96, "base_records": 1840000, "anr_files": 96, "anr_records": 1840000, "status": "Sesuai", "checked": "10:42:01"},
    {"name": "tabel_09", "domain": "Operasional", "source": "CTL", "ctl_files": 30, "ctl_records": 12600, "base_files": 30, "base_records": 12600, "anr_files": 30, "anr_records": 12600, "status": "Sesuai", "checked": "10:42:01"},
    {"name": "tabel_10", "domain": "Operasional", "source": "CTL", "ctl_files": 48, "ctl_records": 240000, "base_files": 48, "base_records": 240000, "anr_files": 48, "anr_records": 240000, "status": "Sesuai", "checked": "10:42:00"},
    {"name": "tabel_11", "domain": "Operasional", "source": "CTL", "ctl_files": 24, "ctl_records": 67000, "base_files": 24, "base_records": 67000, "anr_files": 24, "anr_records": 67000, "status": "Sesuai", "checked": "10:41:59"},
    {"name": "tabel_12", "domain": "Operasional", "source": "CTL", "ctl_files": 24, "ctl_records": 12600, "anr_files": 24, "anr_records": 12600, "base_files": None, "base_records": None, "status": "Menunggu BASE", "checked": "Belum diproses"},
]

EXPECTED_PERIOD = "2026-11-11"
SERVER_CHECKS = {
    "tabel_01": {"expected_files": 50, "found_files": 48, "expected_size_mb": 600, "actual_size_mb": 576, "arrival_time": "10:15", "expected_arrival": "10:00", "duplicate_files": 0, "period": EXPECTED_PERIOD, "checksum_match": False},
    "tabel_02": {"expected_files": 40, "found_files": 40, "expected_size_mb": 160, "actual_size_mb": 160, "arrival_time": "10:27", "expected_arrival": "10:10", "duplicate_files": 0, "period": EXPECTED_PERIOD},
    "tabel_03": {"expected_files": 80, "found_files": 80, "expected_size_mb": 740, "actual_size_mb": 740, "arrival_time": "10:20", "expected_arrival": "10:15", "duplicate_files": 1, "period": EXPECTED_PERIOD, "checksum_match": False},
    "tabel_04": {"expected_files": 24, "found_files": 24, "expected_size_mb": 32, "actual_size_mb": 32, "arrival_time": "10:15", "expected_arrival": "10:15", "duplicate_files": 0, "period": EXPECTED_PERIOD},
    "tabel_05": {"expected_files": 12, "found_files": 12, "expected_size_mb": 18, "actual_size_mb": 16, "arrival_time": "10:12", "expected_arrival": "10:15", "duplicate_files": 0, "period": EXPECTED_PERIOD},
    "tabel_06": {"expected_files": 50, "found_files": 50, "expected_size_mb": 920, "actual_size_mb": 920, "arrival_time": "10:11", "expected_arrival": "10:15", "duplicate_files": 0, "period": EXPECTED_PERIOD},
    "tabel_07": {"expected_files": 24, "found_files": 24, "expected_size_mb": 82, "actual_size_mb": 82, "arrival_time": "10:10", "expected_arrival": "10:15", "duplicate_files": 0, "period": EXPECTED_PERIOD},
    "tabel_08": {"expected_files": 96, "found_files": 96, "expected_size_mb": 184, "actual_size_mb": 184, "arrival_time": "10:09", "expected_arrival": "10:15", "duplicate_files": 0, "period": EXPECTED_PERIOD},
    "tabel_09": {"expected_files": 30, "found_files": 30, "expected_size_mb": 13, "actual_size_mb": 13, "arrival_time": "10:08", "expected_arrival": "10:15", "duplicate_files": 0, "period": EXPECTED_PERIOD},
    "tabel_10": {"expected_files": 48, "found_files": 48, "expected_size_mb": 240, "actual_size_mb": 240, "arrival_time": "10:07", "expected_arrival": "10:15", "duplicate_files": 0, "period": "2026-11-10"},
    "tabel_11": {"expected_files": 24, "found_files": 24, "expected_size_mb": 67, "actual_size_mb": 67, "arrival_time": "10:06", "expected_arrival": "10:15", "duplicate_files": 0, "period": EXPECTED_PERIOD},
    "tabel_12": {"expected_files": 24, "found_files": 24, "expected_size_mb": 13, "actual_size_mb": 13, "arrival_time": "10:04", "expected_arrival": "10:15", "duplicate_files": 0, "period": EXPECTED_PERIOD},
}

BASE_QUALITY = {
    "tabel_01": {"duplicate_records": 0},
    "tabel_02": {"duplicate_records": 0},
    "tabel_03": {"duplicate_records": 12},
    "tabel_04": {"duplicate_records": 0},
    "tabel_05": {"duplicate_records": 0},
    "tabel_06": {"duplicate_records": 0},
    "tabel_07": {"duplicate_records": 0},
    "tabel_08": {"duplicate_records": 0},
    "tabel_09": {"duplicate_records": 0},
    "tabel_10": {"duplicate_records": 0},
    "tabel_11": {"duplicate_records": 0},
    "tabel_12": {"duplicate_records": 0},
}

INCIDENTS = [
    {"id": "INC-1042", "table": "tabel_01", "issue": "File server kurang dan delta konsistensi tidak nol", "detail": "2 file tidak ditemukan · CTL-ANR record +247.500 · ANR-BASE record -247.500", "severity": "Kritis", "detected": "10:15", "owner": "Data Operation Engineer", "status": "Baru", "events": 8},
    {"id": "INC-1041", "table": "tabel_03", "issue": "File duplikat dan delta jumlah file / record", "detail": "1 file duplikat · CTL-ANR +2/+4.000 · ANR-BASE -2/-4.000", "severity": "Peringatan", "detected": "10:20", "owner": "Data Engineer", "status": "Diakui", "events": 5},
    {"id": "INC-1040", "table": "tabel_02", "issue": "File datang setelah jadwal feed", "detail": "Tiba 10:27 · jadwal 10:10 · CTL-ANR record +1.200", "severity": "Peringatan", "detected": "10:27", "owner": "System Administrator", "status": "Dalam penanganan", "events": 4},
    {"id": "INC-1039", "table": "tabel_05", "issue": "Ukuran file server berbeda dari baseline", "detail": "16 MB diterima · 18 MB diharapkan", "severity": "Peringatan", "detected": "10:12", "owner": "Data Engineer", "status": "Baru", "events": 1},
    {"id": "INC-1038", "table": "tabel_10", "issue": "Periode file tidak sesuai", "detail": "Periode 2026-11-10 · diharapkan 2026-11-11", "severity": "Peringatan", "detected": "10:07", "owner": "System Administrator", "status": "Baru", "events": 1},
    {"id": "INC-1037", "table": "tabel_07", "issue": "Semua delta kembali nol", "detail": "24 file dan 82.400 record sama pada CTL, ANR, dan BASE", "severity": "Peringatan", "detected": "08:10", "owner": "Data Engineer", "status": "Selesai", "events": 3},
    {"id": "INC-1036", "table": "tabel_08", "issue": "Semua delta kembali nol", "detail": "96 file dan 1.840.000 record sama pada CTL, ANR, dan BASE", "severity": "Peringatan", "detected": "07:45", "owner": "System Administrator", "status": "Selesai", "events": 2},
]

CHECKS = [
    {"table": "tabel_01", "server_status": "Anomali", "delta_ctl_anr_files": 2, "delta_ctl_anr_records": 247500, "delta_anr_base_files": -2, "delta_anr_base_records": -247500, "result": "Selisih", "time": "10:42:08"},
    {"table": "tabel_02", "server_status": "Anomali", "delta_ctl_anr_files": 0, "delta_ctl_anr_records": 1200, "delta_anr_base_files": 0, "delta_anr_base_records": -1200, "result": "Selisih", "time": "10:42:06"},
    {"table": "tabel_03", "server_status": "Anomali", "delta_ctl_anr_files": 2, "delta_ctl_anr_records": 4000, "delta_anr_base_files": -2, "delta_anr_base_records": -4000, "result": "Selisih", "time": "10:42:05"},
    {"table": "tabel_04", "server_status": "Sesuai", "delta_ctl_anr_files": 0, "delta_ctl_anr_records": 0, "delta_anr_base_files": 0, "delta_anr_base_records": 0, "result": "Sesuai", "time": "10:42:04"},
]
ADMIN_SETTINGS = {}


def build_snapshot(table_records, server_checks, base_quality, incidents, checks, expected_period, mode, schedule, updated_label=None):
    active = sum(item["status"] not in ("Selesai", "Ditunda") for item in incidents)
    critical = sum(item["severity"] == "Kritis" and item["status"] not in ("Selesai", "Ditunda") for item in incidents)
    tables = []
    for index, item in enumerate(table_records, start=1):
        table = dict(item)
        server = dict(server_checks[table["name"]])
        server["expected_period"] = expected_period
        server["checksum_match"] = server.get("checksum_match", True)
        server["missing_files"] = max(0, server["expected_files"] - server["found_files"])
        server["issues"] = []
        if server["missing_files"]:
            server["issues"].append("File tidak ditemukan")
        if server["duplicate_files"]:
            server["issues"].append("File duplikat")
        if server["actual_size_mb"] != server["expected_size_mb"]:
            server["issues"].append("Ukuran file berbeda")
        if server["period"] != expected_period:
            server["issues"].append("Periode data berbeda")
        if server.get("checksum_match", True) is False:
            server["issues"].append("Checksum file berbeda")
        if server["arrival_time"] > server["expected_arrival"]:
            server["issues"].append("File terlambat")
        server["status"] = "Sesuai" if not server["issues"] else "Anomali"
        table["server"] = server

        table["control_file"] = {
            "name": "CTL_{}_{}.ctl".format(table["name"], expected_period.replace("-", "")) if "Demo" in mode else None,
            "parsed": item.get("ctl_parsed", True),
            "file_count": table["ctl_files"],
            "record_count": table["ctl_records"],
            "checksum": item.get("ctl_checksum") or ("SIM-CTL-{:04d}".format(index) if "Demo" in mode else None),
            "period": item.get("ctl_period") or expected_period,
        }
        table["anr_metadata"] = {
            "record_count": table["anr_records"],
            "checksum": item.get("anr_checksum") or ("SIM-ANR-{:04d}".format(index) if "Demo" in mode else None),
            "period": item.get("anr_period") or (expected_period if table["anr_files"] is not None else None),
            "parsed": item.get("anr_parsed", table["anr_files"] is not None),
        }
        table["base_quality"] = {
            "duplicate_records": base_quality[table["name"]]["duplicate_records"],
            "period": item.get("base_period") or (expected_period if table["base_files"] is not None else None),
        }
        table["delta_ctl_anr_files"] = None if table["ctl_files"] is None or table["anr_files"] is None else table["ctl_files"] - table["anr_files"]
        table["delta_ctl_anr_records"] = None if table["ctl_records"] is None or table["anr_records"] is None else table["ctl_records"] - table["anr_records"]
        table["delta_anr_base_files"] = None if table["anr_files"] is None or table["base_files"] is None else table["anr_files"] - table["base_files"]
        table["delta_anr_base_records"] = None if table["anr_records"] is None or table["base_records"] is None else table["anr_records"] - table["base_records"]
        if table["ctl_files"] is None or table["ctl_records"] is None:
            table["status"] = "Menunggu CTL"
        elif table["anr_files"] is None or table["anr_records"] is None:
            table["status"] = "Menunggu ANR"
        elif table["base_files"] is None or table["base_records"] is None:
            table["status"] = "Menunggu BASE"
        else:
            deltas = (table["delta_ctl_anr_files"], table["delta_ctl_anr_records"], table["delta_anr_base_files"], table["delta_anr_base_records"])
            table["status"] = "Sesuai" if all(delta == 0 for delta in deltas) else "Selisih"
        tables.append(table)
    compared = [item for item in tables if item["status"] in ("Sesuai", "Selisih")]
    server_issue_tables = [item for item in tables if item["server"]["status"] != "Sesuai"]
    return {
        "title": "Perancangan Implementasi Sistem Alert Monitoring dan Validasi Konsistensi Data Server CTL ANR BASE",
        "updated": updated_label or ("Data contoh statis" if "Demo" in mode else datetime.now().strftime("%H:%M:%S WIB")),
        "mode": mode,
        "schedule": schedule,
        "tables": tables,
        "incidents": incidents,
        "checks": checks,
        "metrics": {
            "totalTables": len(table_records),
            "comparedTables": len(compared),
            "matchingTables": sum(item["status"] == "Sesuai" for item in tables),
            "issueTables": sum(item["status"] == "Selisih" for item in tables),
            "activeAlerts": active,
            "criticalAlerts": critical,
            "serverIssueTables": len(server_issue_tables),
            "missingServerFiles": sum(item["server"]["missing_files"] for item in tables),
            "duplicateServerFiles": sum(item["server"]["duplicate_files"] for item in tables),
            "sizeIssueTables": sum("Ukuran file berbeda" in item["server"]["issues"] for item in tables),
            "periodIssueTables": sum("Periode data berbeda" in item["server"]["issues"] for item in tables),
            "lateFeeds": sum("File terlambat" in item["server"]["issues"] for item in tables),
            "baseDuplicateRecords": sum(item["base_quality"]["duplicate_records"] for item in tables),
            "ctlFiles": sum(item["ctl_files"] or 0 for item in tables),
            "ctlRecords": sum(item["ctl_records"] or 0 for item in tables),
        },
    }


def initial_snapshot():
    return build_snapshot(TABLES, SERVER_CHECKS, BASE_QUALITY, INCIDENTS, CHECKS, EXPECTED_PERIOD, "Demo - data contoh", "Data contoh statis")


def snapshot():
    if database.postgres_enabled():
        return build_snapshot(**database.load_source_data())
    demo_enabled = os.environ.get("MPPL_DEMO_DATA", "false").strip().lower() in ("1", "true", "yes", "on")
    if demo_enabled:
        return initial_snapshot()
    return build_snapshot([], {}, {}, [], [], None, "Menunggu data", "Belum ada sumber data", "Belum ada snapshot")


def validate_ingest_payload(payload):
    if set(payload) - {"batch_id", "period", "tables"}:
        raise ValueError("JSON hanya boleh berisi batch_id, period, dan tables.")
    batch_id = payload.get("batch_id")
    if not isinstance(batch_id, str) or not batch_id.strip() or len(batch_id) > 128:
        raise ValueError("batch_id wajib berupa teks 1-128 karakter.")
    period_value = payload.get("period")
    if not isinstance(period_value, str):
        raise ValueError("period wajib berformat YYYY-MM-DD.")
    try:
        period = date.fromisoformat(period_value)
    except ValueError as error:
        raise ValueError("period wajib berformat YYYY-MM-DD.") from error
    if period.isoformat() != period_value:
        raise ValueError("period wajib berformat YYYY-MM-DD.")

    records = payload.get("tables")
    if not isinstance(records, list) or not records or len(records) > 500:
        raise ValueError("tables wajib berisi 1 sampai 500 tabel.")

    allowed = {
        "name", "domain", "source", "server_expected_files", "server_found_files",
        "server_expected_size_mb", "server_actual_size_mb", "server_arrival_time",
        "server_expected_arrival", "server_duplicate_files", "server_checksum_match",
        "server_period", "ctl_files", "ctl_records", "ctl_checksum", "ctl_parsed",
        "anr_files", "anr_records", "anr_checksum", "anr_period", "anr_parsed",
        "base_files", "base_records", "base_period", "base_duplicate_records", "checked_at",
    }
    required_server = (
        "server_expected_files", "server_found_files", "server_expected_size_mb",
        "server_actual_size_mb", "server_duplicate_files", "server_checksum_match",
    )
    seen = set()
    normalized = []

    def count_value(record, key, *, required=False, limit=9223372036854775807):
        value = record.get(key)
        if value is None and not required:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > limit:
            raise ValueError("{} harus berupa bilangan bulat positif atau nol.".format(key))
        return value

    def date_value(value, key, fallback=None):
        if value is None:
            return fallback
        if not isinstance(value, str):
            raise ValueError("{} harus berformat YYYY-MM-DD.".format(key))
        try:
            parsed = date.fromisoformat(value)
        except ValueError as error:
            raise ValueError("{} harus berformat YYYY-MM-DD.".format(key)) from error
        if parsed.isoformat() != value:
            raise ValueError("{} harus berformat YYYY-MM-DD.".format(key))
        return parsed

    def time_value(record, key):
        value = record.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("{} harus berformat HH:MM atau HH:MM:SS.".format(key))
        try:
            return time.fromisoformat(value)
        except ValueError as error:
            raise ValueError("{} harus berformat HH:MM atau HH:MM:SS.".format(key)) from error

    def boolean_value(record, key, default=False):
        value = record.get(key, default)
        if not isinstance(value, bool):
            raise ValueError("{} harus bernilai true atau false.".format(key))
        return value

    def text_value(record, key, default, limit):
        value = record.get(key, default)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError("{} harus berupa teks 1-{} karakter.".format(key, limit))
        return value.strip()

    for record in records:
        if not isinstance(record, dict) or set(record) - allowed:
            raise ValueError("Setiap item tables harus berupa objek dengan field yang didukung.")
        name = text_value(record, "name", "", 128)
        if name in seen:
            raise ValueError("Nama tabel tidak boleh berulang dalam satu batch.")
        seen.add(name)
        for key in required_server:
            if key not in record:
                raise ValueError("Field {} wajib diisi pada setiap tabel.".format(key))

        item = {
            "name": name,
            "domain": text_value(record, "domain", "Operasional", 100),
            "source": text_value(record, "source", "CTL", 100),
        }
        for key in ("server_expected_files", "server_found_files", "server_duplicate_files"):
            item[key] = count_value(record, key, required=True, limit=2147483647)
        for key in ("server_expected_size_mb", "server_actual_size_mb"):
            item[key] = count_value(record, key, required=True)
        item["server_checksum_match"] = boolean_value(record, "server_checksum_match")
        item["server_period"] = date_value(record.get("server_period"), "server_period", period)
        item["server_arrival_time"] = time_value(record, "server_arrival_time")
        item["server_expected_arrival"] = time_value(record, "server_expected_arrival")

        for key in ("ctl_files", "anr_files", "base_files"):
            item[key] = count_value(record, key, limit=2147483647)
        for key in ("ctl_records", "anr_records", "base_records", "base_duplicate_records"):
            item[key] = count_value(record, key)
        item["ctl_checksum"] = text_value(record, "ctl_checksum", "", 256) if record.get("ctl_checksum") else None
        item["anr_checksum"] = text_value(record, "anr_checksum", "", 256) if record.get("anr_checksum") else None
        item["ctl_parsed"] = boolean_value(record, "ctl_parsed")
        item["anr_parsed"] = boolean_value(record, "anr_parsed")
        item["anr_period"] = date_value(record.get("anr_period"), "anr_period", period if item["anr_files"] is not None else None)
        item["base_period"] = date_value(record.get("base_period"), "base_period", period if item["base_files"] is not None else None)
        item["base_duplicate_records"] = item["base_duplicate_records"] or 0
        item["checked_at"] = time_value(record, "checked_at")
        normalized.append(item)

    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return batch_id.strip(), period, normalized, digest


class MonitoringHandler(BaseHTTPRequestHandler):
    def send_json(self, payload, status=200, headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def session_token(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except Exception:
            return None
        morsel = cookies.get("mppl_session")
        return morsel.value if morsel else None

    def session_user(self):
        token = self.session_token()
        return database.get_session_user(token) if token else None

    def require_role(self, role):
        try:
            user = self.session_user()
        except Exception as error:
            self.send_json({"message": "Database autentikasi tidak tersedia: {}".format(error)}, 503)
            return None
        if not user:
            self.send_json({"message": "Silakan login terlebih dahulu."}, 401)
            return None
        if user["role"] != role:
            self.send_json({"message": "Akun ini tidak memiliki akses ke fitur tersebut."}, 403)
            return None
        return user

    def serve_file(self, file_path):
        if not file_path.is_file():
            self.send_error(404)
            return
        content_type = "text/css; charset=utf-8" if file_path.suffix == ".css" else "text/javascript; charset=utf-8" if file_path.suffix == ".js" else "text/html; charset=utf-8"
        body = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self, max_bytes=65536):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > max_bytes:
            raise ValueError("Ukuran permintaan tidak valid.")
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Isi permintaan bukan JSON yang valid.") from error
        if not isinstance(payload, dict):
            raise ValueError("Isi permintaan harus berupa objek JSON.")
        return payload

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/static/"):
            static_root = (ROOT / "static").resolve()
            file_path = (ROOT / path.lstrip("/")).resolve()
            if static_root not in file_path.parents:
                self.send_error(404)
                return
            self.serve_file(file_path)
            return

        if path == "/api/auth/status":
            try:
                self.send_json({"setup_required": database.user_count() == 0})
            except Exception as error:
                self.send_json({"message": "Database autentikasi tidak tersedia: {}".format(error)}, 503)
            return
        if path == "/api/auth/me":
            try:
                user = self.session_user()
                if not user:
                    self.send_json({"message": "Silakan login terlebih dahulu."}, 401)
                else:
                    self.send_json({"user": user})
            except Exception as error:
                self.send_json({"message": "Database autentikasi tidak tersedia: {}".format(error)}, 503)
            return
        if path == "/api/admin/users":
            if not self.require_role("admin"):
                return
            try:
                self.send_json({"users": database.list_monitoring_users()})
            except Exception as error:
                self.send_json({"message": "Daftar akun tidak dapat dimuat: {}".format(error)}, 503)
            return
        if path == "/api/admin/monitoring-activity":
            if not self.require_role("admin"):
                return
            try:
                self.send_json({"activities": database.list_monitoring_activity()})
            except Exception as error:
                self.send_json({"message": "Aktivitas akun tidak dapat dimuat: {}".format(error)}, 503)
            return
        if path == "/api/admin/settings":
            if not self.require_role("admin"):
                return
            try:
                settings = database.load_admin_settings() if database.postgres_enabled() else ADMIN_SETTINGS
                self.send_json({"settings": settings})
            except Exception as error:
                self.send_json({"message": str(error)}, 503)
            return
        if path == "/api/admin/telegram/status":
            if not self.require_role("admin"):
                return
            self.send_json(telegram_alerts.status())
            return
        if path == "/api/admin/data":
            if not self.require_role("admin"):
                return
            try:
                data = snapshot()
            except Exception as error:
                self.send_json({"message": str(error)}, 503)
                return
            self.send_json(data)
            return
        if path == "/api/monitor/data":
            if not self.require_role("monitoring"):
                return
            try:
                data = snapshot()
            except Exception as error:
                self.send_json({"message": str(error)}, 503)
                return
            data = {key: value for key, value in data.items() if key not in ("checks",)}
            self.send_json(data)
            return

        page_paths = ("/", "/login", "/setup", "/index.html", "/admin", "/admin/", "/monitor", "/monitor/")
        if path not in page_paths:
            self.send_error(404)
            return
        try:
            setup_required = database.user_count() == 0
            user = self.session_user()
        except Exception as error:
            self.send_json({"message": "Database autentikasi tidak tersedia: {}".format(error)}, 503)
            return

        if setup_required:
            if path == "/setup":
                self.serve_file(ROOT / "setup.html")
            else:
                self.redirect("/setup")
            return

        if path == "/setup":
            self.redirect("/login")
            return
        if path == "/login":
            if user:
                self.redirect("/admin" if user["role"] == "admin" else "/monitor")
            else:
                self.serve_file(ROOT / "login.html")
            return
        if not user:
            self.redirect("/login")
            return
        if path in ("/", "/index.html", "/admin", "/admin/"):
            if user["role"] != "admin":
                self.redirect("/monitor")
                return
            self.serve_file(ROOT / "index.html")
            return
        if path in ("/monitor", "/monitor/"):
            if user["role"] != "monitoring":
                self.redirect("/admin")
                return
            try:
                database.record_monitor_activity(user, "dashboard_opened")
            except Exception:
                pass
            self.serve_file(ROOT / "monitor.html")
            return
        self.send_error(404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/ingest/v1/snapshots":
            configured_token = os.environ.get("MPPL_INGEST_TOKEN", "").strip()
            if len(configured_token) < 32:
                self.send_json({"message": "API ingest belum dikonfigurasi."}, 503)
                return
            authorization = self.headers.get("Authorization", "")
            scheme, separator, supplied_token = authorization.partition(" ")
            supplied_token = supplied_token.strip() if separator and scheme.lower() == "bearer" else ""
            if not supplied_token or not hmac.compare_digest(supplied_token, configured_token):
                self.send_json({"message": "Token ingest tidak valid."}, 401)
                return
            if not database.postgres_enabled():
                self.send_json({"message": "PostgreSQL harus aktif untuk menerima snapshot."}, 503)
                return
            try:
                payload = self.read_json(max_bytes=2 * 1024 * 1024)
                batch_id, period, tables, digest = validate_ingest_payload(payload)
                result = database.ingest_snapshot_batch(batch_id, period, tables, digest)
                status = 200 if result["duplicate"] else 201
                message = "Batch sudah pernah diterima." if result["duplicate"] else "Snapshot diterima."
                self.send_json({"message": message, **result}, status)
            except ValueError as error:
                self.send_json({"message": str(error)}, 400)
            except Exception:
                self.send_json({"message": "Snapshot gagal disimpan."}, 503)
            return

        if path == "/api/auth/setup":
            try:
                if database.user_count() != 0:
                    self.send_json({"message": "Setup akun awal sudah selesai."}, 409)
                    return
                payload = self.read_json()
                database.create_initial_users(
                    payload.get("admin_username", ""), payload.get("admin_password", ""),
                    payload.get("monitor_username", ""), payload.get("monitor_password", ""),
                )
                self.send_json({"message": "Akun Admin dan Monitoring berhasil dibuat. Silakan login."}, 201)
            except (ValueError, RuntimeError) as error:
                self.send_json({"message": str(error)}, 400)
            except Exception as error:
                self.send_json({"message": "Setup akun gagal: {}".format(error)}, 503)
            return
        if path == "/api/auth/login":
            try:
                if database.user_count() == 0:
                    self.send_json({"message": "Buat akun Admin dan Monitoring terlebih dahulu.", "setup_required": True}, 409)
                    return
                payload = self.read_json()
                user = database.authenticate_user(payload.get("username", ""), payload.get("password", ""))
                if not user:
                    self.send_json({"message": "Username atau password salah."}, 401)
                    return
                token, max_age = database.create_session(user["id"])
                if user["role"] == "monitoring":
                    try:
                        database.record_monitor_activity(user, "login")
                    except Exception:
                        database.revoke_session(token)
                        raise
                secure_flag = "; Secure" if COOKIE_SECURE else ""
                cookie = "mppl_session={}; HttpOnly; SameSite=Lax; Path=/; Max-Age={}{}".format(token, max_age, secure_flag)
                self.send_json({"message": "Login berhasil.", "role": user["role"], "redirect": "/admin" if user["role"] == "admin" else "/monitor"}, headers={"Set-Cookie": cookie})
            except ValueError as error:
                self.send_json({"message": str(error)}, 400)
            except Exception as error:
                self.send_json({"message": "Login gagal: {}".format(error)}, 503)
            return
        if path == "/api/auth/logout":
            try:
                user = self.session_user()
                if user and user["role"] == "monitoring":
                    database.record_monitor_activity(user, "logout")
                database.revoke_session(self.session_token())
            except Exception:
                pass
            secure_flag = "; Secure" if COOKIE_SECURE else ""
            self.send_json({"message": "Anda sudah logout."}, headers={"Set-Cookie": "mppl_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0{}".format(secure_flag)})
            return

        if path == "/api/monitor/activity":
            user = self.require_role("monitoring")
            if not user:
                return
            try:
                payload = self.read_json()
                action = payload.get("action")
                allowed_actions = {"overview_opened", "tables_opened", "alerts_opened", "manual_refresh", "table_selected"}
                if action not in allowed_actions:
                    raise ValueError("Jenis aktivitas tidak dikenal.")
                details = {}
                if action == "table_selected":
                    table_name = payload.get("table")
                    if not isinstance(table_name, str) or not table_name.strip() or len(table_name) > 100:
                        raise ValueError("Nama tabel tidak valid.")
                    details["table"] = table_name.strip()
                database.record_monitor_activity(user, action, details)
                self.send_json({"message": "Aktivitas tercatat."}, 201)
            except ValueError as error:
                self.send_json({"message": str(error)}, 400)
            except Exception as error:
                self.send_json({"message": "Aktivitas tidak dapat dicatat: {}".format(error)}, 503)
            return

        admin_user = self.require_role("admin")
        if not admin_user:
            return
        if path == "/api/admin/telegram/test":
            if not telegram_alerts.status()["configured"]:
                self.send_json({"message": "Isi TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID di file .env, lalu mulai ulang server."}, 400)
                return
            try:
                telegram_alerts.send_test_message()
                self.send_json({"message": "Pesan tes berhasil dikirim ke Telegram pribadi."})
            except RuntimeError as error:
                self.send_json({"message": str(error)}, 502)
            return
        if path == "/api/admin/telegram/current":
            if not telegram_alerts.status()["configured"]:
                self.send_json({"message": "Isi TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID di file .env, lalu mulai ulang server."}, 400)
                return
            if not database.postgres_enabled():
                self.send_json({"message": "PostgreSQL harus aktif untuk mengirim ringkasan monitoring saat ini."}, 503)
                return
            try:
                issue_count = telegram_report.send_report(snapshot(), alert=False)
                message = "Ringkasan monitoring saat ini dikirim ke Telegram ({} tabel perlu perhatian).".format(issue_count)
                self.send_json({"message": message})
            except RuntimeError as error:
                self.send_json({"message": str(error)}, 502)
            except Exception as error:
                self.send_json({"message": "Data monitoring tidak dapat dikirim: {}".format(error)}, 503)
            return
        if path == "/api/admin/users":
            try:
                payload = self.read_json()
                account = database.create_monitoring_user(
                    payload.get("username"), payload.get("password"), admin_user["username"]
                )
                self.send_json({"message": "Akun Monitoring berhasil dibuat.", "user": account}, 201)
            except ValueError as error:
                self.send_json({"message": str(error)}, 400)
            except Exception as error:
                self.send_json({"message": "Akun tidak dapat dibuat: {}".format(error)}, 503)
            return
        if path == "/api/admin/settings":
            try:
                settings = self.read_json()
                if database.postgres_enabled():
                    database.save_admin_settings(settings)
                    message = "Pengaturan admin tersimpan di PostgreSQL"
                else:
                    ADMIN_SETTINGS.update(settings)
                    message = "Pengaturan tersimpan selama proses server aktif"
                self.send_json({"message": message, "settings": settings})
            except (ValueError, RuntimeError) as error:
                self.send_json({"message": str(error)}, 400)
            return
        if path in ("/api/check", "/api/admin/check"):
            now = datetime.now().strftime("%H:%M:%S")
            current = snapshot()
            if database.postgres_enabled():
                database.record_check_run(current["tables"])
                message = "Rekonsiliasi snapshot selesai dan log tersimpan di PostgreSQL"
            else:
                CHECKS[0:0] = [{
                    "table": table["name"],
                    "server_status": table["server"]["status"],
                    "delta_ctl_anr_files": table["delta_ctl_anr_files"],
                    "delta_ctl_anr_records": table["delta_ctl_anr_records"],
                    "delta_anr_base_files": table["delta_anr_base_files"],
                    "delta_anr_base_records": table["delta_anr_base_records"],
                    "result": table["status"],
                    "time": now,
                } for table in current["tables"]]
                del CHECKS[48:]
                message = "Pemeriksaan manual 12 tabel selesai"
            self.send_json({"message": message, "updated": now + " WIB", "data": snapshot()})
            return

        parts = path.strip("/").split("/")
        admin_alert_path = len(parts) == 5 and parts[:3] == ["api", "admin", "alerts"]
        legacy_alert_path = len(parts) == 4 and parts[:2] == ["api", "alerts"]
        if (admin_alert_path or legacy_alert_path) and parts[-1] in ("ack", "snooze"):
            incident_key = parts[-2]
            status = "Diakui" if parts[-1] == "ack" else "Ditunda"
            if database.postgres_enabled():
                if not database.update_incident_status(incident_key, status):
                    self.send_json({"message": "Insiden tidak ditemukan"}, 404)
                    return
            else:
                incident = next((item for item in INCIDENTS if item["id"] == incident_key), None)
                if not incident:
                    self.send_json({"message": "Insiden tidak ditemukan"}, 404)
                    return
                incident["status"] = status
            self.send_json({"message": "Status insiden diperbarui", "data": snapshot()})
            return
        self.send_error(404)

    def do_PUT(self):
        path = urlparse(self.path).path
        admin_user = self.require_role("admin")
        if not admin_user:
            return
        parts = path.strip("/").split("/")
        if len(parts) != 4 or parts[:3] != ["api", "admin", "users"] or not parts[3].isdigit():
            self.send_error(404)
            return
        try:
            payload = self.read_json()
            account = database.update_monitoring_user(
                int(parts[3]), payload.get("username"), payload.get("password"),
                payload.get("is_active"), admin_user["username"],
            )
            if not account:
                self.send_json({"message": "Akun Monitoring tidak ditemukan."}, 404)
                return
            self.send_json({"message": "Akun Monitoring berhasil diperbarui.", "user": account})
        except ValueError as error:
            self.send_json({"message": str(error)}, 400)
        except Exception as error:
            self.send_json({"message": "Akun tidak dapat diperbarui: {}".format(error)}, 503)

    def do_DELETE(self):
        path = urlparse(self.path).path
        admin_user = self.require_role("admin")
        if not admin_user:
            return
        parts = path.strip("/").split("/")
        if len(parts) != 4 or parts[:3] != ["api", "admin", "users"] or not parts[3].isdigit():
            self.send_error(404)
            return
        try:
            account = database.delete_monitoring_user(int(parts[3]), admin_user["username"])
            if not account:
                self.send_json({"message": "Akun Monitoring tidak ditemukan."}, 404)
                return
            self.send_json({"message": "Akun {} berhasil dihapus.".format(account["username"])})
        except ValueError as error:
            self.send_json({"message": str(error)}, 409)
        except Exception as error:
            self.send_json({"message": "Akun tidak dapat dihapus: {}".format(error)}, 503)

    def log_message(self, _format, *_args):
        pass


if __name__ == "__main__":
    if database.postgres_enabled():
        database.initialize()
    if database.postgres_enabled() and telegram_alerts.status()["configured"]:
        worker = threading.Thread(target=telegram_alerts.run_worker, args=(snapshot,), name="telegram-alert-worker", daemon=True)
        worker.start()
        print("Telegram alert worker aktif; interval {} detik.".format(telegram_alerts.status()["poll_interval_seconds"]))
    print("Server aplikasi tersedia pada {}:{}".format(HOST, PORT))
    ThreadingHTTPServer((HOST, PORT), MonitoringHandler).serve_forever()
