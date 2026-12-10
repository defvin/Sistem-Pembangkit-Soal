
from services.retrieval_service import retrieve_text
from services.generation_service import generate_questions

# Parameter pengujian
topic = "Sifat-sifat cahaya"
number_of_questions = 3
difficulty = "mudah"
bloom_taxonomy = "C1"

print("Mengambil konteks dari ChromaDB...")

retrieved_chunks = retrieve_text(
    query=topic,
    top_k=5
)

print(f"Jumlah chunk ditemukan: {len(retrieved_chunks)}")

print("\nMenghasilkan soal menggunakan OpenAI API...")

result = generate_questions(
    topic=topic,
    number_of_questions=number_of_questions,
    difficulty=difficulty,
    bloom_taxonomy=bloom_taxonomy,
    retrieved_chunks=retrieved_chunks
)

print("\n" + "=" * 70)
print("HASIL PEMBANGKITAN SOAL")
print("=" * 70)

for question in result["questions"]:
    print(f"\nNomor: {question['nomor']}")
    print(f"Pertanyaan: {question['pertanyaan']}")

    for option, content in question["opsi"].items():
        print(f"{option}. {content}")

    print(f"Kunci jawaban: {question['kunci_jawaban']}")
    print(f"Pembahasan: {question['pembahasan_singkat']}")
    print(f"Sumber: {question['source_chunk_ids']}")

print("\nJumlah soal:", result["generated_count"])
