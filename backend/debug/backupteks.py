# backup_teks.py
import json
import chromadb
from config import CHROMA_DB_PATH, TEXT_COLLECTION_NAME

client = chromadb.PersistentClient(path=CHROMA_DB_PATH)
col = client.get_collection(name=TEXT_COLLECTION_NAME)

data = col.get(include=["embeddings", "documents", "metadatas"])

backup = {
    "ids": data["ids"],
    "embeddings": [list(map(float, e)) for e in data["embeddings"]] if data["embeddings"] is not None else None,
    "documents": data["documents"],
    "metadatas": data["metadatas"],
}

with open("backup_ipas_teks.json", "w", encoding="utf-8") as f:
    json.dump(backup, f, ensure_ascii=False)

print(f"Backup selesai: {len(backup['ids'])} data")
print("Embedding tersedia:", backup["embeddings"] is not None)