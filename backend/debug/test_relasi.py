
import json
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

text_collection = chroma_client.get_collection(TEXT_COLLECTION_NAME)
visual_collection = chroma_client.get_collection(VISUAL_COLLECTION_NAME)
cp_collection = chroma_client.get_collection(CP_COLLECTION_NAME)

def _parse_relation_ids(value) -> list[str]:
    """
    Membaca ID relasi yang tersimpan sebagai list
    atau string JSON dalam metadata ChromaDB.
    """
    if not value:
        return []

    if isinstance(value, list):
        return [str(item) for item in value if item]

    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(item) for item in parsed if item]
        except json.JSONDecodeError:
            return []

    return []


def _get_chunks_by_ids(
    collection,
    chunk_ids: list[str],
    source_type: str,
) -> list[dict]:

    if not chunk_ids:
        return []

    results = collection.get(
        ids=list(set(chunk_ids)),
        include=["documents", "metadatas"],
    )

    chunks = []

    for chunk_id, document, metadata in zip(
        results.get("ids", []),
        results.get("documents", []),
        results.get("metadatas", []),
    ):
        enriched_metadata = dict(metadata or {})
        enriched_metadata.setdefault("source_type", source_type)

        chunks.append({
            "id": chunk_id,
            "content": document,
            "source_type": source_type,
            "chapter": enriched_metadata.get("chapter"),
            "metadata": enriched_metadata,
            "distance": None,
            "similarity": None,
            "score": None,
            "retrieval_method": "relation",
        })

    return chunks


def retrieve_related_chunks(
    text_chunks: list[dict],
    visual_chunks: list[dict],
) -> list[dict]:
    """
    Mengambil pasangan chunk berdasarkan relasi ID
    dari kedua collection ChromaDB.
    """

    related_visual_ids = set()
    related_text_ids = set()

    # Relasi dari teks menuju visual
    for chunk in text_chunks:
        metadata = chunk.get("metadata") or {}

        visual_ids = _parse_relation_ids(
            metadata.get("visual_chunk_ids")
        )

        related_visual_ids.update(visual_ids)

    # Relasi dari visual menuju teks
    for chunk in visual_chunks:
        metadata = chunk.get("metadata") or {}

        text_ids = _parse_relation_ids(
            metadata.get("text_chunk_ids")
        )

        related_text_ids.update(text_ids)

    # Ambil pasangan dari masing-masing collection
    related_visuals = _get_chunks_by_ids(
        visual_collection,
        list(related_visual_ids),
        "visual",
    )

    related_texts = _get_chunks_by_ids(
        text_collection,
        list(related_text_ids),
        "text",
    )

    # Gabungkan tanpa duplikasi berdasarkan tipe dan ID
    existing_keys = {
        (chunk["source_type"], chunk["id"])
        for chunk in text_chunks + visual_chunks
    }

    related_chunks = []

    for chunk in related_texts + related_visuals:
        key = (chunk["source_type"], chunk["id"])

        if key not in existing_keys:
            existing_keys.add(key)
            related_chunks.append(chunk)

    return related_chunks

text_data = text_collection.get(
    ids=["IPAS_CHUNK_0001"],
    include=["metadatas"]
)

visual_data = visual_collection.get(
    ids=["IPAS_VISUAL_CHUNK_0001"],
    include=["metadatas"]
)

print("METADATA TEKS:")
print(text_data["metadatas"])

print("\nMETADATA VISUAL:")

print(visual_data["metadatas"])