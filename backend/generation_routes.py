from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import sqlite3

from google.genai import errors as genai_errors
from flask import Blueprint, current_app, jsonify, request, session

from services.generation_service import generate_questions
from services.retrieval_service import retrieve_multimodal


generation_bp = Blueprint("generation", __name__)


# =========================================================
# DATABASE
# =========================================================

def get_db_connection():
    """Membuat koneksi database SQLite."""
    connection = sqlite3.connect(
        current_app.config["DATABASE_PATH"]
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# =========================================================
# HELPER
# =========================================================

def error_response(message, status_code):
    return jsonify({
        "success": False,
        "message": message,
    }), status_code


def get_logged_in_user():
    return session.get("user_id")


def normalize_source_map(chunks):
    """
    Membuat pemetaan ID chunk ke jenis sumber.
    Nilai source_type yang digunakan: text, visual, atau cp.
    """
    source_map = {}

    for chunk in chunks or []:
        chunk_id = chunk.get("id")
        source_type = chunk.get("source_type", "text")

        if chunk_id is not None:
            source_map[str(chunk_id)] = source_type

    return source_map


# =========================================================
# SIMPAN RIWAYAT DAN SOAL
# =========================================================

def save_generation_history(user_id, result, chunk_source_map=None):
    """
    Menyimpan riwayat, soal, opsi, dan referensi sumber.

    Mengembalikan:
        history_id: ID riwayat di database
        saved_questions: daftar nomor soal dan ID soal database
    """
    created_at = datetime.now(timezone.utc).isoformat()
    source_map = chunk_source_map or {}
    saved_questions = []

    with closing(get_db_connection()) as connection:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO generation_histories (
                    user_id,
                    topic,
                    question_count,
                    difficulty,
                    bloom_taxonomy,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    result["topic"],
                    result["requested_count"],
                    result["difficulty"],
                    result["bloom_taxonomy"],
                    created_at,
                ),
            )

            history_id = cursor.lastrowid

            for question in result["questions"]:
                cursor = connection.execute(
                    """
                    INSERT INTO generated_questions (
                        history_id,
                        question_number,
                        question_text,
                        answer_key,
                        explanation
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        history_id,
                        question["nomor"],
                        question["pertanyaan"],
                        question["kunci_jawaban"],
                        question.get("pembahasan_singkat", ""),
                    ),
                )

                # Ini adalah ID primary key dari tabel generated_questions,
                # bukan nomor urut soal yang dibuat oleh model.
                question_id = cursor.lastrowid

                saved_questions.append({
                    "nomor": question["nomor"],
                    "database_id": question_id,
                })

                # Simpan opsi jawaban.
                options = question.get("opsi", {})

                for label, option_text in options.items():
                    connection.execute(
                        """
                        INSERT INTO question_options (
                            question_id,
                            option_label,
                            option_text,
                            is_correct
                        )
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            question_id,
                            label,
                            option_text,
                            int(label == question["kunci_jawaban"]),
                        ),
                    )

                # Simpan referensi chunk sumber yang dikembalikan
                # oleh generation_service untuk masing-masing soal.
                source_chunk_ids = question.get("source_chunk_ids", [])

                if isinstance(source_chunk_ids, list):
                    unique_source_ids = list(dict.fromkeys(
                        str(chunk_id)
                        for chunk_id in source_chunk_ids
                        if chunk_id is not None and str(chunk_id).strip()
                    ))

                    for chunk_id in unique_source_ids:
                        source_type = source_map.get(chunk_id, "text")

                        connection.execute(
                            """
                            INSERT INTO question_sources (
                                question_id,
                                chunk_id,
                                source_type
                            )
                            VALUES (?, ?, ?)
                            """,
                            (
                                question_id,
                                chunk_id,
                                source_type,
                            ),
                        )

    # PENTING: ID soal database dikembalikan ke endpoint generate.
    return history_id, saved_questions


# =========================================================
# CEK SESSION
# =========================================================

@generation_bp.route("/api/check-session", methods=["GET"])
def check_session():
    user_id = get_logged_in_user()

    return jsonify({
        "logged_in": bool(user_id),
        "user_id": user_id,
    }), 200


# =========================================================
# GENERATE SOAL
# =========================================================

@generation_bp.route("/api/generate", methods=["POST"])
def generate():
    user_id = get_logged_in_user()

    if not user_id:
        return error_response(
            "Sesi login tidak ditemukan. Silakan login kembali.",
            401,
        )

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "Request harus menggunakan format JSON.",
            400,
        )

    topic = data.get("topic")
    number_of_questions = data.get("number_of_questions")
    difficulty = data.get("difficulty")
    bloom_taxonomy = data.get("bloom_taxonomy")

    # Validasi input.
    if not isinstance(topic, str) or not topic.strip():
        return error_response("Topik materi wajib diisi.", 400)

    if (
        isinstance(number_of_questions, bool)
        or not isinstance(number_of_questions, int)
        or not 1 <= number_of_questions <= 20
    ):
        return error_response(
            "Jumlah soal harus berupa angka 1 sampai 20.",
            400,
        )

    if difficulty not in ["mudah", "sedang", "sulit"]:
        return error_response("Tingkat kesulitan tidak valid.", 400)

    if bloom_taxonomy not in ["C1", "C2", "C3", "C4", "C5", "C6"]:
        return error_response("Taksonomi Bloom tidak valid.", 400)

    clean_topic = topic.strip()

    try:
        # 1. Retrieval Multimodal RAG.
        multimodal = retrieve_multimodal(
            query=clean_topic,
            top_k=5,
        )

        retrieved_chunks = multimodal.get("chunks", []) or []
        cp_chunk = multimodal.get("cp")
        cp_chunks = [cp_chunk] if cp_chunk else []

        if not retrieved_chunks:
            return error_response(
                "Materi yang sesuai tidak ditemukan. "
                "Silakan periksa kembali topik yang dimasukkan.",
                404,
            )

        # 2. Buat pemetaan ID chunk ke jenis sumber.
        all_context_chunks = retrieved_chunks + cp_chunks
        chunk_source_map = normalize_source_map(all_context_chunks)

        # 3. Generate soal menggunakan LLM.
        result = generate_questions(
            topic=clean_topic,
            number_of_questions=number_of_questions,
            difficulty=difficulty,
            bloom_taxonomy=bloom_taxonomy,
            retrieved_chunks=retrieved_chunks,
            cp_chunks=cp_chunks,
        )

        if not isinstance(result, dict):
            raise ValueError("Format hasil pembangkitan soal tidak valid.")

        questions = result.get("questions")

        if not isinstance(questions, list) or not questions:
            raise ValueError("Model tidak menghasilkan soal yang valid.")

        # Pastikan setiap soal memiliki struktur minimum sebelum disimpan.
        for index, question in enumerate(questions, start=1):
            if not isinstance(question, dict):
                raise ValueError(f"Format soal nomor {index} tidak valid.")

            required_fields = [
                "nomor",
                "pertanyaan",
                "opsi",
                "kunci_jawaban",
            ]

            missing_fields = [
                field for field in required_fields
                if field not in question
            ]

            if missing_fields:
                raise ValueError(
                    f"Soal nomor {index} tidak memiliki field: "
                    + ", ".join(missing_fields)
                )

        # 4. Simpan riwayat dan soal.
        # Fungsi ini mengembalikan ID riwayat dan ID soal dari database.
        history_id, saved_questions = save_generation_history(
            user_id=user_id,
            result=result,
            chunk_source_map=chunk_source_map,
        )

        # 5. Tempelkan ID primary key database pada masing-masing soal.
        # Jangan gunakan nomor soal sebagai ID untuk proses DELETE.
        database_id_by_number = {
            str(item["nomor"]): item["database_id"]
            for item in saved_questions
        }

        for question in result["questions"]:
            question["database_id"] = database_id_by_number.get(
                str(question["nomor"])
            )

        return jsonify({
            "success": True,
            "message": "Soal berhasil dibuat dan disimpan.",
            "history_id": history_id,
            "retrieved_chunks": retrieved_chunks,
            "cp_chunks": cp_chunks,
            "data": result,
        }), 200

    except ValueError as error:
        current_app.logger.warning(
            "Validasi hasil generate gagal: %s",
            str(error),
        )
        return error_response(str(error), 422)

    except genai_errors.ServerError:
        current_app.logger.exception(
            "Server Gemini mengalami gangguan saat generate."
        )
        return error_response(
            "Layanan AI sedang sibuk. Silakan coba lagi beberapa saat.",
            503,
        )

    except Exception:
        current_app.logger.exception(
            "Terjadi kesalahan saat proses pembangkitan soal."
        )
        return error_response(
            "Terjadi kesalahan pada server saat membuat atau menyimpan soal.",
            500,
        )


# =========================================================
# DAFTAR RIWAYAT
# =========================================================

@generation_bp.route("/api/history", methods=["GET"])
def get_history():
    user_id = get_logged_in_user()

    if not user_id:
        return error_response("Silakan login terlebih dahulu.", 401)

    try:
        with closing(get_db_connection()) as connection:
            histories = connection.execute(
                """
                SELECT
                    h.id,
                    h.topic,
                    h.question_count,
                    h.difficulty,
                    h.bloom_taxonomy,
                    h.created_at,
                    COUNT(q.id) AS generated_count
                FROM generation_histories h
                LEFT JOIN generated_questions q
                    ON q.history_id = h.id
                WHERE h.user_id = ?
                GROUP BY h.id
                ORDER BY h.created_at DESC
                LIMIT 50
                """,
                (user_id,),
            ).fetchall()

        return jsonify({
            "success": True,
            "data": [dict(row) for row in histories],
        }), 200

    except Exception:
        current_app.logger.exception("Gagal mengambil daftar riwayat.")
        return error_response(
            "Gagal mengambil riwayat pembangkitan soal.",
            500,
        )


# =========================================================
# DETAIL RIWAYAT
# =========================================================

@generation_bp.route("/api/history/<int:history_id>", methods=["GET"])
def get_history_detail(history_id):
    user_id = get_logged_in_user()

    if not user_id:
        return error_response("Silakan login terlebih dahulu.", 401)

    try:
        with closing(get_db_connection()) as connection:
            # Pastikan riwayat merupakan milik pengguna yang login.
            history = connection.execute(
                """
                SELECT *
                FROM generation_histories
                WHERE id = ? AND user_id = ?
                """,
                (history_id, user_id),
            ).fetchone()

            if history is None:
                return error_response("Riwayat tidak ditemukan.", 404)

            questions = connection.execute(
                """
                SELECT *
                FROM generated_questions
                WHERE history_id = ?
                ORDER BY question_number ASC
                """,
                (history_id,),
            ).fetchall()

            question_ids = [question["id"] for question in questions]
            options_rows = []
            sources_rows = []

            if question_ids:
                placeholders = ", ".join("?" for _ in question_ids)

                options_rows = connection.execute(
                    f"""
                    SELECT question_id, option_label, option_text
                    FROM question_options
                    WHERE question_id IN ({placeholders})
                    ORDER BY option_label ASC
                    """,
                    question_ids,
                ).fetchall()

                sources_rows = connection.execute(
                    f"""
                    SELECT question_id, chunk_id, source_type
                    FROM question_sources
                    WHERE question_id IN ({placeholders})
                    ORDER BY id ASC
                    """,
                    question_ids,
                ).fetchall()

        options_by_question = defaultdict(dict)
        for row in options_rows:
            options_by_question[row["question_id"]][
                row["option_label"]
            ] = row["option_text"]

        sources_by_question = defaultdict(list)
        for row in sources_rows:
            sources_by_question[row["question_id"]].append({
                "chunk_id": row["chunk_id"],
                "source_type": row["source_type"],
            })

        result_questions = []

        for question in questions:
            question_id = question["id"]
            question_sources = sources_by_question[question_id]

            result_questions.append({
                "id": question_id,
                "database_id": question_id,
                "nomor": question["question_number"],
                "pertanyaan": question["question_text"],
                "opsi": options_by_question[question_id],
                "kunci_jawaban": question["answer_key"],
                "pembahasan_singkat": question["explanation"],
                "source_chunk_ids": [
                    source["chunk_id"] for source in question_sources
                ],
                "sources": question_sources,
            })

        history_data = dict(history)
        history_data["questions"] = result_questions

        return jsonify({
            "success": True,
            "data": history_data,
        }), 200

    except Exception:
        current_app.logger.exception("Gagal mengambil detail riwayat.")
        return error_response("Gagal mengambil detail riwayat.", 500)


# =========================================================
# HAPUS SELURUH RIWAYAT
# =========================================================

@generation_bp.route("/api/history/<int:history_id>", methods=["DELETE"])
def delete_history(history_id):
    user_id = get_logged_in_user()

    if not user_id:
        return error_response("Silakan login terlebih dahulu.", 401)

    try:
        with closing(get_db_connection()) as connection:
            with connection:
                history = connection.execute(
                    """
                    SELECT id
                    FROM generation_histories
                    WHERE id = ? AND user_id = ?
                    """,
                    (history_id, user_id),
                ).fetchone()

                if history is None:
                    return error_response(
                        "Riwayat tidak ditemukan atau Anda tidak memiliki akses.",
                        404,
                    )

                question_rows = connection.execute(
                    """
                    SELECT id
                    FROM generated_questions
                    WHERE history_id = ?
                    """,
                    (history_id,),
                ).fetchall()

                question_ids = [row["id"] for row in question_rows]

                if question_ids:
                    placeholders = ", ".join("?" for _ in question_ids)

                    connection.execute(
                        f"""
                        DELETE FROM question_options
                        WHERE question_id IN ({placeholders})
                        """,
                        question_ids,
                    )

                    connection.execute(
                        f"""
                        DELETE FROM question_sources
                        WHERE question_id IN ({placeholders})
                        """,
                        question_ids,
                    )

                connection.execute(
                    """
                    DELETE FROM generated_questions
                    WHERE history_id = ?
                    """,
                    (history_id,),
                )

                connection.execute(
                    """
                    DELETE FROM generation_histories
                    WHERE id = ? AND user_id = ?
                    """,
                    (history_id, user_id),
                )

        return jsonify({
            "success": True,
            "message": "Riwayat dan seluruh soal berhasil dihapus.",
            "history_id": history_id,
        }), 200

    except Exception:
        current_app.logger.exception("Gagal menghapus riwayat.")
        return error_response(
            "Terjadi kesalahan pada server saat menghapus riwayat.",
            500,
        )


# =========================================================
# HAPUS SATU SOAL
# =========================================================

@generation_bp.route("/api/questions/<int:question_id>", methods=["DELETE"])
def delete_question(question_id):
    user_id = get_logged_in_user()

    if not user_id:
        return error_response("Silakan login terlebih dahulu.", 401)

    try:
        with closing(get_db_connection()) as connection:
            with connection:
                # Cari berdasarkan primary key soal di database,
                # sekaligus pastikan soal milik pengguna yang login.
                question = connection.execute(
                    """
                    SELECT
                        q.id,
                        q.history_id
                    FROM generated_questions q
                    INNER JOIN generation_histories h
                        ON h.id = q.history_id
                    WHERE q.id = ? AND h.user_id = ?
                    """,
                    (question_id, user_id),
                ).fetchone()

                if question is None:
                    return error_response(
                        "Soal tidak ditemukan atau Anda tidak memiliki akses.",
                        404,
                    )

                history_id = question["history_id"]

                # Hapus data turunan terlebih dahulu.
                connection.execute(
                    """
                    DELETE FROM question_options
                    WHERE question_id = ?
                    """,
                    (question_id,),
                )

                connection.execute(
                    """
                    DELETE FROM question_sources
                    WHERE question_id = ?
                    """,
                    (question_id,),
                )

                # Hapus soal utama.
                connection.execute(
                    """
                    DELETE FROM generated_questions
                    WHERE id = ?
                    """,
                    (question_id,),
                )

                # Hitung soal yang masih tersimpan dalam riwayat.
                remaining = connection.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM generated_questions
                    WHERE history_id = ?
                    """,
                    (history_id,),
                ).fetchone()["total"]

                if remaining == 0:
                    # Jika tidak ada soal tersisa, hapus riwayatnya.
                    connection.execute(
                        """
                        DELETE FROM generation_histories
                        WHERE id = ? AND user_id = ?
                        """,
                        (history_id, user_id),
                    )
                else:
                    # Perbarui jumlah soal pada riwayat.
                    connection.execute(
                        """
                        UPDATE generation_histories
                        SET question_count = ?
                        WHERE id = ? AND user_id = ?
                        """,
                        (remaining, history_id, user_id),
                    )

        return jsonify({
            "success": True,
            "message": "Soal berhasil dihapus.",
            "question_id": question_id,
            "history_id": history_id,
            "remaining_questions": remaining,
        }), 200

    except Exception:
        current_app.logger.exception("Gagal menghapus soal.")
        return error_response(
            "Terjadi kesalahan pada server saat menghapus soal.",
            500,
        )
