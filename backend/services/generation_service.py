
import json
from openai import OpenAI
from google import genai
from google.genai import types
from config import OPENAI_API_KEY, OPENAI_MODEL


MCQ_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nomor": {
                        "type": "integer"
                    },
                    "pertanyaan": {
                        "type": "string"
                    },
                    "opsi": {
                        "type": "object",
                        "properties": {
                            "A": {"type": "string"},
                            "B": {"type": "string"},
                            "C": {"type": "string"},
                            "D": {"type": "string"}
                        },
                        "required": ["A", "B", "C", "D"],
                        "additionalProperties": False
                    },
                    "kunci_jawaban": {
                        "type": "string",
                        "enum": ["A", "B", "C", "D"]
                    },
                    "pembahasan_singkat": {
                        "type": "string"
                    },
                    "source_chunk_ids": {
                        "type": "array",
                        "items": {
                            "type": "string"
                        }
                    }
                },
                "required": [
                    "nomor",
                    "pertanyaan",
                    "opsi",
                    "kunci_jawaban",
                    "pembahasan_singkat",
                    "source_chunk_ids"
                ],
                "additionalProperties": False
            }
        }
    },
    "required": ["questions"],
    "additionalProperties": False
}


def generate_questions(
    topic,
    number_of_questions,
    difficulty,
    bloom_taxonomy,
    retrieved_chunks
):
    """
    Menghasilkan soal pilihan ganda berdasarkan konteks retrieval.
    """

    if not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY belum diatur di file .env.")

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

    # Menyusun konteks dari hasil retrieval
    context_parts = []
    valid_source_ids = set()

    for index, chunk in enumerate(retrieved_chunks, start=1):
        chunk_id = str(chunk["id"])
        metadata = chunk.get("metadata", {})

        valid_source_ids.add(chunk_id)

        context_parts.append(
            f"""
SUMBER {index}
ID: {chunk_id}
BAB: {metadata.get("chapter", "-")}
TOPIK: {metadata.get("topic", "-")}
HALAMAN: {metadata.get("page", "-")}

ISI MATERI:
{chunk["content"]}
"""
        )

    context = "\n".join(context_parts)

    developer_prompt = """
Kamu adalah penyusun soal pilihan ganda untuk mata pelajaran IPAS
kelas V Sekolah Dasar.

ATURAN UTAMA:
1. Gunakan hanya informasi yang terdapat dalam konteks sumber.
2. Jangan menambahkan fakta dari pengetahuan umum di luar konteks.
3. Jangan membuat soal jika informasi yang diperlukan tidak tersedia.
4. Setiap soal hanya memiliki satu jawaban yang benar.
5. Buat empat opsi jawaban A, B, C, dan D.
6. Opsi pengecoh harus masuk akal, tetapi tetap salah berdasarkan konteks.
7. Hindari opsi yang memiliki lebih dari satu jawaban benar.
8. Gunakan bahasa Indonesia yang jelas dan sesuai tingkat pemahaman
   siswa kelas V SD.
9. Jangan membuat pertanyaan yang jawabannya tidak dapat ditemukan
   atau disimpulkan dari konteks.
10. Jangan mengulang pertanyaan dengan bentuk kalimat berbeda.
11. Sesuaikan tingkat kesulitan dan Taksonomi Bloom dengan instruksi.
12. Isi source_chunk_ids hanya dengan ID sumber yang benar-benar
    mendukung jawaban soal.
13. Jika konteks tidak cukup untuk membuat seluruh soal, jangan
    mengarang. Kembalikan hanya soal yang benar-benar didukung konteks.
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

KONTEKS MATERI:
{context}
"""

    client = genai.Client(api_key=OPENAI_API_KEY)

    response = client.models.generate_content(
        model=OPENAI_MODEL, # Ganti OPENAI_MODEL dengan model Gemini (misal: gemini-2.5-flash atau gemini-2.5-pro)
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=developer_prompt,
            max_output_tokens=6000,
            thinking_config=types.ThinkingConfig(
                thinking_budget=2048 # Pengganti reasoning effort "medium" (0 = mati, -1 = dinamis)
            ),
            response_mime_type="application/json",
            response_json_schema=MCQ_SCHEMA, # Gunakan response_json_schema untuk dict JSON Schema standar
        )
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

    # Validasi tambahan di sisi backend (Tetap sama, tidak perlu diubah)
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

        # Pastikan model tidak mengarang ID sumber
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
        "questions": questions
    }
