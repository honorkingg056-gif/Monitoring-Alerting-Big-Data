# Admin Server Data — Sistem Alert CTL, ANR, dan BASE

Aplikasi Python ini berfungsi sebagai **Admin/server lokal** dan pusat penyimpanan PostgreSQL. Aplikasi menyediakan dua role login dengan halaman terpisah: Admin untuk mengelola server dan fitur operasional, serta Monitoring untuk melihat dashboard baca-saja.

## Arsitektur

- Database lokal: `uas_mppl_monitoring` pada `localhost:5432`, user default `postgres`.
- Schema PostgreSQL menyimpan workspace, tabel terpantau, snapshot Server/CTL/ANR/BASE, insiden, riwayat pemeriksaan, aturan admin, akun, sesi, aktivitas Monitoring, dan audit.
- Halaman login tersedia di `/login`; halaman Admin di `/admin`; dashboard Monitoring di `/monitor`.
- Setup pertama kali di `/setup` membuat akun Admin dan Monitoring sekaligus. Setup hanya aktif saat database belum memiliki akun.
- `/api/admin/*` hanya dapat digunakan oleh akun Admin. `/api/monitor/data` hanya dapat digunakan oleh akun Monitoring.
- Menu **Monitoring Accounts** memungkinkan Admin menambah, mengubah username/password/status, dan menghapus akun Monitoring. Akun aktif terakhir tidak dapat dinonaktifkan atau dihapus.
- Riwayat Monitoring mencatat login/logout, pembukaan dashboard/tabel/alert, refresh manual, dan tabel yang dipilih. Perubahan akun oleh Admin tersimpan pada audit.
- Password disimpan dengan PBKDF2-HMAC-SHA256 dan salt acak; sesi disimpan sebagai hash token di PostgreSQL. Cookie sesi memakai HttpOnly dan SameSite=Lax.
- Server default bind ke `127.0.0.1` untuk penggunaan lokal; `HOST` dan `PORT` dapat diatur melalui environment variable untuk deployment.

Data contoh 12 tabel hanya dimasukkan jika `MPPL_DEMO_DATA=true`. Nilai default-nya `false`, jadi instalasi baru mulai kosong dan tidak menampilkan data contoh seolah-olah data operasional. Database lama yang sudah terisi seed dari versi sebelumnya akan ditandai sebagai data contoh; barisnya tidak dihapus.

## Menyiapkan PostgreSQL

Detail koneksi lokal diambil dari konfigurasi yang diberikan: host `localhost`, port `5432`, dan user `postgres`. Password tidak disimpan di kode atau `.env.example`.

```powershell
python setup_database.py
```

Perintah tersebut membuat database `uas_mppl_monitoring` jika belum ada, memasang schema, dan menyalin `.env.example` menjadi `.env` jika file lokal belum tersedia. Jika PostgreSQL meminta password, gunakan konfigurasi autentikasi lokal atau variabel environment `PGPASSWORD` pada terminal.

Pasang driver Python pada virtual environment proyek:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Jalankan server aplikasi:

```powershell
.\.venv\Scripts\python.exe server.py
```

Buka `http://127.0.0.1:8000`. Pada penggunaan pertama, buat username dan password untuk kedua role di halaman setup. Setelah itu, login akan mengarahkan akun Admin ke `/admin` dan akun Monitoring ke `/monitor`.

Username terdiri dari 3–32 karakter (huruf, angka, titik, garis bawah, atau minus) dan password minimal 10 karakter. Tidak ada password default. Setup akun awal hanya dapat dilakukan sekali. Akun Monitoring selanjutnya dikelola dari menu **Monitoring Accounts**; penggantian akun Admin dilakukan melalui administrasi PostgreSQL.

Jika password Admin terlupa, password lama tidak dapat ditampilkan karena database hanya menyimpan hash. Reset secara lokal dari PowerShell di folder proyek:

```powershell
.\.venv\Scripts\python.exe reset_admin_password.py
```

Utilitas tersebut menampilkan username Admin yang tersedia, meminta password baru secara tersembunyi, mencabut sesi yang masih aktif, dan mencatat reset di audit. Password tidak dimasukkan sebagai argumen command dan tidak disimpan ke file.

## Telegram personal alerts

Python server can send monitoring alerts to a private Telegram chat without an Admin or Monitoring page being open.

1. Buat bot lewat `@BotFather` atau gunakan bot yang sudah dimiliki, lalu masukkan token API bot ke `TELEGRAM_BOT_TOKEN` di `.env`. Token ini rahasia dan jangan dibagikan.
2. Dari akun Telegram pribadi yang akan menerima alert, buka chat dengan bot tersebut lalu kirim `/start`. Username bot saja belum cukup untuk menentukan chat pribadi penerima.
3. Jalankan `python telegram_setup.py`. Script menampilkan chat ID dari percakapan pribadi yang sudah mengirim pesan ke bot. Salin ID akunmu ke `TELEGRAM_CHAT_ID` di `.env`.
4. Pasang dependency terbaru dengan `python -m pip install -r requirements.txt`, mulai ulang `server.py`, login sebagai Admin, buka **Rules & Notifications**, lalu pilih **Uji notifikasi** untuk memeriksa koneksi atau **Send current report image** untuk mengirim laporan tabel saat ini.

Background worker memeriksa status yang tersimpan di PostgreSQL setiap `TELEGRAM_POLL_INTERVAL_SECONDS` (default 60 detik). Worker mengirim gambar laporan saat periode baru masuk atau status/delta berubah, lalu mengirim pesan pemulihan ketika semua pemeriksaan kembali sesuai. Pemeriksaan pertama hanya menjadi baseline agar insiden lama atau data awal tidak langsung dikirim sebagai alert baru. Komputer/server, proses Python, PostgreSQL, dan koneksi internet harus tetap aktif.

Worker Telegram membaca data dari PostgreSQL; ia tidak mengambil file atau menjalankan proses ANR/Hive. Agar perubahan sumber data terpantau otomatis, proses/konektor sumber harus memperbarui data monitoring di PostgreSQL.

## Batas implementasi

PostgreSQL menjadi penyimpanan pusat untuk data aplikasi dan log Admin. Worker Telegram memantau perubahan status yang sudah tersimpan. Endpoint ingest tersedia untuk menerima snapshot yang sudah dinormalisasi, tetapi konektor pembaca Control File, ANR/Hive, lokasi file atau SFTP belum tersedia. Endpoint ini tidak memberi akses ke sistem Telkomsel dan tidak membuat data resmi dengan sendirinya.

## Deploy ke Railway

1. Buat service PostgreSQL khusus untuk proyek ini dan service aplikasi Python dari repository.
2. Set **Start Command** ke `python server.py`.
3. Atur variables aplikasi: `DATA_BACKEND=postgres`, `DATABASE_URL=${{Postgres.DATABASE_URL}}` (sesuaikan `Postgres` dengan nama service database), `HOST=0.0.0.0`, `COOKIE_SECURE=true`, dan `MPPL_DEMO_DATA=false`. Railway menyediakan `PORT`; jangan menggantinya dengan port lokal.
4. Buat `MPPL_INGEST_TOKEN` yang acak jika endpoint ingest akan dipakai. Jangan menaruh token atau password di Git.
5. Setelah deploy pertama, buka `/setup` untuk membuat akun Admin dan Monitoring. Setup terkunci setelah akun awal dibuat.

Gunakan database terpisah dari aplikasi lain. `server.py` menerapkan schema monitoring saat start. Aplikasi tetap hanya menampilkan data yang dikirim melalui PostgreSQL/API ingest; deployment belum menyediakan konektor CTL/ANR/Hive. Pertahankan satu replica selama worker Telegram berjalan agar tidak mengirim alert berulang.

## Snapshot ingest API

Endpoint `POST /api/ingest/v1/snapshots` menerima batch JSON melalui header `Authorization: Bearer <MPPL_INGEST_TOKEN>`. Buat token acak minimal 32 karakter dengan `python -c "import secrets; print(secrets.token_urlsafe(48))"`, lalu pasang nilainya sebagai environment variable pada server dan konektor. Jangan simpan token ke Git atau membagikannya melalui chat. Endpoint hanya aktif jika token dan PostgreSQL sudah dikonfigurasi.

Kontrak payload:

- `batch_id`: ID unik untuk satu pengiriman; pengiriman ulang dengan isi sama bersifat idempoten.
- `period`: periode data `YYYY-MM-DD`.
- `tables`: 1-500 item dengan `name`, opsional `domain` dan `source`, lalu nilai `server_*`, `ctl_*`, `anr_*`, `base_*`, dan `checked_at` sesuai nama kolom snapshot pada `postgres/schema.sql`.
- Setiap tabel wajib menyertakan `server_expected_files`, `server_found_files`, `server_expected_size_mb`, `server_actual_size_mb`, `server_duplicate_files`, dan boolean `server_checksum_match`. Jumlah file/record boleh `null` jika belum tersedia. Periode dan jam memakai format ISO (`YYYY-MM-DD` dan `HH:MM` atau `HH:MM:SS`).

Setiap batch dicatat di audit, dan ID batch yang sama tidak membuat snapshot ganda. Dashboard menampilkan waktu penerimaan terakhir dari PostgreSQL; menerima batch akan mengubah mode workspace menjadi `Live - API ingest`. Data yang dikirim tetap perlu dihitung oleh adapter sumber yang disetujui dan memiliki akses resmi. Untuk Telkomsel, pemilik CTL/ANR/Hive perlu menyediakan cara akses yang diizinkan, definisi tabel/periode, dan contoh struktur yang sudah disanitasi. Jangan kirim data pelanggan, credential, atau isi file internal untuk menyusun adapter. Server saat ini hanya bind ke `127.0.0.1`; jalankan konektor di host yang sama. Akses jarak jauh memerlukan rancangan jaringan privat dan HTTPS yang disetujui.
