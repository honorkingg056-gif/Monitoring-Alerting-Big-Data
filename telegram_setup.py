"""Find the private chat ID that has sent a message to the configured bot."""

from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen
import json
import os
import database


def main():
    database.load_environment()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Isi TELEGRAM_BOT_TOKEN di file .env terlebih dahulu.")
        return 1

    url = "https://api.telegram.org/bot{}/getUpdates?{}".format(
        token, urlencode({"limit": 100, "timeout": 0, "allowed_updates": json.dumps(["message", "edited_message"])})
    )
    try:
        with urlopen(url, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8")).get("description", "Telegram menolak permintaan.")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            detail = "Telegram menolak permintaan (HTTP {}).".format(error.code)
        print("Tidak dapat membaca update bot: {}".format(detail))
        return 1
    except (URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        print("Tidak dapat terhubung ke Telegram. Periksa koneksi internet server.")
        return 1

    if not result.get("ok"):
        print("Telegram gagal membaca update bot: {}".format(result.get("description", "respons tidak dikenal")))
        return 1

    chats = {}
    for update in result.get("result", []):
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private" or chat.get("id") is None:
            continue
        label = " ".join(part for part in (chat.get("first_name", ""), chat.get("last_name", "")) if part)
        if not label:
            label = chat.get("username") or "Telegram user"
        chats[str(chat["id"])] = {"label": label, "username": chat.get("username", "")}

    if not chats:
        print("Belum ada chat pribadi yang mengirim pesan ke bot.")
        print("Buka bot Telegram milikmu, kirim /start, lalu jalankan script ini lagi.")
        return 1

    print("Chat pribadi yang ditemukan:")
    for chat_id, chat in chats.items():
        username = " (@{})".format(chat["username"]) if chat["username"] else ""
        print("  {}{}  ->  TELEGRAM_CHAT_ID={}".format(chat["label"], username, chat_id))
    print("Salin chat ID akunmu ke file .env, lalu mulai ulang server Python.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
