# debug_prompt_cli.py
"""
Menampilkan prompt dari mcq_generator.generate_questions menggunakan
retrieval asli, tanpa memanggil API Gemini.

Contoh:
    python debug_prompt_cli.py --topic "Sistem Rangka" --jumlah 5 \
        --kesulitan sedang --bloom C3 --query "fungsi tulang rangka" \
        --top-k 6 --output hasil_prompt.txt --save-chunks chunks.json
"""
import argparse
import json
import sys
from unittest.mock import patch, MagicMock

from services import retrieval_service
from services import generation_service
from services.generation_service import generate_questions
from services.retrieval_service import (
    retrieve_cp_for_chunks,
    retrieve_multimodal,
)

# ---------------------------------------------------------------------------
# 1. RETRIEVAL ASLI
# ---------------------------------------------------------------------------
def run_retrieval(query: str, top_k: int, min_similarity=None):
    """
    Materi (teks + visual) diambil dengan retrieve_multimodal tanpa CP,
    lalu CP diambil terpisah berdasarkan bab dari materi yang ditemukan.
    Pemisahan ini membuat CP tidak tersingkir oleh ranking materi.
    """
    materi = retrieval_service.retrieve_multimodal(
        query=query,
        top_k=top_k,
        min_similarity=min_similarity,
        include_cp=False,
    )
    cp = retrieval_service.retrieve_cp_for_chunks(
        source_chunks=materi,
        query=query,
        top_k=top_k,
    )
    return materi, cp


# ---------------------------------------------------------------------------
# 2. CAPTURE PROMPT TANPA MEMANGGIL API
# ---------------------------------------------------------------------------
def capture_prompt(topic, jumlah, kesulitan, bloom, retrieved_chunks, cp_chunks):
    captured = {}

    def fake_generate_content(**kwargs):
        captured["model"] = kwargs.get("model")
        captured["contents"] = kwargs.get("contents")
        captured["config"] = kwargs.get("config")
        raise RuntimeError("STOP_AFTER_CAPTURE")

    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = fake_generate_content

    with patch.object(generation_service.genai, "Client", return_value=fake_client), \
         patch.object(generation_service, "GEMINI_API_KEY", "dummy-key"):
        try:
            generation_service.generate_questions(
                topic=topic,
                number_of_questions=jumlah,
                difficulty=kesulitan,
                bloom_taxonomy=bloom,
                retrieved_chunks=retrieved_chunks,
                cp_chunks=cp_chunks,
            )
        except RuntimeError as e:
            if str(e) != "STOP_AFTER_CAPTURE":
                raise
        except ValueError as e:
            # Validasi input generator (misal input tidak valid) tetap dilaporkan
            raise

    if "config" not in captured:
        raise RuntimeError("Prompt tidak tertangkap. Periksa alur generate_questions.")

    return captured


def format_output(captured: dict) -> str:
    cfg = captured["config"]
    sep = "=" * 80
    return "\n".join([
        sep,
        f"MODEL: {captured['model']}",
        sep,
        "SYSTEM INSTRUCTION (developer prompt):",
        "-" * 80,
        cfg.system_instruction,
        sep,
        "USER PROMPT (contents):",
        "-" * 80,
        captured["contents"],
        sep,
        "GENERATION CONFIG:",
        "-" * 80,
        f"max_output_tokens : {cfg.max_output_tokens}",
        f"thinking_budget   : {cfg.thinking_config.thinking_budget}",
        f"response_mime     : {cfg.response_mime_type}",
        sep,
    ])


def format_retrieval_summary(materi, cp) -> str:
    """Ringkasan singkat agar mudah melihat apa yang masuk ke prompt."""
    lines = ["RINGKASAN RETRIEVAL", "-" * 80]
    lines.append(f"Jumlah materi : {len(materi)}")
    lines.append(f"Jumlah CP     : {len(cp)}")
    lines.append("")
    for c in materi + cp:
        lines.append(
            f"[{c['source_type']:6}] id={c['id']} "
            f"bab={c.get('chapter')} sim={c.get('similarity', 0):.4f}"
        )
    if not cp:
        lines.append("\n[PERINGATAN] CP kosong. Periksa tipe metadata 'chapter'.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 3. CLI
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(description="Lihat prompt MCQ generator.")
    p.add_argument("--topic", required=True, help="Topik soal")
    p.add_argument("--jumlah", type=int, required=True, help="Jumlah soal")
    p.add_argument("--kesulitan", required=True, choices=["mudah", "sedang", "sulit"])
    p.add_argument("--bloom", required=True, choices=["C1", "C2", "C3", "C4", "C5", "C6"])
    p.add_argument("--query", default=None,
                   help="Query retrieval (default: sama dengan topic)")
    p.add_argument("--top-k", type=int, default=5,
                   help="Jumlah chunk materi yang diambil")
    p.add_argument("--min-similarity", type=float, default=None,
                   help="Filter similarity minimum (opsional)")
    p.add_argument("--output", default=None,
                   help="Opsional: simpan hasil prompt ke file txt")
    p.add_argument("--save-chunks", default=None,
                   help="Opsional: simpan chunk retrieval ke file json")
    return p.parse_args()


def main():
    args = parse_args()
    query = args.query or args.topic

    materi, cp = run_retrieval(query, args.top_k, args.min_similarity)

    summary = format_retrieval_summary(materi, cp)
    print(summary)
    print()

    if args.save_chunks:
        with open(args.save_chunks, "w", encoding="utf-8") as f:
            json.dump({"materi": materi, "cp": cp},
                      f, ensure_ascii=False, indent=2, default=str)
        print(f"Chunk retrieval disimpan ke {args.save_chunks}\n")

    captured = capture_prompt(
        topic=args.topic,
        jumlah=args.jumlah,
        kesulitan=args.kesulitan,
        bloom=args.bloom,
        retrieved_chunks=materi,
        cp_chunks=cp,
    )

    result = format_output(captured)
    print(result)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(summary + "\n\n" + result)
        print(f"\nPrompt disimpan ke {args.output}")


if __name__ == "__main__":
    main()