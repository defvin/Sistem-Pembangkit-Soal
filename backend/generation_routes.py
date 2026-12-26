from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import sqlite3

from flask import Blueprint, current_app, jsonify, request, session

from config import RETRIEVAL_TOP_K
from services.generation_service import generate_questions
from services.retrieval_service import retrieve_multimodal

generation_bp = Blueprint("generation", __name__)

VALID_DIFFICULTIES = {"mudah", "sedang", "sulit"}
VALID_BLOOM = {"C1", "C2", "C3", "C4", "C5", "C6"}
REQUIRED_QUESTION_FIELDS = ("nomor", "pertanyaan", "opsi", "kunci_jawaban")


def get_db_connection():
    connection = sqlite3.connect(current_app.config["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def error_response(message, status_code):
    return jsonify({"success": False, "message": message}), status_code


def get_logged_in_user():
    return session.get("user_id")


def normalize_source_map(chunks):
    source_map = {}
    for chunk in chunks or []:
        chunk_id = chunk.get("id")
        if chunk_id is None:
            continue

        metadata = chunk.get("metadata") or {}
        source_type = str(
            chunk.get("source_type")
            or metadata.get("source_type")
            or metadata.get("modality")
            or metadata.get("doc_type")
            or "text"
        ).lower()

        if source_type in {"image", "gambar"}:
            source_type = "visual"
        elif source_type == "capaian_pembelajaran":
            source_type = "cp"

        source_map[str(chunk_id)] = source_type
    return source_map


def save_generation_history(user_id, result, chunk_source_map=None):
    created_at = datetime.now(timezone.utc).isoformat()
    source_map = chunk_source_map or {}
    saved_questions = []

    with closing(get_db_connection()) as connection:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO generation_histories (
                    user_id, topic, question_count, difficulty, bloom_taxonomy, created_at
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
                q_cursor = connection.execute(
                    """
                    INSERT INTO generated_questions (
                        history_id, question_number, question_text, answer_key, explanation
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
                question_id = q_cursor.lastrowid
                saved_questions.append({"nomor": question["nomor"], "database_id": question_id})

                options = question.get("opsi")
                if not isinstance(options, dict) or not options:
                    raise ValueError(f"Opsi soal nomor {question['nomor']} tidak valid.")

                for label, option_text in options.items():
                    connection.execute(
                        """
                        INSERT INTO question_options (
                            question_id, option_label, option_text, is_correct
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

                source_chunk_ids = question.get("source_chunk_ids", [])
                if isinstance(source_chunk_ids, list):
                    unique_source_ids = list(
                        dict.fromkeys(
                            str(chunk_id).strip()
                            for chunk_id in source_chunk_ids
                            if chunk_id is not None and str(chunk_id).strip()
                        )
                    )
                    for chunk_id in unique_source_ids:
                        connection.execute(
                            """
                            INSERT INTO question_sources (question_id, chunk_id, source_type)
                            VALUES (?, ?, ?)
                            """,
                            (question_id, chunk_id, source_map.get(chunk_id, "text")),
                        )

    return history_id, saved_questions


def _delete_questions_children(connection, question_ids):
    if not question_ids:
        return
    placeholders = ", ".join("?" for _ in question_ids)
    connection.execute(
        f"DELETE FROM question_options WHERE question_id IN ({placeholders})",
        question_ids,
    )
    connection.execute(
        f"DELETE FROM question_sources WHERE question_id IN ({placeholders})",
        question_ids,
    )


@generation_bp.route("/api/check-session", methods=["GET"])
def check_session():
    user_id = get_logged_in_user()
    return jsonify({"logged_in": bool(user_id), "user_id": user_id}), 200


@generation_bp.route("/api/generate", methods=["POST"])
def generate():
    user_id = get_logged_in_user()
    if not user_id:
        return error_response("Sesi login tidak ditemukan. Silakan login kembali.", 401)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("Request harus menggunakan format JSON.", 400)

    topic = data.get("topic")
    number_of_questions = data.get("number_of_questions")
    difficulty = data.get("difficulty")
    bloom_taxonomy = data.get("bloom_taxonomy")
    strict_count = bool(data.get("strict_count", True))

    if not isinstance(topic, str) or not topic.strip():
        return error_response("Topik materi wajib diisi.", 400)
    if (
        isinstance(number_of_questions, bool)
        or not isinstance(number_of_questions, int)
        or not 1 <= number_of_questions <= 20
    ):
        return error_response("Jumlah soal harus berupa angka 1 sampai 20.", 400)
    if difficulty not in VALID_DIFFICULTIES:
        return error_response("Tingkat kesulitan tidak valid.", 400)
    if bloom_taxonomy not in VALID_BLOOM:
        return error_response("Taksonomi Bloom tidak valid.", 400)

    clean_topic = topic.strip()

    try:
        multimodal = retrieve_multimodal(query=clean_topic, top_k=RETRIEVAL_TOP_K)
        retrieved_chunks = multimodal.get("chunks") or []
        cp_chunk = multimodal.get("cp")
        cp_chunks = [cp_chunk] if cp_chunk else []

        if not retrieved_chunks:
            return error_response(
                "Materi yang sesuai tidak ditemukan. Silakan periksa kembali topik yang dimasukkan.",
                404,
            )

        chunk_source_map = normalize_source_map(retrieved_chunks + cp_chunks)

        result = generate_questions(
            topic=clean_topic,
            number_of_questions=number_of_questions,
            difficulty=difficulty,
            bloom_taxonomy=bloom_taxonomy,
            retrieved_chunks=retrieved_chunks,
            cp_chunks=cp_chunks,
            strict_count=strict_count,
        )

        questions = result.get("questions") if isinstance(result, dict) else None
        if not isinstance(questions, list) or not questions:
            raise ValueError("Model tidak menghasilkan soal yang valid.")

        for index, question in enumerate(questions, start=1):
            if not isinstance(question, dict):
                raise ValueError(f"Format soal nomor {index} tidak valid.")
            missing = [f for f in REQUIRED_QUESTION_FIELDS if f not in question]
            if missing:
                raise ValueError(
                    f"Soal nomor {index} tidak memiliki field: {', '.join(missing)}"
                )

        history_id, saved_questions = save_generation_history(
            user_id=user_id,
            result=result,
            chunk_source_map=chunk_source_map,
        )

        db_id_by_number = {item["nomor"]: item["database_id"] for item in saved_questions}
        for question in questions:
            question["database_id"] = db_id_by_number.get(question["nomor"])

        return jsonify(
            {
                "success": True,
                "message": "Soal berhasil dibuat dan disimpan.",
                "history_id": history_id,
                "is_complete": result.get("is_complete", len(questions) == number_of_questions),
                "warning": result.get("warning"),
                "retrieved_chunks": retrieved_chunks,
                "cp_chunks": cp_chunks,
                "data": result,
            }
        ), 200

    except ValueError as error:
        current_app.logger.warning("Validasi hasil generate gagal: %s", error)
        return error_response(str(error), 422)
    except RuntimeError as error:
        current_app.logger.warning("Generation LLM gagal: %s", error)
        return error_response(str(error), 502)
    except MemoryError:
        current_app.logger.exception("Kehabisan memori saat proses generation.")
        return error_response(
            "Memori tidak mencukupi untuk membuat soal. Kurangi jumlah soal atau coba lagi.",
            503,
        )
    except Exception:
        current_app.logger.exception("Kesalahan saat proses pembangkitan soal.")
        return error_response(
            "Terjadi kesalahan pada server saat membuat atau menyimpan soal.",
            500,
        )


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
                    h.id, h.topic, h.question_count, h.difficulty, h.bloom_taxonomy, h.created_at,
                    COUNT(q.id) AS generated_count
                FROM generation_histories h
                LEFT JOIN generated_questions q ON q.history_id = h.id
                WHERE h.user_id = ?
                GROUP BY h.id
                ORDER BY h.created_at DESC
                LIMIT 50
                """,
                (user_id,),
            ).fetchall()

        return jsonify({"success": True, "data": [dict(row) for row in histories]}), 200
    except Exception:
        current_app.logger.exception("Gagal mengambil daftar riwayat.")
        return error_response("Gagal mengambil riwayat pembangkitan soal.", 500)


@generation_bp.route("/api/history/<int:history_id>", methods=["GET"])
def get_history_detail(history_id):
    user_id = get_logged_in_user()
    if not user_id:
        return error_response("Silakan login terlebih dahulu.", 401)

    try:
        with closing(get_db_connection()) as connection:
            history = connection.execute(
                "SELECT * FROM generation_histories WHERE id = ? AND user_id = ?",
                (history_id, user_id),
            ).fetchone()
            if history is None:
                return error_response("Riwayat tidak ditemukan.", 404)

            questions = connection.execute(
                """
                SELECT * FROM generated_questions
                WHERE history_id = ?
                ORDER BY question_number ASC
                """,
                (history_id,),
            ).fetchall()

            question_ids = [row["id"] for row in questions]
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
            options_by_question[row["question_id"]][row["option_label"]] = row["option_text"]

        sources_by_question = defaultdict(list)
        for row in sources_rows:
            sources_by_question[row["question_id"]].append(
                {"chunk_id": row["chunk_id"], "source_type": row["source_type"]}
            )

        result_questions = []
        for question in questions:
            qid = question["id"]
            q_sources = sources_by_question[qid]
            result_questions.append(
                {
                    "id": qid,
                    "database_id": qid,
                    "nomor": question["question_number"],
                    "pertanyaan": question["question_text"],
                    "opsi": options_by_question[qid],
                    "kunci_jawaban": question["answer_key"],
                    "pembahasan_singkat": question["explanation"],
                    "source_chunk_ids": [src["chunk_id"] for src in q_sources],
                    "sources": q_sources,
                }
            )

        history_data = dict(history)
        history_data["questions"] = result_questions
        return jsonify({"success": True, "data": history_data}), 200
    except Exception:
        current_app.logger.exception("Gagal mengambil detail riwayat.")
        return error_response("Gagal mengambil detail riwayat.", 500)


@generation_bp.route("/api/history/<int:history_id>", methods=["DELETE"])
def delete_history(history_id):
    user_id = get_logged_in_user()
    if not user_id:
        return error_response("Silakan login terlebih dahulu.", 401)

    try:
        with closing(get_db_connection()) as connection:
            with connection:
                history = connection.execute(
                    "SELECT id FROM generation_histories WHERE id = ? AND user_id = ?",
                    (history_id, user_id),
                ).fetchone()
                if history is None:
                    return error_response(
                        "Riwayat tidak ditemukan atau Anda tidak memiliki akses.", 404
                    )

                question_ids = [
                    row["id"]
                    for row in connection.execute(
                        "SELECT id FROM generated_questions WHERE history_id = ?",
                        (history_id,),
                    ).fetchall()
                ]
                _delete_questions_children(connection, question_ids)
                connection.execute(
                    "DELETE FROM generated_questions WHERE history_id = ?",
                    (history_id,),
                )
                connection.execute(
                    "DELETE FROM generation_histories WHERE id = ? AND user_id = ?",
                    (history_id, user_id),
                )

        return jsonify(
            {
                "success": True,
                "message": "Riwayat dan seluruh soal berhasil dihapus.",
                "history_id": history_id,
            }
        ), 200
    except Exception:
        current_app.logger.exception("Gagal menghapus riwayat.")
        return error_response("Terjadi kesalahan pada server saat menghapus riwayat.", 500)


@generation_bp.route("/api/questions/<int:question_id>", methods=["DELETE"])
def delete_question(question_id):
    user_id = get_logged_in_user()
    if not user_id:
        return error_response("Silakan login terlebih dahulu.", 401)

    try:
        with closing(get_db_connection()) as connection:
            with connection:
                question = connection.execute(
                    """
                    SELECT q.id, q.history_id
                    FROM generated_questions q
                    INNER JOIN generation_histories h ON h.id = q.history_id
                    WHERE q.id = ? AND h.user_id = ?
                    """,
                    (question_id, user_id),
                ).fetchone()
                if question is None:
                    return error_response(
                        "Soal tidak ditemukan atau Anda tidak memiliki akses.", 404
                    )

                history_id = question["history_id"]
                _delete_questions_children(connection, [question_id])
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
                        "DELETE FROM generation_histories WHERE id = ? AND user_id = ?",
                        (history_id, user_id),
                    )

        return jsonify(
            {
                "success": True,
                "message": "Soal berhasil dihapus.",
                "question_id": question_id,
                "history_id": history_id,
                "remaining_questions": remaining,
            }
        ), 200
    except Exception:
        current_app.logger.exception("Gagal menghapus soal.")
        return error_response("Terjadi kesalahan pada server saat menghapus soal.", 500)