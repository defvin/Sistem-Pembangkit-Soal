# inspect_chroma.py
"""
Memeriksa isi koleksi ChromaDB: jumlah data, struktur metadata,
tipe nilai chapter, dan hasil query mentah tanpa filter.
"""
from collections import Counter

import chromadb
from sentence_transformers import SentenceTransformer

from config import (
    CHROMA_DB_PATH,
    CP_COLLECTION_NAME,
    TEXT_COLLECTION_NAME,
    VISUAL_COLLECTION_NAME,
    EMBEDDING_MODEL,
)

client = chromadb.PersistentClient(path=CHROMA_DB_PATH)
model = SentenceTransformer(EMBEDDING_MODEL)

collections = {
    "text": TEXT_COLLECTION_NAME,
    "visual": VISUAL_COLLECTION_NAME,
    "cp": CP_COLLECTION_NAME,
}

print("=" * 80)
print("1. DAFTAR KOLEKSI & JUMLAH DATA")
print("=" * 80)
print("Koleksi yang ada di database:", [c.name for c in client.list_collections()])
print()

cols = {}
for label, name in collections.items():
    col = client.get_collection(name=name)
    cols[label] = col
    print(f"[{label}] nama='{name}' jumlah={col.count()} metadata={col.metadata}")
print()

print("=" * 80)
print("2. CONTOH DATA & TIPE METADATA")
print("=" * 80)
for label, col in cols.items():
    data = col.get(limit=2, include=["documents", "metadatas"])
    print(f"--- {label} ---")
    for doc_id, doc, meta in zip(data["ids"], data["documents"], data["metadatas"]):
        print(f"id={doc_id}")
        print(f"  metadata : {meta}")
        print(f"  chapter  : {meta.get('chapter')!r} (tipe: {type(meta.get('chapter')).__name__})")
        print(f"  panjang  : {len(doc or '')} karakter")
        print(f"  awal isi : {(doc or '')[:120]!r}")
    print()

print("=" * 80)
print("3. DISTRIBUSI NILAI CHAPTER PER KOLEKSI")
print("=" * 80)
for label, col in cols.items():
    total = col.count()
    if total == 0:
        print(f"[{label}] kosong")
        continue
    all_meta = col.get(include=["metadatas"])["metadatas"]
    chapter_values = [(m or {}).get("chapter") for m in all_meta]
    types = Counter(type(v).__name__ for v in chapter_values)
    values = Counter(repr(v) for v in chapter_values)
    print(f"[{label}] tipe chapter : {dict(types)}")
    print(f"[{label}] nilai chapter: {dict(values)}")
    print()

print("=" * 80)
print("4. QUERY MENTAH KE KOLEKSI TEKS (TANPA FILTER)")
print("=" * 80)
query = "fungsi tulang rangka"  # ganti dengan query uji Anda
emb = model.encode(query, normalize_embeddings=True).tolist()
for label, col in cols.items():
    if col.count() == 0:
        print(f"[{label}] dilewati karena kosong")
        continue
    res = col.query(
        query_embeddings=[emb],
        n_results=min(5, col.count()),
        include=["metadatas", "distances"],
    )
    print(f"[{label}] top hasil:")
    for i, d, m in zip(res["ids"][0], res["distances"][0], res["metadatas"][0]):
        print(f"   id={i} distance={d:.4f} chapter={m.get('chapter')!r}")
    print()