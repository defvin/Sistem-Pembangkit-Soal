
import sqlite3
import os
from getpass import getpass
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "users.db")


def create_user():
    print("=== Membuat Akun Guru ===")

    username = input("Username: ").strip()
    password = getpass("Password: ")

    if not username or not password:
        print("Semua data wajib diisi.")
        return

    password_hash = generate_password_hash(password)

    conn = sqlite3.connect(DATABASE)

    try:
        conn.execute(
            """
            INSERT INTO users (username, password_hash)
            VALUES (?, ?)
            """,
            (username, password_hash)
        )

        conn.commit()
        print("Akun guru berhasil dibuat.")

    except sqlite3.IntegrityError:
        print("Username sudah digunakan.")

    finally:
        conn.close()


if __name__ == "__main__":
    create_user()
