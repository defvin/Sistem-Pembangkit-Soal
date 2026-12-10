import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import chromadb

from config import (
    CHROMA_DB_PATH,
    CP_COLLECTION_NAME,
    TEXT_COLLECTION_NAME,
    VISUAL_COLLECTION_NAME,
)

chroma_client = chromadb.PersistentClient(path=CHROMA_DB_PATH)

collection_names = [
    TEXT_COLLECTION_NAME,
    VISUAL_COLLECTION_NAME,
    CP_COLLECTION_NAME,
]

print("=" * 60)
print("CEK HNSW SPACE PER COLLECTION")
print("=" * 60)

for name in collection_names:
    try:
        col = chroma_client.get_collection(name=name)
        metadata = col.metadata or {}
        space = metadata.get("hnsw:space", "l2 (default)")

        print(f"\nCollection : {name}")
        print(f"Jumlah data: {col.count()}")
        print(f"Metadata   : {metadata}")
        print(f"Space      : {space}")

        if space == "l2 (default)":
            print("Status     : PERLU PERHATIAN, rumus similarity = 1 - distance tidak tepat")
        elif space in ("cosine", "ip"):
            print("Status     : OK, rumus similarity = 1 - distance sudah tepat")
        else:
            print(f"Status     : Space tidak dikenali ({space})")

    except Exception as e:
        print(f"\nCollection : {name}")
        print(f"Error      : {e}")

print("\n" + "=" * 60)
results = retrieve_multimodal("sumber energi manusia", top_k=10)
for r in results:
    print(r["source_type"], r["chapter"], round(r["similarity"], 3), round(r["score"], 3), r["content"][:80])