"""Create the local PostgreSQL database and apply the project schema."""

from pathlib import Path
import os
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
DATABASE_NAME = "uas_mppl_monitoring"


def locate_psql():
    discovered = shutil.which("psql")
    if discovered:
        return discovered
    root = Path(r"C:\laragon\bin\postgresql")
    candidates = sorted(root.glob("*/bin/psql.exe"), reverse=True)
    return str(candidates[0]) if candidates else None


def run_psql(psql, database, *arguments, capture=False):
    command = [
        psql, "-X", "-h", os.environ.get("PGHOST", "localhost"),
        "-p", os.environ.get("PGPORT", "5432"),
        "-U", os.environ.get("PGUSER", "postgres"),
        "-d", database, *arguments,
    ]
    return subprocess.run(command, check=True, text=True, capture_output=capture)


def main():
    psql = locate_psql()
    if not psql:
        print("psql tidak ditemukan. Tambahkan PostgreSQL ke PATH atau pastikan PostgreSQL Laragon terpasang.", file=sys.stderr)
        return 1

    existing = run_psql(
        psql, "postgres", "-tAc",
        "SELECT 1 FROM pg_database WHERE datname = 'uas_mppl_monitoring';",
        capture=True,
    ).stdout.strip()
    if existing != "1":
        run_psql(
            psql, "postgres", "-c",
            f"CREATE DATABASE {DATABASE_NAME} ENCODING 'UTF8' TEMPLATE template0;",
        )
    else:
        print(f"Database {DATABASE_NAME} sudah tersedia.")

    run_psql(
        psql, DATABASE_NAME, "-v", "ON_ERROR_STOP=1", "-f", str(ROOT / "postgres" / "schema.sql")
    )

    env_file = ROOT / ".env"
    if not env_file.exists():
        shutil.copyfile(ROOT / ".env.example", env_file)
        print("File .env lokal dibuat. Password tidak disimpan di source code.")

    print(f"Database dan schema siap: {DATABASE_NAME}")
    print("Workspace akan diinisialisasi satu kali saat server.py dijalankan.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
