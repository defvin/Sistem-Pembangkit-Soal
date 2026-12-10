import json

from google import genai
from google.genai import types
import time
from google.genai import errors as genai_errors

from config import GEMINI_API_KEY, GEMINI_MODEL


MCQ_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nomor": {
                        "type": "integer",
                    },
                    "pertanyaan": {
                        "type": "string",
                    },
                    "opsi": {
                        "type": "object",
                        "properties": {
                            "A": {"type": "string"},
                            "B": {"type": "string"},
                            "C": {"type": "string"},
                            "D": {"type": "string"},
                        },
                        "required": ["A", "B", "C", "D"],
                    },
                    "kunci_jawaban": {
                        "type": "string",
                        "enum": ["A", "B", "C", "D"],
                    },
                    "pembahasan_singkat": {
                        "type": "string",
                    },
                    "source_chunk_ids": {
                        "type": "array",
                        "items": {
                            "type": "string",
                        },
                    },
                },
                "required": [
                    "nomor",
                    "pertanyaan",
                    "opsi",
                    "kunci_jawaban",
                    "pembahasan_singkat",
                    "source_chunk_ids",
                ],
            },
        },
    },
    "required": ["questions"],
}

def _call_gemini_with_retry(client, max_retries: int = 4, **kwargs):
    """Panggil Gemini dengan retry untuk error 503/500 (server overload)."""
    for attempt in range(1, max_retries + 1):
        try:
            return client.models.generate_content(**kwargs)
        except genai_errors.ServerError:
            if attempt == max_retries:
                raise
            wait = 2 ** attempt  # 2, 4, 8 detik
            time.sleep(wait)

def _format_source_type(chunk: dict, metadata: dict) -> str:
    source_type = (
        chunk.get("source_type")
        or metadata.get("source_type")
        or "text"
    )
    normalized = str(source_type).lower()
    if normalized == "visual":
        return "VISUAL (deskripsi diagram/gambar/tabel dari vision model)"
    if normalized == "cp":
        return "CP (Capaian Pembelajaran acuan kompetensi bab)"
    return "TEKS (materi tulisan)"


def _format_chunks_block(chunks: list[dict], valid_source_ids: set[str], prefix: str) -> str:
    parts = []
    for index, chunk in enumerate(chunks, start=1):
        chunk_id = str(chunk["id"])
        metadata = chunk.get("metadata") or {}
        chapter = chunk.get("chapter") if chunk.get("chapter") is not None else metadata.get("chapter", "-")
        source_label = _format_source_type(chunk, metadata)

        valid_source_ids.add(chunk_id)

        parts.append(
            f"""
{prefix} {index}
ID: {chunk_id}
JENIS SUMBER: {source_label}
BAB: {chapter}
TOPIK: {metadata.get("topic", "-")}
HALAMAN: {metadata.get("page", "-")}
KETERANGAN VISUAL: {metadata.get("visual_type", metadata.get("caption", "-"))}

ISI:
{chunk["content"]}
"""
        )
    return "\n".join(parts)


def generate_questions(
    topic,
    number_of_questions,
    difficulty,
    bloom_taxonomy,
    retrieved_chunks,
    cp_chunks=None,
):
    """
    Menghasilkan soal pilihan ganda berdasarkan konteks retrieval teks, visual,
    dan Capaian Pembelajaran (CP) yang terkait melalui bab (chapter).
    """
    if not GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY belum diatur di file .env.")

    if not retrieved_chunks:
        raise ValueError("Tidak ada konteks hasil retrieval.")

    if not isinstance(number_of_questions, int) or number_of_questions < 1:
        raise ValueError("Jumlah soal harus berupa bilangan bulat positif.")

    if difficulty not in ["mudah", "sedang", "sulit"]:
        raise ValueError(
            "Tingkat kesulitan harus mudah, sedang, atau sulit."
        )

    valid_bloom = ["C1", "C2", "C3", "C4", "C5", "C6"]

    if bloom_taxonomy not in valid_bloom:
        raise ValueError(
            "Taksonomi Bloom harus C1, C2, C3, C4, C5, atau C6."
        )

    cp_list = list(cp_chunks or [])
    valid_source_ids: set[str] = set()

    material_context = _format_chunks_block(
        chunks=retrieved_chunks,
        valid_source_ids=valid_source_ids,
        prefix="SUMBER MATERI",
    )

    if cp_list:
        cp_context = _format_chunks_block(
            chunks=cp_list,
            valid_source_ids=valid_source_ids,
            prefix="ACUAN CP",
        )
    else:
        cp_context = "Tidak ada dokumen CP spesifik yang terhubung dengan bab sumber materi."

    developer_prompt = """
Kamu adalah penyusun soal pilihan ganda untuk mata pelajaran IPAS
kelas V Sekolah Dasar.

ATURAN UTAMA:
1. Gunakan hanya informasi yang terdapat dalam konteks sumber materi (TEKS dan VISUAL) yang selaras dengan acuan Capaian Pembelajaran (CP) pada bab yang sama.
2. Perlakukan CP sebagai batas dan arah kompetensi (apa yang perlu diukur dari siswa), tetapi fakta spesifik untuk pertanyaan, opsi, dan pembahasan tetap harus berakar pada materi TEKS dan VISUAL.
3. Jangan menambahkan fakta dari pengetahuan umum di luar konteks materi.
4. Jangan membuat soal jika informasi yang diperlukan tidak tersedia.
5. Jika sumber bertipe VISUAL, perlakukan isinya sebagai hasil pembacaan gambar/diagram/tabel; manfaatkan informasi struktur, bagian, urutan, atau hubungan yang tertulis di dalamnya secara hati-hati.
6. Jika ada perbedaan detail antara sumber TEKS dan VISUAL pada topik yang sama, utamakan konsistensi dengan konteks yang paling eksplisit dan hindari membuat soal dari bagian yang ambigu.
7. Setiap soal hanya memiliki satu jawaban yang benar.
8. Buat empat opsi jawaban A, B, C, dan D.
9. Opsi pengecoh harus masuk akal, tetapi tetap salah berdasarkan konteks.
10. Hindari opsi yang memiliki lebih dari satu jawaban benar.
11. Gunakan bahasa Indonesia yang jelas dan sesuai tingkat pemahaman siswa kelas V SD.
12. Jangan mengulang pertanyaan dengan bentuk kalimat berbeda.
13. Sesuaikan tingkat kesulitan dan Taksonomi Bloom dengan instruksi.
14. Isi source_chunk_ids hanya dengan ID sumber yang benar-benar mendukung soal (utamakan ID sumber materi teks/visual, dan sertakan ID CP hanya jika CP tersebut secara langsung mendasari arah kompetensi soal).
15. Jika konteks tidak cukup untuk membuat seluruh soal, jangan mengarang. Kembalikan hanya soal yang benar-benar didukung konteks.
"""

    user_prompt = f"""
Buat soal pilihan ganda berdasarkan informasi berikut.

TOPIK: {topic}
JUMLAH SOAL YANG DIMINTA: {number_of_questions}
TINGKAT KESULITAN: {difficulty}
TAKSONOMI BLOOM: {bloom_taxonomy}

KETENTUAN:
- Buat tepat {number_of_questions} soal jika konteks mencukupi.
- Nomor soal dimulai dari 1.
- Setiap soal memiliki opsi A, B, C, dan D.
- Tentukan satu kunci jawaban yang benar.
- Berikan pembahasan singkat berdasarkan konteks.
- Cantumkan ID chunk sumber yang mendukung setiap soal.

ACUAN CAPAIAN PEMBELAJARAN (CP - TERKAIT BAB):
{cp_context}

KONTEKS MATERI (TEKS & VISUAL):
{material_context}
"""

    client = genai.Client(api_key=GEMINI_API_KEY)

    response = _call_gemini_with_retry(
    client,
    model=GEMINI_MODEL,
    contents=user_prompt,
    config=types.GenerateContentConfig(
            system_instruction=developer_prompt,
            max_output_tokens=6000,
            thinking_config=types.ThinkingConfig(
                thinking_budget=2048
            ),
            response_mime_type="application/json",
            response_json_schema=MCQ_SCHEMA,
        ),
    )

    if not response.text:
        raise RuntimeError(
            "Model tidak menghasilkan output teks. "
            "Periksa status respons Gemini."
        )

    result = json.loads(response.text)
    questions = result.get("questions", [])

    if len(questions) != number_of_questions:
        raise ValueError(
            f"Jumlah soal tidak sesuai. "
            f"Diminta {number_of_questions}, "
            f"dihasilkan {len(questions)}."
        )

    for index, question in enumerate(questions, start=1):
        question["nomor"] = index

        if set(question["opsi"].keys()) != {"A", "B", "C", "D"}:
            raise ValueError(
                f"Struktur opsi soal nomor {index} tidak valid."
            )

        if question["kunci_jawaban"] not in ["A", "B", "C", "D"]:
            raise ValueError(
                f"Kunci jawaban soal nomor {index} tidak valid."
            )

        if not question["pertanyaan"].strip():
            raise ValueError(
                f"Pertanyaan nomor {index} kosong."
            )

        source_ids = set(question["source_chunk_ids"])

        if not source_ids:
            raise ValueError(
                f"Soal nomor {index} tidak memiliki sumber."
            )

        if not source_ids.issubset(valid_source_ids):
            raise ValueError(
                f"Soal nomor {index} mencantumkan ID sumber "
                "yang tidak ditemukan dalam hasil retrieval."
            )

    return {
        "topic": topic,
        "difficulty": difficulty,
        "bloom_taxonomy": bloom_taxonomy,
        "requested_count": number_of_questions,
        "generated_count": len(questions),
        "questions": questions,
    }