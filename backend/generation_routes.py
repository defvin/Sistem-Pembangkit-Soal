from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import sqlite3
from google.genai import errors as genai_errors

from flask import Blueprint, current_app, jsonify, request, session

from services.generation_service import generate_questions
from services.retrieval_service import (
    retrieve_cp_for_chunks,
    retrieve_multimodal,
)


generation_bp = Blueprint("generation", __name__)


def get_db_connection():
    connection = sqlite3.connect(
        current_app.config["DATABASE_PATH"]
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def save_generation_history(user_id, result, chunk_source_map=None):
    """
    Menyimpan riwayat, soal, opsi, dan sumber retrieval
    dalam satu transaksi database lalu menutup koneksi.
    """
    created_at = datetime.now(timezone.utc).isoformat()
    source_map = chunk_source_map or {}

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
                        question["pembahasan_singkat"],
                    ),
                )

                question_id = cursor.lastrowid
                question["id"] = question_id

                for label, option_text in question["opsi"].items():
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

                for chunk_id in question.get("source_chunk_ids", []):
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

            return history_id


@generation_bp.route("/api/check-session", methods=["GET"])
def check_session():
    return jsonify({
        "logged_in": bool(session.get("user_id")),
        "user_id": session.get("user_id"),
    }), 200


@generation_bp.route("/api/generate", methods=["POST"])
def generate():
    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "success": False,
            "message": "Sesi login tidak ditemukan. Silakan login kembali.",
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Request harus menggunakan format JSON.",
        }), 400

    topic = data.get("topic")
    number_of_questions = data.get("number_of_questions")
    difficulty = data.get("difficulty")
    bloom_taxonomy = data.get("bloom_taxonomy")

    if not isinstance(topic, str) or not topic.strip():
        return jsonify({
            "success": False,
            "message": "Topik materi wajib diisi.",
        }), 400

    if (
        isinstance(number_of_questions, bool)
        or not isinstance(number_of_questions, int)
        or number_of_questions < 1
        or number_of_questions > 20
    ):
        return jsonify({
            "success": False,
            "message": "Jumlah soal harus berupa angka 1 sampai 20.",
        }), 400

    if difficulty not in ["mudah", "sedang", "sulit"]:
        return jsonify({
            "success": False,
            "message": "Tingkat kesulitan tidak valid.",
        }), 400

    if bloom_taxonomy not in ["C1", "C2", "C3", "C4", "C5", "C6"]:
        return jsonify({
            "success": False,
            "message": "Taksonomi Bloom tidak valid.",
        }), 400

    try:
        clean_topic = topic.strip()

        multimodal = retrieve_multimodal(query=clean_topic, top_k=5)
        retrieved_chunks = multimodal["chunks"]
        cp_chunks = [multimodal["cp"]] if multimodal["cp"] else []

        if not retrieved_chunks:
            return jsonify({
                "success": False,
                "message": "Materi yang sesuai tidak ditemukan.",
            }), 404

        all_context_chunks = retrieved_chunks + cp_chunks
        chunk_source_map = {
            chunk["id"]: chunk.get("source_type", "text")
            for chunk in all_context_chunks
            if chunk.get("id")
        }

        result = generate_questions(
            topic=clean_topic,
            number_of_questions=number_of_questions,
            difficulty=difficulty,
            bloom_taxonomy=bloom_taxonomy,
            retrieved_chunks=retrieved_chunks,
            cp_chunks=cp_chunks,
        )

        history_id = save_generation_history(
            user_id=user_id,
            result=result,
            chunk_source_map=chunk_source_map,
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
        return jsonify({
            "success": False,
            "message": str(error),
        }), 422
    except genai_errors.ServerError:
            current_app.logger.warning("Gemini overload setelah retry.")
            return jsonify({
                "success": False,
                "message": "Layanan AI sedang sibuk. Silakan coba lagi beberapa saat.",
            }), 503
    except Exception:
        current_app.logger.exception(
            "Terjadi kesalahan saat proses pembangkitan soal."
        )
        return jsonify({
            "success": False,
            "message": "Terjadi kesalahan pada server saat membuat atau menyimpan soal.",
        }), 500


@generation_bp.route("/api/history", methods=["GET"])
def get_history():
    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "success": False,
            "message": "Silakan login terlebih dahulu.",
        }), 401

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
        return jsonify({
            "success": False,
            "message": "Gagal mengambil riwayat pembangkitan soal.",
        }), 500


@generation_bp.route("/api/history/<int:history_id>", methods=["GET"])
def get_history_detail(history_id):
    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "success": False,
            "message": "Silakan login terlebih dahulu.",
        }), 401

    try:
        with closing(get_db_connection()) as connection:
            history = connection.execute(
                """
                SELECT *
                FROM generation_histories
                WHERE id = ? AND user_id = ?
                """,
                (history_id, user_id),
            ).fetchone()

            if history is None:
                return jsonify({
                    "success": False,
                    "message": "Riwayat tidak ditemukan.",
                }), 404

            questions = connection.execute(
                """
                SELECT *
                FROM generated_questions
                WHERE history_id = ?
                ORDER BY question_number ASC
                """,
                (history_id,),
            ).fetchall()

            if not questions:
                history_data = dict(history)
                history_data["questions"] = []
                return jsonify({
                    "success": True,
                    "data": history_data,
                }), 200

            question_ids = [row["id"] for row in questions]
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

        options_by_q = defaultdict(dict)
        for row in options_rows:
            options_by_q[row["question_id"]][row["option_label"]] = row["option_text"]

        sources_by_q = defaultdict(list)
        for row in sources_rows:
            sources_by_q[row["question_id"]].append({
                "chunk_id": row["chunk_id"],
                "source_type": row["source_type"],
            })

        result_questions = []
        for question in questions:
            qid = question["id"]
            result_questions.append({
                "nomor": question["question_number"],
                "pertanyaan": question["question_text"],
                "opsi": options_by_q[qid],
                "kunci_jawaban": question["answer_key"],
                "pembahasan_singkat": question["explanation"],
                "source_chunk_ids": [
                    s["chunk_id"] for s in sources_by_q[qid]
                ],
                "sources": sources_by_q[qid],
            })

        history_data = dict(history)
        history_data["questions"] = result_questions

        return jsonify({
            "success": True,
            "data": history_data,
        }), 200

    except Exception:
        current_app.logger.exception("Gagal mengambil detail riwayat.")
        return jsonify({
            "success": False,
            "message": "Gagal mengambil detail riwayat.",
        }), 500


@generation_bp.route("/api/history/<int:history_id>", methods=["DELETE"])
def delete_history(history_id):
    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "success": False,
            "message": "Silakan login terlebih dahulu.",
        }), 401

    try:
        with closing(get_db_connection()) as connection:
            with connection:
                # Pastikan riwayat benar-benar milik pengguna
                history = connection.execute(
                    """
                    SELECT id
                    FROM generation_histories
                    WHERE id = ? AND user_id = ?
                    """,
                    (history_id, user_id),
                ).fetchone()

                if history is None:
                    return jsonify({
                        "success": False,
                        "message": "Riwayat tidak ditemukan atau Anda tidak memiliki akses.",
                    }), 404

                # Ambil seluruh ID soal dalam riwayat
                questions = connection.execute(
                    """
                    SELECT id
                    FROM generated_questions
                    WHERE history_id = ?
                    """,
                    (history_id,),
                ).fetchall()

                question_ids = [row["id"] for row in questions]

                # Hapus opsi dan sumber setiap soal
                if question_ids:
                    placeholders = ", ".join(
                        "?" for _ in question_ids
                    )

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

                # Hapus seluruh soal dalam riwayat
                connection.execute(
                    """
                    DELETE FROM generated_questions
                    WHERE history_id = ?
                    """,
                    (history_id,),
                )

                # Hapus riwayat utama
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
        current_app.logger.exception(
            "Gagal menghapus riwayat pembangkitan soal."
        )

        return jsonify({
            "success": False,
            "message": "Terjadi kesalahan pada server saat menghapus riwayat.",
        }), 500

@generation_bp.route("/api/questions/<int:question_id>", methods=["DELETE"])
def delete_question(question_id):
    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "success": False,
            "message": "Silakan login terlebih dahulu.",
        }), 401

    try:
        with closing(get_db_connection()) as connection:
            with connection:
                question = connection.execute(
                    """
                    SELECT q.id, q.history_id
                    FROM generated_questions q
                    JOIN generation_histories h ON q.history_id = h.id
                    WHERE q.id = ? AND h.user_id = ?
                    """,
                    (question_id, user_id),
                ).fetchone()

                if question is None:
                    return jsonify({
                        "success": False,
                        "message": "Soal tidak ditemukan atau Anda tidak memiliki akses.",
                    }), 404

                history_id = question["history_id"]

                connection.execute(
                    "DELETE FROM question_options WHERE question_id = ?",
                    (question_id,),
                )
                connection.execute(
                    "DELETE FROM question_sources WHERE question_id = ?",
                    (question_id,),
                )
                connection.execute(
                    "DELETE FROM generated_questions WHERE id = ?",
                    (question_id,),
                )

                remaining = connection.execute(
                    "SELECT COUNT(*) AS total FROM generated_questions WHERE history_id = ?",
                    (history_id,),
                ).fetchone()["total"]

                if remaining == 0:
                    connection.execute(
                        "DELETE FROM generation_histories WHERE id = ?",
                        (history_id,),
                    )
                else:
                    connection.execute(
                        "UPDATE generation_histories SET question_count = ? WHERE id = ?",
                        (remaining, history_id),
                    )

        return jsonify({
            "success": True,
            "message": "Soal berhasil dihapus dari database.",
        }), 200

    except Exception:
        current_app.logger.exception("Gagal menghapus soal.")
        return jsonify({
            "success": False,
            "message": "Terjadi kesalahan pada server saat menghapus soal.",
        }), 500
