
from services.retrieval_service import retrieve_text

query = "Sifat-sifat cahaya dan bagaimana cahaya merambat"

print("=" * 70)
print("PENGUJIAN RETRIEVAL TEKS IPAS")
print("=" * 70)

results = retrieve_text(query, top_k=5)

for index, item in enumerate(results, start=1):
    metadata = item["metadata"]

    print(f"\nRANK: {index}")
    print(f"ID: {item['id']}")
    print(f"Similarity: {item['similarity']:.4f}")
    print(f"Chapter: {metadata.get('chapter')}")
    print(f"Topic: {metadata.get('topic')}")
    print(f"Page: {metadata.get('page')}")

    print("\nISI CHUNK:")
    print(item["content"])

    print("-" * 70)
