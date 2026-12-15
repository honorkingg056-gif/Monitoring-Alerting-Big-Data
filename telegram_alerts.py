"""Telegram notifications for changes in the stored monitoring status."""

from datetime import datetime, timedelta, timezone
from html import escape
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import hashlib
import json
import os
import threading
import time

import database


_WIB = timezone(timedelta(hours=7))
_HEALTHY_FINGERPRINT = hashlib.sha256(b"[]").hexdigest()
_evaluation_lock = threading.Lock()


def _token():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def _chat_id():
    return os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def _configured():
    return bool(_token() and _chat_id())


def _poll_interval():
    try:
        return max(30, int(os.environ.get("TELEGRAM_POLL_INTERVAL_SECONDS", "60")))
    except (TypeError, ValueError):
        return 60


def status():
    return {
        "configured": _configured(),
        "postgres_active": database.postgres_enabled(),
        "poll_interval_seconds": _poll_interval(),
    }


def _send_message(text):
    token = _token()
    chat_id = _chat_id()
    if not token or not chat_id:
        raise RuntimeError("Isi TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID di file .env, lalu mulai ulang server.")

    url = "https://api.telegram.org/bot{}/sendMessage".format(token)
    body = urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    request = Request(url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    try:
        with urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8")).get("description", "Telegram menolak permintaan.")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            detail = "Telegram menolak permintaan (HTTP {}).".format(error.code)
        raise RuntimeError(detail) from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError("Tidak dapat terhubung ke Telegram. Periksa koneksi internet server.") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError("Respons Telegram tidak dapat dibaca.") from None

    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram gagal mengirim pesan."))


def send_test_message():
    now = datetime.now(_WIB).strftime("%d %b %Y %H:%M:%S WIB")
    _send_message(
        "✅ <b>Telegram alert terhubung</b>\n"
        "Sistem monitoring PostgreSQL berhasil mengirim pesan uji.\n"
        "Waktu: {}".format(escape(now))
    )


def send_current_alert(snapshot):
    """Send the current table summary on demand, even if no state changed."""
    if not _configured():
        raise RuntimeError("Isi TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID di file .env, lalu mulai ulang server.")
    issues = _table_issues(snapshot)
    if issues:
        for message in _alert_messages(snapshot, issues):
            _send_message(message)
    else:
        period = escape(str(snapshot.get("expected_period", "tidak diketahui")))
        timestamp = datetime.now(_WIB).strftime("%d %b %Y %H:%M WIB")
        _send_message(
            "✅ <b>RINGKASAN MONITORING SAAT INI</b>\n"
            "Semua tabel sesuai pada periode {}.\n"
            "Diperiksa: {}".format(period, escape(timestamp))
        )
    return len(issues)


def _number(value):
    if value is None:
        return "menunggu"
    return "{:,}".format(int(value))


def _delta(value):
    if value is None:
        return "menunggu"
    value = int(value)
    if value > 0:
        return "+{:,}".format(value)
    return "{:,}".format(value)


def _table_issues(snapshot):
    issues = []
    for table in snapshot.get("tables", []):
        server = table.get("server", {})
        server_findings = server.get("issues") or []
        deltas = (
            table.get("delta_ctl_anr_files"), table.get("delta_ctl_anr_records"),
            table.get("delta_anr_base_files"), table.get("delta_anr_base_records"),
        )
        if server.get("status") == "Sesuai" and table.get("status") == "Sesuai" and not server_findings:
            continue
        issues.append({
            "name": table.get("name", "(tanpa nama)"),
            "status": table.get("status", "Tidak diketahui"),
            "period": server.get("period"),
            "server_status": server.get("status", "Tidak diketahui"),
            "server_findings": list(server_findings),
            "server_found_files": server.get("found_files"),
            "server_expected_files": server.get("expected_files"),
            "server_actual_size_mb": server.get("actual_size_mb"),
            "server_expected_size_mb": server.get("expected_size_mb"),
            "server_duplicate_files": server.get("duplicate_files"),
            "server_arrival_time": server.get("arrival_time"),
            "server_expected_arrival": server.get("expected_arrival"),
            "server_checksum_match": server.get("checksum_match"),
            "ctl_files": table.get("ctl_files"),
            "ctl_records": table.get("ctl_records"),
            "anr_files": table.get("anr_files"),
            "anr_records": table.get("anr_records"),
            "base_files": table.get("base_files"),
            "base_records": table.get("base_records"),
            "delta_ctl_anr_files": deltas[0],
            "delta_ctl_anr_records": deltas[1],
            "delta_anr_base_files": deltas[2],
            "delta_anr_base_records": deltas[3],
        })
    return issues


def _fingerprint(issues):
    serialized = json.dumps(issues, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _format_issue(issue):
    lines = ["<b>{}</b> - {}".format(escape(str(issue["name"])), escape(str(issue["status"])))]
    complete = 100 if issue["status"] == "Sesuai" and issue["server_status"] == "Sesuai" else 0
    lines.append("Complete: {}%".format(complete))
    if issue["server_findings"]:
        findings = ", ".join(str(item) for item in issue["server_findings"])
        lines.append(
            "Server: {} - {}/{} files, {}/{} MB, {} duplicate(s), arrival {}/{}; {}".format(
                escape(str(issue["server_status"])),
                _number(issue["server_found_files"]), _number(issue["server_expected_files"]),
                _number(issue["server_actual_size_mb"]), _number(issue["server_expected_size_mb"]),
                _number(issue["server_duplicate_files"]),
                escape(str(issue["server_arrival_time"] or "-")),
                escape(str(issue["server_expected_arrival"] or "-")), escape(findings),
            )
        )
    lines.append(
        "CTL: {} file / {} record | ANR: {} file / {} record | BASE: {} file / {} record".format(
            _number(issue["ctl_files"]), _number(issue["ctl_records"]),
            _number(issue["anr_files"]), _number(issue["anr_records"]),
            _number(issue["base_files"]), _number(issue["base_records"]),
        )
    )
    lines.append(
        "Delta CTL-ANR: {} file / {} record".format(
            _delta(issue["delta_ctl_anr_files"]), _delta(issue["delta_ctl_anr_records"])
        )
    )
    lines.append(
        "Delta ANR-BASE: {} file / {} record".format(
            _delta(issue["delta_anr_base_files"]), _delta(issue["delta_anr_base_records"])
        )
    )
    return "\n".join(lines)

def _alert_messages(snapshot, issues):
    period = escape(str(snapshot.get("expected_period", "tidak diketahui")))
    timestamp = datetime.now(_WIB).strftime("%d %b %Y %H:%M WIB")
    prefix = "🚨 <b>DATA MONITORING ALERT</b>\nPeriode: {}\nTerdeteksi: {}\n\n".format(period, escape(timestamp))
    messages = []
    current = prefix
    for issue in issues:
        section = _format_issue(issue) + "\n\n"
        if len(current) + len(section) > 3500 and current != prefix:
            messages.append(current.rstrip())
            current = prefix
        current += section
    if current.strip() != prefix.strip():
        messages.append(current.rstrip())
    return messages


def evaluate_snapshot(snapshot):
    """Send only when the current issue set changes; persist state across restarts."""
    if not _configured() or not database.postgres_enabled():
        return
    with _evaluation_lock:
        issues = _table_issues(snapshot)
        fingerprint = _fingerprint(issues)
        current_period = str(snapshot.get("expected_period", ""))
        previous_period = database.get_notification_state("telegram_report_period")
        if previous_period is None:
            database.save_notification_state("telegram_report_period", current_period)
        elif current_period and previous_period != current_period:
            from telegram_report import send_report
            send_report(snapshot, alert=bool(issues))
            database.save_notification_state("telegram_report_period", current_period)
            database.save_notification_state("telegram_monitoring", fingerprint)
            return

        previous = database.get_notification_state("telegram_monitoring")

        # Establish a baseline on the first run. This avoids sending seeded or
        # pre-existing rows as fresh alerts immediately after configuring a bot.
        if previous is None:
            baseline = fingerprint if not issues else "baseline:" + fingerprint
            database.save_notification_state("telegram_monitoring", baseline)
            return
        if previous.startswith("baseline:"):
            if previous[9:] == fingerprint:
                return
            if not issues:
                database.save_notification_state("telegram_monitoring", fingerprint)
                return
        if previous == fingerprint:
            return

        if issues:
            from telegram_report import send_report
            send_report(snapshot, alert=True)
        elif previous != _HEALTHY_FINGERPRINT:
            period = escape(str(snapshot.get("expected_period", "tidak diketahui")))
            timestamp = datetime.now(_WIB).strftime("%d %b %Y %H:%M WIB")
            _send_message(
                "✅ <b>MONITORING PULIH</b>\n"
                "Semua tabel kembali sesuai pada periode {}.\n"
                "Diperiksa: {}".format(period, escape(timestamp))
            )

        database.save_notification_state("telegram_monitoring", fingerprint)


def run_worker(snapshot_provider):
    """Poll PostgreSQL independently of browser sessions while the Python server runs."""
    interval = _poll_interval()
    while True:
        try:
            evaluate_snapshot(snapshot_provider())
        except Exception as error:
            # Never include the token or request URL in server logs.
            print("Telegram monitoring check failed: {}".format(error))
        time.sleep(interval)

