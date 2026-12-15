"""Reset an Admin password locally without displaying or storing the new password."""

import getpass
import hmac
import sys

import database


def main():
    database.load_environment(database.ROOT / ".env")
    try:
        with database.connect() as connection:
            admins = connection.execute(
                "SELECT username FROM app_users WHERE role = 'admin' AND is_active = TRUE ORDER BY username"
            ).fetchall()
        if not admins:
            print("Tidak ada akun Admin aktif. Pastikan setup selesai atau minta Admin lain mengaktifkannya.")
            return 1

        print("Akun Admin:")
        for admin in admins:
            print("- {}".format(admin["username"]))
        username = input("Username Admin yang akan direset: ").strip()
        password = getpass.getpass("Password baru (minimal 10 karakter): ")
        confirmation = getpass.getpass("Ulangi password baru: ")
        if not hmac.compare_digest(password, confirmation):
            print("Password tidak sama. Tidak ada perubahan.")
            return 1

        reset_username = database.reset_admin_password(username, password)
        print("Password Admin {} berhasil direset. Login kembali dengan password baru.".format(reset_username))
        return 0
    except (ValueError, RuntimeError) as error:
        print("Reset gagal: {}".format(error))
        return 1
    except Exception as error:
        print("Reset gagal karena database tidak dapat diakses: {}".format(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
