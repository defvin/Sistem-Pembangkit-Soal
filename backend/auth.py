import os
import sqlite3

from flask import Blueprint, request, jsonify, session
from werkzeug.security import check_password_hash

auth_bp = Blueprint("auth", __name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "users.db")


def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


@auth_bp.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}

    username = data.get("username", "").strip()
    password = data.get("password", "")

    if not username or not password:
        return jsonify({
            "success": False,
            "message": "Username dan password wajib diisi."
        }), 400

    conn = get_db_connection()

    try:
        user = conn.execute(
            """
            SELECT id, username, password_hash
            FROM users
            WHERE username = ?
            """,
            (username,)
        ).fetchone()
    finally:
        conn.close()

    if not user or not check_password_hash(
        user["password_hash"], password
    ):
        return jsonify({
            "success": False,
            "message": "Username atau password salah."
        }), 401

    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["nama"] = user["username"]  # Assuming 'nama' is the same as 'username' for now

    return jsonify({
        "success": True,
        "message": "Login berhasil.",
        "user": {
            "id": user["id"],
            "username": user["username"],
            "nama": user["username"]
        }
    }), 200


@auth_bp.route("/api/me", methods=["GET"])
def get_current_user():
    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Belum login."
        }), 401

    return jsonify({
        "success": True,
        "user": {
            "id": session["user_id"],
            "username": session["username"],
            "nama": session["username"]  # Assuming 'nama' is the same as 'username' for now
        }
    }), 200


@auth_bp.route("/api/logout", methods=["POST"])
def logout():
    session.clear()

    return jsonify({
        "success": True,
        "message": "Logout berhasil."
    }), 200

