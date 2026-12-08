import os
import io
import json
import time
import uuid
import threading
from datetime import datetime, timezone
from collections import defaultdict

import fitz  # PyMuPDF
from dotenv import load_dotenv
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.utils import secure_filename
from google import genai
from google.genai import types

load_dotenv()

# -------------------------------------------------------------------
# CONFIGURATION
# -------------------------------------------------------------------
API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
MODEL_NAME = os.getenv("GEMINI_MODEL", "").strip()
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000").strip()

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "20"))
MAX_PAGES_PER_JOB = int(os.getenv("MAX_PAGES_PER_JOB", "30"))
PAGES_PER_BATCH = int(os.getenv("PAGES_PER_BATCH", "5"))
MAX_OUTPUT_TOKENS = int(os.getenv("MAX_OUTPUT_TOKENS", "8192"))
MAX_JOBS_PER_DAY_PER_IP = int(os.getenv("MAX_JOBS_PER_DAY_PER_IP", "2"))
MAX_PAGES_PER_DAY_PER_IP = int(os.getenv("MAX_PAGES_PER_DAY_PER_IP", "30"))
BATCH_DELAY_SECONDS = float(os.getenv("BATCH_DELAY_SECONDS", "3"))
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "preprocessing_output")

# Konfigurasi baru: timeout, retry, dan batas waktu job
GEMINI_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "180000"))   # 3 menit per request
GEMINI_MAX_ATTEMPTS = int(os.getenv("GEMINI_MAX_ATTEMPTS", "3"))
JOB_TIMEOUT_SECONDS = int(os.getenv("JOB_TIMEOUT_SECONDS", "900"))  # 15 menit total per job
DISABLE_THINKING = os.getenv("DISABLE_THINKING", "false").lower() == "true"

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY belum diatur di file .env")
if not MODEL_NAME:
    raise RuntimeError("GEMINI_MODEL belum diatur di file .env")

client = genai.Client(
    api_key=API_KEY,
    http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS),
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024

CORS(app, resources={r"/api/*": {"origins": [FRONTEND_URL]}})

limiter = Limiter(
    key_func=get_remote_address,
    app=app,
    storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
    default_limits=["300 per hour"],
    headers_enabled=True,
)

# Catatan: jobs dan kuota masih berada di RAM.
# Cocok untuk pengujian lokal, belum untuk deployment multi-instance.
jobs = {}
jobs_lock = threading.Lock()

usage_by_ip = defaultdict(lambda: {"date": "", "jobs": 0, "pages": 0})
usage_lock = threading.Lock()


def today_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def reserve_daily_quota(ip, page_count):
    today = today_utc()
    with usage_lock:
        record = usage_by_ip[ip]
        if record["date"] != today:
            record.update({"date": today, "jobs": 0, "pages": 0})

        if record["jobs"] >= MAX_JOBS_PER_DAY_PER_IP:
            return False, "Batas pekerjaan preprocessing harian tercapai."

        if record["pages"] + page_count > MAX_PAGES_PER_DAY_PER_IP:
            remaining = max(0, MAX_PAGES_PER_DAY_PER_IP - record["pages"])
            return False, f"Batas halaman harian tercapai. Sisa kuota: {remaining}."

        record["jobs"] += 1
        record["pages"] += page_count
        return True, ""


def split_pdf_to_batches(pdf_bytes, batch_size):
    source = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(source)
    batches = []

    for start in range(0, total_pages, batch_size):
        end = min(start + batch_size, total_pages)
        batch_doc = fitz.open()
        batch_doc.insert_pdf(source, from_page=start, to_page=end - 1)
        batches.append({
            "start_page": start + 1,
            "end_page": end,
            "bytes": batch_doc.tobytes(),
        })
        batch_doc.close()

    source.close()
    return total_pages, batches


def extract_json_text(response):
    response_text = (getattr(response, "text", None) or "").strip()
    if not response_text:
        raise ValueError("Gemini mengembalikan respons kosong.")

    if response_text.startswith("```"):
        response_text = response_text.strip()
        response_text = response_text.removeprefix("```json").removeprefix("```")
        response_text = response_text.removesuffix("```").strip()

    try:
        return json.loads(response_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Respons Gemini bukan JSON valid: {exc}") from exc


def normalize_text(value):
    """Normalisasi spasi untuk memeriksa kutipan related_text."""
    return " ".join(str(value or "").split())


def build_prompt(batch):
    page_count = batch["end_page"] - batch["start_page"] + 1

    return f"""
Anda bertugas mengekstraksi dan menganalisis dokumen buku IPAS SD kelas V.
Dokumen PDF yang diberikan berisi {page_count} halaman.
Halaman pertama pada PDF batch ini adalah halaman asli {batch['start_page']};
halaman terakhir adalah halaman asli {batch['end_page']}.

Lakukan DUA tugas pada SETIAP halaman:

A. EKSTRAKSI TEKS
1. Salin seluruh teks yang terbaca, jangan meringkas atau menambahkan informasi.
2. Pertahankan judul bab, judul topik, subjudul, paragraf, daftar, tabel, dan istilah.
3. Jika teks dalam gambar atau balon percakapan terbaca, masukkan juga ke dalam text.
4. Isi chapter, chapter_title, dan topic jika terlihat; jika tidak, gunakan string kosong.
5. Jangan menebak nomor bab atau topik yang tidak didukung isi dokumen.

B. ANALISIS VISUAL
1. Identifikasi visual informatif seperti foto, ilustrasi, diagram, grafik, peta,
   tabel visual, dan gambar percobaan yang menyampaikan informasi materi.
2. Abaikan ornamen, logo penerbit, nomor halaman, dan elemen dekoratif yang tidak
   memberikan informasi pembelajaran.
3. Deskripsikan hanya hal yang benar-benar terlihat. Jangan mengarang objek,
   label, proses, atau konsep yang tidak dapat dipastikan.
4. Untuk setiap visual, tuliskan related_text sebagai kutipan teks yang paling
   berkaitan dari halaman yang sama. Kutipan harus disalin persis dari field text.
5. Jika tidak ada kutipan yang secara jelas berkaitan, isi related_text dengan
   string kosong dan relation_type dengan "page_context". Jangan memaksakan relasi.
6. visual_position berisi petunjuk lokasi secara umum, misalnya "bagian atas",
   "bagian tengah", atau "bagian bawah". Jangan mengarang koordinat presisi.
7. Jika tidak ada visual informatif, kembalikan visuals sebagai array kosong.
8. Buat deskripsi visual singkat, maksimal dua kalimat per field.

Keluarkan HANYA JSON valid dengan struktur berikut:
{{
  "pages": [
    {{
      "page": 1,
      "chapter": "BAB 1",
      "chapter_title": "Judul bab",
      "topic": "Topik A: ...",
      "text": "Teks lengkap hasil ekstraksi",
      "visuals": [
        {{
          "jenis_visual": "ilustrasi",
          "objek_utama": "Objek utama yang terlihat",
          "informasi_visual": "Informasi yang ditampilkan visual",
          "deskripsi": "Deskripsi visual yang objektif",
          "keterangan_visual": "Label atau keterangan yang terlihat",
          "visual_position": "bagian tengah",
          "related_text": "Kutipan persis dari text",
          "relation_type": "direct"
        }}
      ]
    }}
  ]
}}

Ketentuan:
- page adalah nomor halaman relatif di dalam batch, dimulai dari 1.
- Jumlah objek pages harus tepat {page_count}, satu objek untuk setiap halaman.
- Jika halaman tidak memiliki teks, text harus string kosong.
- Jika halaman tidak memiliki visual informatif, visuals harus [].
- Jangan memasukkan markdown atau penjelasan di luar JSON.
"""


def write_jsonl(path, records):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")


def call_gemini_with_retry(prompt, pdf_part, batch_index):
    """Memanggil Gemini dengan retry dan log untuk setiap percobaan."""
    last_exc = None
    for attempt in range(1, GEMINI_MAX_ATTEMPTS + 1):
        started = time.time()
        print(f"[job] batch {batch_index} percobaan {attempt} dimulai", flush=True)
        try:
            config_kwargs = dict(
                temperature=0,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                response_mime_type="application/json",
            )
            if DISABLE_THINKING:
                # Hanya untuk model yang mendukung thinking_config (mis. Gemini 2.5 Flash)
                config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)

            response = client.models.generate_content(
                model=MODEL_NAME,
                contents=[prompt, pdf_part],
                config=types.GenerateContentConfig(**config_kwargs),
            )
            print(
                f"[job] batch {batch_index} selesai dalam {time.time() - started:.1f}s",
                flush=True,
            )
            return response
        except Exception as exc:
            last_exc = exc
            print(
                f"[job] batch {batch_index} gagal di percobaan {attempt}: {exc}",
                flush=True,
            )
            if attempt < GEMINI_MAX_ATTEMPTS:
                time.sleep(15 * attempt)

    raise RuntimeError(
        f"Batch {batch_index} gagal setelah {GEMINI_MAX_ATTEMPTS} percobaan: {last_exc}"
    )


def process_job(job_id, pdf_batches, source_file, output_folder):
    job_started = time.time()
    with jobs_lock:
        jobs[job_id]["status"] = "processing"
        jobs[job_id]["message"] = "Preprocessing teks dan visual sedang berjalan."

    text_records = []
    visual_records = []
    usage_records = []
    total_batches = len(pdf_batches)

    try:
        for batch_index, batch in enumerate(pdf_batches, start=1):
            # Cek batas waktu total job sebelum memproses batch berikutnya
            if time.time() - job_started > JOB_TIMEOUT_SECONDS:
                raise TimeoutError(
                    f"Job melebihi batas {JOB_TIMEOUT_SECONDS} detik "
                    f"sebelum batch {batch_index}."
                )

            with jobs_lock:
                jobs[job_id]["current_batch"] = batch_index
                jobs[job_id]["total_batches"] = total_batches
                jobs[job_id]["message"] = (
                    f"Memproses batch {batch_index} dari {total_batches}."
                )

            prompt = build_prompt(batch)
            pdf_part = types.Part.from_bytes(
                data=batch["bytes"],
                mime_type="application/pdf",
            )

            response = call_gemini_with_retry(prompt, pdf_part, batch_index)

            parsed = extract_json_text(response)
            pages = parsed.get("pages")

            expected_count = batch["end_page"] - batch["start_page"] + 1
            if not isinstance(pages, list) or len(pages) != expected_count:
                raise ValueError(
                    f"Batch {batch_index}: jumlah halaman dari Gemini tidak sesuai. "
                    f"Diharapkan {expected_count}, diterima "
                    f"{len(pages) if isinstance(pages, list) else 'format tidak valid'}."
                )

            page_map = {}
            for item in pages:
                if not isinstance(item, dict):
                    continue
                try:
                    relative_page = int(item.get("page"))
                except (TypeError, ValueError):
                    continue

                if relative_page < 1 or relative_page > expected_count:
                    continue
                if relative_page in page_map:
                    raise ValueError(
                        f"Batch {batch_index}: nomor halaman {relative_page} duplikat."
                    )
                page_map[relative_page] = item

            if len(page_map) != expected_count:
                raise ValueError(
                    f"Batch {batch_index}: terdapat halaman yang tidak memiliki "
                    "nomor halaman valid."
                )

            for relative_page in range(1, expected_count + 1):
                item = page_map[relative_page]
                original_page = batch["start_page"] + relative_page - 1
                page_text = str(item.get("text") or "").strip()

                text_record = {
                    "page_id": f"page_{original_page:03d}",
                    "page": original_page,
                    "source_file": source_file,
                    "chapter": str(item.get("chapter") or "").strip(),
                    "chapter_title": str(item.get("chapter_title") or "").strip(),
                    "topic": str(item.get("topic") or "").strip(),
                    "text": page_text,
                    "jumlah_karakter": len(page_text),
                    "jumlah_kata": len(page_text.split()),
                }
                text_records.append(text_record)

                visuals = item.get("visuals", [])
                if visuals is None:
                    visuals = []
                if not isinstance(visuals, list):
                    raise ValueError(
                        f"Halaman {original_page}: field visuals harus berupa array."
                    )

                for visual_index, visual in enumerate(visuals, start=1):
                    if not isinstance(visual, dict):
                        continue

                    related_text = str(visual.get("related_text") or "").strip()
                    relation_type = str(
                        visual.get("relation_type") or "page_context"
                    ).strip()

                    # Pastikan kutipan relasi benar-benar berasal dari teks halaman.
                    if related_text and normalize_text(related_text) not in normalize_text(page_text):
                        related_text = ""
                        relation_type = "page_context"

                    visual_record = {
                        "visual_id": (
                            f"page_{original_page:03d}_visual_{visual_index:02d}"
                        ),
                        "page_id": f"page_{original_page:03d}",
                        "page": original_page,
                        "source_file": source_file,
                        "chapter": text_record["chapter"],
                        "chapter_title": text_record["chapter_title"],
                        "topic": text_record["topic"],
                        "jenis_visual": str(visual.get("jenis_visual") or "").strip(),
                        "objek_utama": str(visual.get("objek_utama") or "").strip(),
                        "informasi_visual": str(
                            visual.get("informasi_visual") or ""
                        ).strip(),
                        "deskripsi": str(visual.get("deskripsi") or "").strip(),
                        "keterangan_visual": str(
                            visual.get("keterangan_visual") or ""
                        ).strip(),
                        "visual_position": str(
                            visual.get("visual_position") or ""
                        ).strip(),
                        "related_text": related_text,
                        "relation_type": relation_type,
                    }
                    visual_records.append(visual_record)

            usage = getattr(response, "usage_metadata", None)
            if usage:
                usage_records.append({
                    "batch": batch_index,
                    "prompt_tokens": getattr(usage, "prompt_token_count", None),
                    "output_tokens": getattr(usage, "candidates_token_count", None),
                    "total_tokens": getattr(usage, "total_token_count", None),
                })

            if batch_index < total_batches:
                time.sleep(BATCH_DELAY_SECONDS)

        # Pastikan setiap halaman PDF muncul tepat satu kali.
        text_records.sort(key=lambda record: record["page"])
        if len(text_records) != sum(
            batch["end_page"] - batch["start_page"] + 1 for batch in pdf_batches
        ):
            raise ValueError("Jumlah record teks akhir tidak sama dengan jumlah halaman PDF.")

        text_path = os.path.join(output_folder, "text.jsonl")
        visual_path = os.path.join(output_folder, "visuals.jsonl")

        write_jsonl(text_path, text_records)
        write_jsonl(visual_path, visual_records)

        with jobs_lock:
            jobs[job_id]["status"] = "completed"
            jobs[job_id]["message"] = "Ekstraksi teks dan visual selesai."
            jobs[job_id]["text_count"] = len(text_records)
            jobs[job_id]["visual_count"] = len(visual_records)
            jobs[job_id]["text_path"] = text_path
            jobs[job_id]["visual_path"] = visual_path
            jobs[job_id]["usage"] = usage_records
            jobs[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()

        print(
            f"[job] {job_id} selesai dalam {time.time() - job_started:.1f}s",
            flush=True,
        )

    except Exception as exc:
        print(f"[job] {job_id} gagal: {exc}", flush=True)

        # Simpan hasil parsial agar tidak seluruh pekerjaan hilang ketika batch gagal.
        try:
            if text_records:
                write_jsonl(
                    os.path.join(output_folder, "text_partial.jsonl"),
                    sorted(text_records, key=lambda record: record["page"]),
                )
            if visual_records:
                write_jsonl(
                    os.path.join(output_folder, "visuals_partial.jsonl"),
                    visual_records,
                )
        except Exception:
            pass

        with jobs_lock:
            jobs[job_id]["status"] = "failed"
            jobs[job_id]["message"] = (
                "Preprocessing dihentikan. Periksa error dan kuota sebelum mengulang."
            )
            jobs[job_id]["error"] = str(exc)[:1500]
            jobs[job_id]["text_count"] = len(text_records)
            jobs[job_id]["visual_count"] = len(visual_records)
            jobs[job_id]["usage"] = usage_records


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
        "error": "FILE_TOO_LARGE",
        "message": f"Ukuran PDF maksimal {MAX_UPLOAD_MB} MB.",
    }), 413


@app.get("/api/health")
@limiter.limit("10 per minute")
def health():
    return jsonify({
        "status": "ok",
        "model_configured": bool(MODEL_NAME),
    })


@app.post("/api/preprocessing/jobs")
@limiter.limit("2 per hour")
def create_preprocessing_job():
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        return jsonify({"error": "File PDF belum dipilih."}), 400

    safe_filename = secure_filename(uploaded.filename)
    if not safe_filename.lower().endswith(".pdf"):
        return jsonify({"error": "Format file harus PDF."}), 400

    pdf_bytes = uploaded.read()
    if not pdf_bytes:
        return jsonify({"error": "File PDF kosong."}), 400

    try:
        total_pages, pdf_batches = split_pdf_to_batches(pdf_bytes, PAGES_PER_BATCH)
    except Exception as exc:
        return jsonify({"error": f"PDF tidak dapat dibaca: {str(exc)}"}), 400

    if total_pages < 1:
        return jsonify({"error": "PDF tidak memiliki halaman."}), 400

    if total_pages > MAX_PAGES_PER_JOB:
        return jsonify({
            "error": "PAGE_LIMIT_EXCEEDED",
            "message": (
                f"Maksimal {MAX_PAGES_PER_JOB} halaman per pekerjaan. "
                f"PDF Anda berisi {total_pages} halaman."
            ),
            "max_pages_per_job": MAX_PAGES_PER_JOB,
        }), 400

    ip = get_remote_address()
    reserved, message = reserve_daily_quota(ip, total_pages)
    if not reserved:
        return jsonify({"error": "DAILY_QUOTA_EXCEEDED", "message": message}), 429

    job_id = str(uuid.uuid4())
    output_folder = os.path.join(OUTPUT_DIR, job_id)

    with jobs_lock:
        jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "message": "Pekerjaan masuk antrean.",
            "source_file": safe_filename,
            "total_pages": total_pages,
            "current_batch": 0,
            "total_batches": len(pdf_batches),
            "usage": [],
            "text_count": 0,
            "visual_count": 0,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    thread = threading.Thread(
        target=process_job,
        args=(job_id, pdf_batches, safe_filename, output_folder),
        daemon=True,
    )
    thread.start()

    return jsonify({
        "job_id": job_id,
        "status": "queued",
        "total_pages": total_pages,
        "total_batches": len(pdf_batches),
        "message": (
            "Pekerjaan dibuat. Gemini akan mengekstraksi teks dan visual "
            "untuk setiap batch."
        ),
    }), 202


@app.get("/api/preprocessing/jobs/<job_id>")
@limiter.exempt
def get_job_status(job_id):
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return jsonify({"error": "Job tidak ditemukan."}), 404

        created = datetime.fromisoformat(job["created_at"])
        elapsed = (datetime.now(timezone.utc) - created).total_seconds()

        return jsonify({
            "job_id": job["id"],
            "status": job["status"],
            "message": job["message"],
            "current_batch": job.get("current_batch", 0),
            "total_batches": job.get("total_batches", 0),
            "total_pages": job.get("total_pages", 0),
            "text_count": job.get("text_count", 0),
            "visual_count": job.get("visual_count", 0),
            "elapsed_seconds": round(elapsed, 1),
            "usage": job.get("usage", []),
            "error": job.get("error"),
        })


@app.get("/api/preprocessing/jobs/<job_id>/result")
@limiter.exempt
def get_job_result(job_id):
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return jsonify({"error": "Job tidak ditemukan."}), 404
        if job["status"] != "completed":
            return jsonify({
                "job_id": job_id,
                "status": job["status"],
                "message": "Hasil belum tersedia atau pekerjaan gagal.",
                "error": job.get("error"),
            }), 202

        return jsonify({
            "job_id": job_id,
            "source_file": job["source_file"],
            "status": job["status"],
            "text_count": job["text_count"],
            "visual_count": job["visual_count"],
            "files": {
                "text": f"/api/preprocessing/jobs/{job_id}/result/text",
                "visuals": f"/api/preprocessing/jobs/{job_id}/result/visuals",
            },
            "usage": job.get("usage", []),
        })


@app.get("/api/preprocessing/jobs/<job_id>/result/text")
@limiter.limit("10 per minute")
def download_text_jsonl(job_id):
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return jsonify({"error": "Job tidak ditemukan."}), 404
        if job["status"] != "completed":
            return jsonify({"error": "Hasil belum selesai."}), 409
        path = job["text_path"]

    return send_file(
        path,
        mimetype="application/x-ndjson",
        as_attachment=True,
        download_name="text.jsonl",
    )


@app.get("/api/preprocessing/jobs/<job_id>/result/visuals")
@limiter.limit("10 per minute")
def download_visuals_jsonl(job_id):
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return jsonify({"error": "Job tidak ditemukan."}), 404
        if job["status"] != "completed":
            return jsonify({"error": "Hasil belum selesai."}), 409
        path = job["visual_path"]

    return send_file(
        path,
        mimetype="application/x-ndjson",
        as_attachment=True,
        download_name="visuals.jsonl",
    )


if __name__ == "__main__":
    # Development only. Gunakan WSGI server dan job queue untuk deployment.
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False,
    )