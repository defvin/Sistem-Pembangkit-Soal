import json
import logging
import re
import torch

from config import (
    LLM_DO_SAMPLE,
    LLM_ENABLE_THINKING,
    LLM_MAX_NEW_TOKENS,
    LLM_MODEL,
    LLM_REPETITION_PENALTY,
    LLM_TEMPERATURE,
    LLM_TOP_P,
)
from qwen_model import model, tokenizer

logger = logging.getLogger(__name__)

VALID_DIFFICULTIES = {"mudah", "sedang", "sulit"}
VALID_BLOOM = {"C1", "C2", "C3", "C4", "C5", "C6"}
VALID_OPTIONS = {"A", "B", "C", "D"}
QUESTION_KEYS = ("questions", "soal", "items")
REQUIRED_QUESTION_FIELDS = (
    "nomor",
    "pertanyaan",
    "opsi",
    "kunci_jawaban",
    "pembahasan_singkat",
    "source_chunk_ids",
)

SYSTEM_PROMPT = """
Kamu adalah penyusun soal pilihan ganda IPAS kelas V SD berbasis Multimodal RAG
(sumber TEKS, VISUAL, dan acuan Capaian Pembelajaran / CP).

Aturan sumber:
- Gunakan hanya fakta eksplisit dari TEKS dan VISUAL. Jangan mengarang atau menambah pengetahuan luar.
- Perlakukan CP sebagai acuan kompetensi, bukan pengganti fakta materi.
- Abaikan informasi yang bertentangan atau ambigu.
- Isi source_chunk_ids hanya dengan ID chunk yang valid dari konteks (prioritaskan ID materi; CP hanya jika mendasari kompetensi).

Aturan soal:
- Satu jawaban benar (A, B, C, atau D), pengecoh masuk akal namun salah menurut konteks, bahasa sesuai kelas V SD.
- Setiap soal menguji aspek yang berbeda dan tidak duplikat.
- Sesuaikan dengan tingkat kesulitan dan Taksonomi Bloom (mis. C1 fokus pada ingatan/fakta/istilah).
- Jika konteks tidak mencukupi jumlah yang diminta, kurangi jumlah soal daripada mengarang.
""".strip()


def _call_qwen_local(system_prompt: str, user_prompt: str) -> str:
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    prompt = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=LLM_ENABLE_THINKING,
    )

    inputs = tokenizer(prompt, return_tensors="pt").to(model.device)

    generation_config = {
        "max_new_tokens": LLM_MAX_NEW_TOKENS,
        "repetition_penalty": LLM_REPETITION_PENALTY,
        "eos_token_id": tokenizer.eos_token_id,
        "pad_token_id": tokenizer.pad_token_id,
        "do_sample": bool(LLM_DO_SAMPLE),
    }
    if LLM_DO_SAMPLE:
        generation_config.update(
            {
                "temperature": LLM_TEMPERATURE,
                "top_p": LLM_TOP_P,
            }
        )

    with torch.inference_mode():
        outputs = model.generate(**inputs, **generation_config)

    generated_tokens = outputs[0, inputs["input_ids"].shape[1] :]
    generated_text = tokenizer.decode(
        generated_tokens, skip_special_tokens=True
    ).strip()

    if not generated_text:
        raise RuntimeError("Qwen3 tidak menghasilkan output.")

    return generated_text


def _extract_questions_list(payload: object) -> list | None:
    if not isinstance(payload, dict):
        return None

    for key in QUESTION_KEYS:
        value = payload.get(key)
        if isinstance(value, list) and value:
            return value

    for wrapper_key in ("data", "result"):
        nested = payload.get(wrapper_key)
        if isinstance(nested, dict):
            nested_list = _extract_questions_list(nested)
            if nested_list:
                return nested_list

    return None


def _parse_qwen_json(generated_text: str) -> dict:
    if not isinstance(generated_text, str) or not generated_text.strip():
        raise ValueError("Output Qwen3 kosong.")

    text = re.sub(r"<think>.*?</think>", "", generated_text, flags=re.DOTALL).strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text).strip()

    decoder = json.JSONDecoder()
    fallback_dict: dict | None = None

    for index, char in enumerate(text):
        if char not in ("{", "["):
            continue

        try:
            parsed, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue

        if isinstance(parsed, list) and parsed and all(isinstance(item, dict) for item in parsed):
            if "pertanyaan" in parsed[0] or "opsi" in parsed[0]:
                return {"questions": parsed}

        if isinstance(parsed, dict):
            questions = _extract_questions_list(parsed)
            if questions:
                normalized = dict(parsed)
                normalized["questions"] = questions
                return normalized

            if fallback_dict is None:
                fallback_dict = parsed

    logger.error(
        "Output mentah Qwen3 (maksimal 5000 karakter): %s",
        generated_text[:5000],
    )
    if fallback_dict is not None:
        logger.error("Keys JSON terdeteksi: %s", list(fallback_dict.keys()))

    raise ValueError(
        "Qwen3 tidak menghasilkan JSON dengan array questions yang valid."
    )


def _get_chunk_metadata(chunk: dict) -> dict:
    metadata = chunk.get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def _get_chunk_id(chunk: dict) -> str:
    chunk_id = chunk.get("id")
    if chunk_id is None or not str(chunk_id).strip():
        raise ValueError("Ditemukan chunk tanpa ID yang valid.")
    return str(chunk_id).strip()


def _format_source_type(chunk: dict, metadata: dict) -> str:
    source_type = (
        chunk.get("source_type")
        or metadata.get("source_type")
        or metadata.get("modality")
        or metadata.get("doc_type")
        or "text"
    )
    normalized = str(source_type).lower()

    if normalized in {"visual", "image", "gambar"}:
        return "VISUAL (deskripsi gambar, diagram, atau tabel)"
    if normalized in {"cp", "capaian_pembelajaran"}:
        return "CP (Capaian Pembelajaran)"
    return "TEKS (materi tulisan)"


def _format_chunks_block(
    chunks: list[dict],
    collected_ids: set[str],
    prefix: str,
) -> str:
    if not chunks:
        return "Tidak tersedia."

    parts = []
    for index, chunk in enumerate(chunks, start=1):
        chunk_id = _get_chunk_id(chunk)
        metadata = _get_chunk_metadata(chunk)

        content = chunk.get("content")
        if content is None:
            content = metadata.get("text", "")

        if not isinstance(content, str) or not content.strip():
            logger.warning("Chunk %s memiliki konten kosong.", chunk_id)
            continue

        chapter = chunk.get("chapter") or metadata.get("chapter") or "-"
        topic = (
            metadata.get("topic")
            or metadata.get("topic_main")
            or metadata.get("topic_title")
            or "-"
        )
        page = metadata.get("page") or metadata.get("book_page") or "-"
        source_label = _format_source_type(chunk, metadata)
        visual_description = (
            metadata.get("visual_type")
            or metadata.get("caption")
            or metadata.get("description")
            or "-"
        )

        collected_ids.add(chunk_id)
        parts.append(
            f"{prefix} {index}\n"
            f"ID SUMBER: {chunk_id}\n"
            f"JENIS SUMBER: {source_label}\n"
            f"BAB: {chapter}\n"
            f"TOPIK: {topic}\n"
            f"HALAMAN: {page}\n"
            f"KETERANGAN VISUAL: {visual_description}\n"
            f"ISI:\n{content}"
        )

    return "\n\n".join(parts) if parts else "Tidak terdapat konten sumber yang valid."


def _validate_input(
    topic: str,
    number_of_questions: int,
    difficulty: str,
    bloom_taxonomy: str,
    retrieved_chunks: list[dict],
) -> None:
    if not isinstance(topic, str) or not topic.strip():
        raise ValueError("Topik materi tidak boleh kosong.")
    if (
        not isinstance(number_of_questions, int)
        or isinstance(number_of_questions, bool)
        or number_of_questions < 1
    ):
        raise ValueError("Jumlah soal harus berupa bilangan bulat positif.")
    if difficulty not in VALID_DIFFICULTIES:
        raise ValueError("Tingkat kesulitan harus mudah, sedang, atau sulit.")
    if bloom_taxonomy not in VALID_BLOOM:
        raise ValueError("Taksonomi Bloom harus C1, C2, C3, C4, C5, atau C6.")
    if not isinstance(retrieved_chunks, list) or not retrieved_chunks:
        raise ValueError("Tidak ada konteks hasil retrieval.")


def _validate_questions(
    questions: list,
    requested_count: int,
    strict_count: bool,
    material_source_ids: set[str],
    cp_source_ids: set[str],
) -> str | None:
    if not isinstance(questions, list) or not questions:
        raise ValueError("Field questions harus berupa array non-kosong.")

    warning = None
    if len(questions) != requested_count:
        msg = (
            f"Jumlah soal tidak sesuai: diminta {requested_count}, "
            f"dihasilkan {len(questions)}."
        )
        if strict_count:
            raise ValueError(msg)
        warning = msg
        logger.warning("%s (mode best-effort)", msg)

    allowed_source_ids = material_source_ids | cp_source_ids
    seen_questions = set()

    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            raise ValueError(f"Struktur soal nomor {index} tidak valid.")

        for field in REQUIRED_QUESTION_FIELDS:
            if field not in question:
                raise ValueError(
                    f"Field {field} pada soal nomor {index} tidak ditemukan."
                )

        if question.get("nomor") != index:
            question["nomor"] = index

        question_text = question["pertanyaan"]
        if not isinstance(question_text, str) or not question_text.strip():
            raise ValueError(f"Pertanyaan nomor {index} kosong.")

        normalized_question = re.sub(r"\s+", " ", question_text.strip().lower())
        if normalized_question in seen_questions:
            raise ValueError(f"Pertanyaan nomor {index} terindikasi duplikat.")
        seen_questions.add(normalized_question)

        options = question["opsi"]
        if not isinstance(options, dict) or set(options.keys()) != VALID_OPTIONS:
            raise ValueError(f"Opsi nomor {index} harus terdiri dari A, B, C, D.")
        for option_key in VALID_OPTIONS:
            option_value = options[option_key]
            if not isinstance(option_value, str) or not option_value.strip():
                raise ValueError(f"Opsi {option_key} nomor {index} kosong.")

        answer = question["kunci_jawaban"]
        if not isinstance(answer, str):
            raise ValueError(f"Kunci jawaban nomor {index} tidak valid.")
        normalized_answer = answer.strip().upper()
        if normalized_answer not in VALID_OPTIONS:
            raise ValueError(f"Kunci jawaban nomor {index} tidak valid.")
        question["kunci_jawaban"] = normalized_answer

        explanation = question["pembahasan_singkat"]
        if not isinstance(explanation, str) or not explanation.strip():
            raise ValueError(f"Pembahasan nomor {index} kosong.")

        source_ids = question["source_chunk_ids"]
        if not isinstance(source_ids, list) or not source_ids:
            raise ValueError(f"Soal nomor {index} tidak memiliki sumber.")
        if not all(isinstance(sid, str) and sid.strip() for sid in source_ids):
            raise ValueError(f"ID sumber soal nomor {index} tidak valid.")

        cleaned_ids = list(dict.fromkeys(sid.strip() for sid in source_ids))
        question["source_chunk_ids"] = cleaned_ids

        source_set = set(cleaned_ids)
        if not source_set.issubset(allowed_source_ids):
            raise ValueError(
                f"Soal nomor {index} mencantumkan ID sumber di luar hasil retrieval."
            )
        if material_source_ids and not (source_set & material_source_ids):
            raise ValueError(
                f"Soal nomor {index} harus menyertakan minimal satu ID sumber materi."
            )

    return warning


def _build_user_prompt(
    topic: str,
    number_of_questions: int,
    difficulty: str,
    bloom_taxonomy: str,
    count_rule: str,
    cp_context: str,
    material_context: str,
    retry_reason: str | None = None,
) -> str:
    retry_section = (
        f"\nPERBAIKAN WAJIB DARI PERCOBAAN SEBELUMNYA:\n{retry_reason}\n"
        if retry_reason
        else ""
    )
    return f"""
Buat soal pilihan ganda IPAS kelas V berdasarkan konteks berikut.
{retry_section}
Parameter:
- Topik: {topic}
- Jumlah diminta: {number_of_questions}
- Kesulitan: {difficulty}
- Taksonomi Bloom: {bloom_taxonomy}
- Aturan jumlah: {count_rule}

Keluarkan HANYA JSON valid tanpa markdown atau teks tambahan:
{{
  "questions": [
    {{
      "nomor": 1,
      "pertanyaan": "Isi pertanyaan",
      "opsi": {{"A": "...", "B": "...", "C": "...", "D": "..."}},
      "kunci_jawaban": "A",
      "pembahasan_singkat": "Penjelasan singkat",
      "source_chunk_ids": ["ID_CHUNK_MATERI"]
    }}
  ]
}}

==================================================
ACUAN CAPAIAN PEMBELAJARAN
==================================================
{cp_context}

==================================================
KONTEKS MATERI TEKS DAN VISUAL
==================================================
{material_context}
""".strip()


def generate_questions(
    topic: str,
    number_of_questions: int,
    difficulty: str,
    bloom_taxonomy: str,
    retrieved_chunks: list[dict],
    cp_chunks: list[dict] | None = None,
    strict_count: bool = True,
    max_retries: int = 1,
) -> dict:
    _validate_input(
        topic=topic,
        number_of_questions=number_of_questions,
        difficulty=difficulty,
        bloom_taxonomy=bloom_taxonomy,
        retrieved_chunks=retrieved_chunks,
    )

    material_source_ids: set[str] = set()
    cp_source_ids: set[str] = set()

    material_context = _format_chunks_block(
        chunks=retrieved_chunks,
        collected_ids=material_source_ids,
        prefix="SUMBER MATERI",
    )
    if not material_source_ids:
        raise ValueError("Tidak ditemukan konten materi yang valid.")

    cp_list = list(cp_chunks or [])
    cp_context = (
        _format_chunks_block(
            chunks=cp_list,
            collected_ids=cp_source_ids,
            prefix="ACUAN CP",
        )
        if cp_list
        else "Tidak ada dokumen CP spesifik yang terhubung dengan bab sumber materi."
    )

    count_rule = (
        f"Buat tepat {number_of_questions} soal."
        if strict_count
        else f"Buat maksimal {number_of_questions} soal sesuai kecukupan konteks."
    )

    retry_reason: str | None = None
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        user_prompt = _build_user_prompt(
            topic=topic,
            number_of_questions=number_of_questions,
            difficulty=difficulty,
            bloom_taxonomy=bloom_taxonomy,
            count_rule=count_rule,
            cp_context=cp_context,
            material_context=material_context,
            retry_reason=retry_reason,
        )

        logger.info(
            "Generation Qwen3 (percobaan %d/%d): model=%s topik=%s",
            attempt + 1,
            max_retries + 1,
            LLM_MODEL,
            topic,
        )
        generated_text = _call_qwen_local(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )

        try:
            result = _parse_qwen_json(generated_text)
            questions = result.get("questions")
            warning = _validate_questions(
                questions=questions,
                requested_count=number_of_questions,
                strict_count=strict_count,
                material_source_ids=material_source_ids,
                cp_source_ids=cp_source_ids,
            )
            logger.info(
                "Generation selesai: topik=%s diminta=%d dihasilkan=%d strict=%s",
                topic,
                number_of_questions,
                len(questions),
                strict_count,
            )
            return {
                "topic": topic,
                "difficulty": difficulty,
                "bloom_taxonomy": bloom_taxonomy,
                "requested_count": number_of_questions,
                "generated_count": len(questions),
                "is_complete": len(questions) == number_of_questions,
                "warning": warning,
                "questions": questions,
            }
        except ValueError as exc:
            last_error = exc
            retry_reason = (
                f"{exc}. Pastikan output JSON memiliki array non-kosong pada key "
                f"'questions' dan ID sumber yang valid."
            )
            logger.warning(
                "Percobaan %d/%d gagal validasi/parse: %s",
                attempt + 1,
                max_retries + 1,
                exc,
            )

    raise RuntimeError(
        f"Qwen3 gagal menghasilkan JSON soal yang valid setelah {max_retries + 1} percobaan: "
        f"{last_error}"
    ) from last_error