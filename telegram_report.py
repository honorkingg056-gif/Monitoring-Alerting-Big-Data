"""Render a monitoring snapshot as a Telegram-ready report image."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import json
import os
import uuid

import database
import telegram_alerts


WIB = timezone(timedelta(hours=7))


def _font(ImageFont, size, bold=False):
    files = ["arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold else ["arial.ttf", "DejaVuSans.ttf"]
    candidates = ["C:/Windows/Fonts/{}".format(files[0]), "/usr/share/fonts/truetype/dejavu/{}".format(files[-1])]
    for filename in candidates:
        try:
            return ImageFont.truetype(filename, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _value(value):
    return "" if value is None else "{:,}".format(int(value))


def _period(table, snapshot):
    value = table.get("period") or table.get("control_file", {}).get("period") or table.get("server", {}).get("period") or snapshot.get("expected_period", "")
    if hasattr(value, "isoformat"):
        value = value.isoformat()
    return str(value).replace("-", "")


def _row(table, snapshot):
    ctl_files, anr_files = table.get("ctl_files"), table.get("anr_files")
    ctl_records, anr_records = table.get("ctl_records"), table.get("anr_records")
    base_files, base_records = table.get("base_files"), table.get("base_records")
    deltas = [
        ctl_files - anr_files if ctl_files is not None and anr_files is not None else None,
        ctl_records - anr_records if ctl_records is not None and anr_records is not None else None,
        anr_files - base_files if anr_files is not None and base_files is not None else None,
        anr_records - base_records if anr_records is not None and base_records is not None else None,
    ]
    complete = all(value is not None and value == 0 for value in deltas)
    return [
        _period(table, snapshot), str(table.get("name") or table.get("table_name", "")),
        _value(ctl_files), _value(ctl_records),
        _value(anr_files), _value(anr_records),
        _value(base_files), _value(base_records),
        _value(deltas[0]), _value(deltas[1]), _value(deltas[2]), _value(deltas[3]),
        "100.0" if complete else "0.0",
    ], complete, deltas


def render_report(snapshot, report_rows=None):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as error:
        raise RuntimeError("Pillow belum terpasang. Jalankan: python -m pip install -r requirements.txt") from error

    rows = report_rows or database.load_report_history(17) or snapshot.get("tables", [])
    if not rows:
        raise RuntimeError("Belum ada tabel monitoring untuk dilaporkan.")

    headers = [
        "PERIODE", "FEED\nNAME", "TOTAL_FILE\n(CTL)", "TOTAL_RECORD\n(CTL)",
        "TOTAL_FILE\n(ANR)", "TOTAL_RECORD\n(ANR)", "TOTAL_FILE\n(BASE)", "TOTAL_RECORD\n(BASE)",
        "DELTA FILE\n(CTL-ANR)", "DELTA RECORD\n(CTL-ANR)",
        "DELTA FILE\n(ANR-BASE)", "DELTA RECORD\n(ANR-BASE)", "%\nCOMPLETE",
    ]
    widths = [130, 240, 135, 180, 135, 180, 135, 180, 170, 190, 170, 190, 130]
    margin, title_height, header_height, footer_height = 28, 125, 88, 48
    row_height = min(52, max(24, (8000 - title_height - header_height - footer_height) // len(rows)))
    canvas_width = sum(widths) + margin * 2
    canvas_height = title_height + header_height + row_height * len(rows) + footer_height
    image = Image.new("RGB", (canvas_width, canvas_height), "#F4F7FB")
    draw = ImageDraw.Draw(image)
    title_font = _font(ImageFont, 30, True)
    subtitle_font = _font(ImageFont, 17)
    header_font = _font(ImageFont, 15, True)
    body_font = _font(ImageFont, min(16, max(12, row_height - 18)))
    bold_font = _font(ImageFont, min(16, max(12, row_height - 18)), True)

    names = sorted({str(table.get("name") or table.get("table_name", "")) for table in rows})
    title_detail = names[0] if len(names) == 1 else "{} MONITORED TABLES".format(len(names))
    draw.text((margin, 24), "DATA MONITORING - {}".format(title_detail), font=title_font, fill="#17263C")
    draw.text((margin, 72), datetime.now(WIB).strftime("%A, %d %b %Y %H:%M:%S WIB"), font=subtitle_font, fill="#53657D")

    x, y = margin, title_height
    for header, cell_width in zip(headers, widths):
        draw.rectangle((x, y, x + cell_width, y + header_height), fill="#70ACCC", outline="#8197A8", width=1)
        draw.multiline_text((x + cell_width / 2, y + header_height / 2), header, font=header_font,
                            fill="#101820", anchor="mm", align="center", spacing=2)
        x += cell_width

    y += header_height
    for row_index, table in enumerate(rows):
        values, complete, deltas = _row(table, snapshot)
        x = margin
        for index, (value, cell_width) in enumerate(zip(values, widths)):
            if index in (2, 3, 4, 5, 6, 7):
                fill = "#DDF4F8"
            elif index in (8, 9, 10, 11):
                fill = "#F2F5F8"
            else:
                fill = "#FFFFFF" if row_index % 2 == 0 else "#F9FBFD"
            missing_base = index in (6, 7, 10, 11) and value == ""
            different = index in (8, 9, 10, 11) and deltas[index - 8] not in (None, 0)
            if missing_base:
                fill = "#E96370"
            elif different:
                fill = "#FCE6E7"
            elif index == 12:
                fill = "#DDF3E9" if complete else "#FCE6E7"
            color = "#FFFFFF" if missing_base else "#17263C"
            font = bold_font if index in (1, 12) else body_font
            draw.rectangle((x, y, x + cell_width, y + row_height), fill=fill, outline="#C8D2DC", width=1)
            if index in (0, 1):
                draw.text((x + 10, y + row_height / 2), value, font=font, fill=color, anchor="lm")
            else:
                draw.text((x + cell_width - 10, y + row_height / 2), value, font=font, fill=color, anchor="rm")
            x += cell_width
        y += row_height

    period_count = len({str(table.get("period") or table.get("control_file", {}).get("period") or table.get("server", {}).get("period")) for table in rows})
    draw.text((margin, y + 12), "Source: PostgreSQL | Latest capture per table and period | {} period(s)".format(period_count), font=subtitle_font, fill="#65758A")
    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def _send_photo(image_bytes, caption):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram belum dikonfigurasi di file .env.")

    boundary = "----ParityTelegram{}".format(uuid.uuid4().hex)
    body = bytearray()
    for name, value in (("chat_id", chat_id), ("caption", caption)):
        body.extend(("--{}\r\nContent-Disposition: form-data; name=\"{}\"\r\n\r\n{}\r\n".format(boundary, name, value)).encode("utf-8"))
    body.extend(("--{}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"monitoring-report.png\"\r\nContent-Type: image/png\r\n\r\n".format(boundary)).encode("ascii"))
    body.extend(image_bytes)
    body.extend("\r\n--{}--\r\n".format(boundary).encode("ascii"))
    url = "https://api.telegram.org/bot{}/sendPhoto".format(token)
    request = Request(url, data=bytes(body), headers={"Content-Type": "multipart/form-data; boundary={}".format(boundary)}, method="POST")
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8")).get("description", "Telegram menolak gambar laporan.")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            detail = "Telegram menolak gambar laporan (HTTP {}).".format(error.code)
        raise RuntimeError(detail) from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError("Tidak dapat terhubung ke Telegram. Periksa koneksi internet server.") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError("Respons Telegram tidak dapat dibaca.") from None
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram gagal mengirim gambar laporan."))


def send_report(snapshot, alert=False):
    issues = telegram_alerts._table_issues(snapshot)
    table_count = len(snapshot.get("tables", []))
    report_rows = database.load_report_history(17)
    timestamp = datetime.now(WIB).strftime("%d %b %Y %H:%M WIB")
    title = "ALERT MONITORING" if alert else "RINGKASAN MONITORING SAAT INI"
    if issues:
        names = ", ".join(str(item["name"]) for item in issues[:10])
        detail = "{} tabel perlu perhatian: {}".format(len(issues), names)
    else:
        detail = "Semua tabel sesuai."
    caption = "{}\nPeriode: {} | {} tabel\n{}\nDiperiksa: {}".format(
        title, snapshot.get("expected_period", "-"), table_count, detail, timestamp
    )[:1024]
    _send_photo(render_report(snapshot, report_rows), caption)
    return len(issues)
