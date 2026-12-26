import chromadb
import os

DB_PATH = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "chroma_db"
    )
)

print("=" * 60)
print("PENGUJIAN KONEKSI CHROMADB")
print("=" * 60)

print("Lokasi database:", DB_PATH)

if not os.path.exists(DB_PATH):
    raise FileNotFoundError(
        f"Folder database tidak ditemukan: {DB_PATH}"
    )

client = chromadb.PersistentClient(path=DB_PATH)

collections = client.list_collections()

print("\nDatabase berhasil dibuka.")
print("Jumlah collection:", len(collections))

for collection in collections:
    print("\nNama collection:", collection.name)
    print("Jumlah data:", collection.count())