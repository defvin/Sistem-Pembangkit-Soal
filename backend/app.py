from contextlib import closing
import os
import sqlite3
from functools import wraps

from auth import auth_bp
from dotenv import load_dotenv
from flask import Flask, jsonify, request, session
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from generation_routes import generation_bp
from werkzeug.security import check_password_hash


# -------------------------------------------------------------------
# ENVIRONMENT
# -------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000").strip()
DATABASE_PATH = os.getenv(
    "DATABASE_PATH",
    os.path.join(BASE_DIR, "users.db"),
)

SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise RuntimeError(
        "SECRET_KEY belum diatur di file .env. "
        "Buat secret key acak sebelum menjalankan backend."
    )

# -------------------------------------------------------------------
# FLASK APP
# -------------------------------------------------------------------
app = Flask(__name__)
app.config["SECRET_KEY"] = SECRET_KEY
app.config["DATABASE_PATH"] = DATABASE_PATH
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Untuk pengembangan lokal dengan HTTP. Aktifkan True saat deployment HTTPS.
app.config["SESSION_COOKIE_SECURE"] = (
    os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
)

allowed_origins = {
    "http://localhost:3000",
    "http://127.0.0.1:3000",
}
if FRONTEND_URL:
    allowed_origins.add(FRONTEND_URL.rstrip("/"))

CORS(
    app,
    origins=sorted(allowed_origins),
    supports_credentials=True,
    methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
)
app.register_blueprint(auth_bp)
app.register_blueprint(generation_bp)

# Rate limiter. Penyimpanan memory hanya cocok untuk pengembangan lokal.
limiter = Limiter(
    key_func=get_remote_address,
    app=app,
    storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
    default_limits=["100 per day"],
    headers_enabled=True,
)


# -------------------------------------------------------------------
# DATABASE
# -------------------------------------------------------------------
def get_db_connection():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database():
    """Membuat tabel akun dan riwayat pembangkitan jika belum tersedia."""
    os.makedirs(os.path.dirname(DATABASE_PATH) or BASE_DIR, exist_ok=True)

    with closing(get_db_connection()) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    nama TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS generation_histories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    topic TEXT NOT NULL,
                    question_count INTEGER NOT NULL,
                    difficulty TEXT NOT NULL,
                    bloom_taxonomy TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS generated_questions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    history_id INTEGER NOT NULL,
                    question_number INTEGER NOT NULL,
                    question_text TEXT NOT NULL,
                    answer_key TEXT NOT NULL,
                    explanation TEXT,
                    FOREIGN KEY (history_id)
                        REFERENCES generation_histories(id)
                        ON DELETE CASCADE
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS question_options (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question_id INTEGER NOT NULL,
                    option_label TEXT NOT NULL,
                    option_text TEXT NOT NULL,
                    is_correct INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (question_id)
                        REFERENCES generated_questions(id)
                        ON DELETE CASCADE,
                    UNIQUE(question_id, option_label)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS question_sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question_id INTEGER NOT NULL,
                    chunk_id TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'text',
                    FOREIGN KEY (question_id)
                        REFERENCES generated_questions(id)
                        ON DELETE CASCADE,
                    UNIQUE(question_id, chunk_id)
                )
                """
            )


initialize_database()


# -------------------------------------------------------------------
# AUTHENTICATION HELPERS
# -------------------------------------------------------------------
def login_required(route_function):
    @wraps(route_function)
    def decorated_route(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({
                "authenticated": False,
                "message": "Silakan login terlebih dahulu.",
            }), 401

        return route_function(*args, **kwargs)

    return decorated_route


# -------------------------------------------------------------------
# API: HEALTH CHECK
# -------------------------------------------------------------------
@app.get("/api/health")
@limiter.limit("10 per minute")
def health():
    return jsonify({
        "status": "ok",
        "service": "IPAS Question Generator API",
    })


# -------------------------------------------------------------------
# API: LOGIN
# -------------------------------------------------------------------
@app.post("/api/login")
@limiter.limit("5 per minute")
def login():
    data = request.get_json(silent=True) or {}

    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))

    if not username or not password:
        return jsonify({
            "success": False,
            "message": "Username dan password wajib diisi.",
        }), 400

    with closing(get_db_connection()) as connection:
        user = connection.execute(
            """
            SELECT id, username, password_hash, nama
            FROM users
            WHERE username = ?
            """,
            (username,),
        ).fetchone()

    if user is None or not check_password_hash(
        user["password_hash"], password
    ):
        return jsonify({
            "success": False,
            "message": "Username atau password salah.",
        }), 401

    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["nama"] = user["nama"]

    return jsonify({
        "success": True,
        "message": "Login berhasil.",
        "user": {
            "id": user["id"],
            "username": user["username"],
            "nama": user["nama"],
        },
    }), 200


# -------------------------------------------------------------------
# API: CHECK CURRENT SESSION
# -------------------------------------------------------------------
@app.get("/api/me")
@login_required
@limiter.limit("60 per minute")
def get_current_user():
    return jsonify({
        "authenticated": True,
        "user": {
            "id": session["user_id"],
            "username": session["username"],
            "nama": session["nama"],
        },
    }), 200


# -------------------------------------------------------------------
# API: DASHBOARD STATISTICS
# -------------------------------------------------------------------
@app.get("/api/dashboard/stats")
@login_required
@limiter.limit("60 per minute")
def dashboard_stats():
    user_id = session["user_id"]

    try:
        with closing(get_db_connection()) as connection:
            total_questions = connection.execute(
                """
                SELECT COUNT(q.id) AS total
                FROM generated_questions q
                INNER JOIN generation_histories h
                    ON q.history_id = h.id
                WHERE h.user_id = ?
                """,
                (user_id,),
            ).fetchone()["total"]

            total_histories = connection.execute(
                """
                SELECT COUNT(id) AS total
                FROM generation_histories
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()["total"]

        return jsonify({
            "success": True,
            "data": {
                "total_questions": total_questions,
                "total_histories": total_histories,
            },
        }), 200

    except Exception:
        app.logger.exception("Gagal mengambil statistik dashboard.")

        return jsonify({
            "success": False,
            "message": "Gagal mengambil statistik dashboard.",
        }), 500


# -------------------------------------------------------------------
# API: LOGOUT
# -------------------------------------------------------------------
@app.post("/api/logout")
@login_required
@limiter.limit("20 per minute")
def logout():
    session.clear()

    return jsonify({
        "success": True,
        "message": "Logout berhasil.",
    }), 200


# -------------------------------------------------------------------
# ERROR HANDLERS
# -------------------------------------------------------------------
@app.errorhandler(429)
def rate_limit_error(error):
    return jsonify({
        "error": "RATE_LIMIT_EXCEEDED",
        "message": "Terlalu banyak request. Tunggu sebelum mencoba lagi.",
        "details": getattr(error, "description", None),
    }), 429


@app.errorhandler(413)
def upload_too_large(error):
    return jsonify({
        "error": "REQUEST_TOO_LARGE",
        "message": "Ukuran request terlalu besar.",
    }), 413


# -------------------------------------------------------------------
# RUN
# -------------------------------------------------------------------
if __name__ == "__main__":
    # Development only. Gunakan WSGI server untuk deployment.
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5000")),
        debug=False,
    )