from collections import defaultdict
import chromadb
from sentence_transformers import SentenceTransformer
import sys
from pathlib import Path
import json

sys.path.append(str(Path(__file__).resolve().parent.parent))

from config import (
    CHROMA_DB_PATH,
    CP_COLLECTION_NAME,
    TEXT_COLLECTION_NAME,
    VISUAL_COLLECTION_NAME,
    EMBEDDING_MODEL,
    RETRIEVAL_TOP_K,
)

# Inisialisasi model dan database satu kali
embedding_model = SentenceTransformer(EMBEDDING_MODEL)

chroma_client = chromadb.PersistentClient(
    path=CHROMA_DB_PATH
)

text_collection = chroma_client.get_collection(
    name=TEXT_COLLECTION_NAME
)

visual_collection = chroma_client.get_collection(
    name=VISUAL_COLLECTION_NAME
)

cp_collection = chroma_client.get_collection(
    name=CP_COLLECTION_NAME
)


def _encode_query(query: str) -> list[float]:
    if not query or not query.strip():
        raise ValueError("Query tidak boleh kosong.")

    return embedding_model.encode(
        query.strip(),
        normalize_embeddings=True
    ).tolist()


def _query_collection(
    collection,
    query_embedding: list[float],
    top_k: int,
    source_type: str,
    where: dict | None = None,
) -> list[dict]:
    if top_k <= 0:
        return []

    query_kwargs = {
        "query_embeddings": [query_embedding],
        "n_results": top_k,
        "include": ["documents", "metadatas", "distances"],
    }
    if where:
        query_kwargs["where"] = where

    results = collection.query(**query_kwargs)

    ids = results.get("ids", [[]])[0]
    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]

    chunks = []
    for chunk_id, document, metadata, distance in zip(
        ids, documents, metadatas, distances
    ):
        similarity = 1.0 - float(distance)
        enriched_metadata = dict(metadata or {})
        enriched_metadata.setdefault("source_type", source_type)

        chunks.append({
            "id": chunk_id,
            "content": document,
            "source_type": source_type,
            "chapter": enriched_metadata.get("chapter"),
            "metadata": enriched_metadata,
            "distance": float(distance),
            "similarity": similarity,
        })

    return chunks


def _build_chapter_where(chapters: list) -> dict | None:
    valid_chapters = [ch for ch in chapters if ch is not None]
    if not valid_chapters:
        return None
    if len(valid_chapters) == 1:
        return {"chapter": valid_chapters[0]}
    return {"chapter": {"$in": valid_chapters}}


def _rank_chapters_by_consensus(
    cp_chunks: list[dict],
    text_chunks: list[dict],
    visual_chunks: list[dict],
    cp_anchor_weight: float = 1.0,
    visual_weight: float = 1.0,
) -> dict:
    """
    Skor bab = similarity tertinggi dari chunk bab tersebut (bukan jumlah),
    sehingga bab yang paling relevan menang, bukan yang paling ramai.
    """
    chapter_scores = {}

    groups = [
        (cp_chunks, cp_anchor_weight),
        (text_chunks, 1.0),
        (visual_chunks, visual_weight),
    ]

    for chunks, weight in groups:
        for chunk in chunks:
            ch = chunk.get("chapter")
            if ch is None:
                continue
            value = chunk["similarity"] * weight
            chapter_scores[ch] = max(chapter_scores.get(ch, float("-inf")), value)

    return chapter_scores


def retrieve_text(
    query: str,
    top_k: int = RETRIEVAL_TOP_K,
    chapters: list | None = None,
) -> list[dict]:
    query_embedding = _encode_query(query)
    where = _build_chapter_where(chapters) if chapters else None
    return _query_collection(
        collection=text_collection,
        query_embedding=query_embedding,
        top_k=top_k,
        source_type="text",
        where=where,
    )


def retrieve_visual(
    query: str,
    top_k: int = RETRIEVAL_TOP_K,
    chapters: list | None = None,
) -> list[dict]:
    query_embedding = _encode_query(query)
    where = _build_chapter_where(chapters) if chapters else None
    return _query_collection(
        collection=visual_collection,
        query_embedding=query_embedding,
        top_k=top_k,
        source_type="visual",
        where=where,
    )


def retrieve_cp(
    query: str,
    top_k: int = RETRIEVAL_TOP_K,
    chapters: list | None = None,
) -> list[dict]:
    query_embedding = _encode_query(query)
    where = _build_chapter_where(chapters) if chapters else None
    return _query_collection(
        collection=cp_collection,
        query_embedding=query_embedding,
        top_k=top_k,
        source_type="cp",
        where=where,
    )
def retrieve_cp_for_chunks(
    source_chunks: list[dict],
    query: str,
    top_k: int = RETRIEVAL_TOP_K,
) -> list[dict]:
    """
    Mengambil CP yang memiliki nilai chapter sesuai dengan chunk teks/visual yang ditemukan.
    """
    seen = set()
    chapters = []
    for chunk in source_chunks:
        chapter = chunk.get("chapter")
        if chapter is None:
            chapter = (chunk.get("metadata") or {}).get("chapter")
        if chapter is not None and chapter not in seen:
            seen.add(chapter)
            chapters.append(chapter)

    if not chapters:
        return []

    return retrieve_cp(query=query, top_k=top_k, chapters=chapters)

def _parse_relation_ids(value):
    """Mengubah metadata relasi menjadi list ID."""

    if not value:
        return []

    if isinstance(value, list):
        return [str(item) for item in value if item]

    if isinstance(value, str):
        try:
            parsed = json.loads(value)

            if isinstance(parsed, list):
                return [
                    str(item)
                    for item in parsed
                    if item
                ]

        except json.JSONDecodeError:
            return []

    return []


def _get_chunks_by_ids(collection, chunk_ids, source_type):
    """Mengambil chunk berdasarkan ID relasi."""

    if not chunk_ids:
        return []

    results = collection.get(
        ids=list(set(chunk_ids)),
        include=["documents", "metadatas"]
    )

    chunks = []

    for chunk_id, document, metadata in zip(
        results.get("ids", []),
        results.get("documents", []),
        results.get("metadatas", [])
    ):
        metadata = dict(metadata or {})

        chunks.append({
            "id": chunk_id,
            "content": document,
            "source_type": source_type,
            "chapter": metadata.get("chapter"),
            "metadata": metadata,
            "distance": None,
            "similarity": None,
            "score": None,
            "retrieval_method": "relation"
        })

    return chunks


def retrieve_related_chunks(semantic_chunks):
    """
    Mengambil pasangan teks dan visual berdasarkan
    visual_chunk_ids dan text_chunk_ids.
    """

    related_text_ids = set()
    related_visual_ids = set()

    # Membaca relasi dari hasil semantic retrieval
    for chunk in semantic_chunks:

        metadata = chunk.get("metadata") or {}

        if chunk["source_type"] == "text":

            visual_ids = _parse_relation_ids(
                metadata.get("visual_chunk_ids")
            )

            related_visual_ids.update(visual_ids)

        elif chunk["source_type"] == "visual":

            text_ids = _parse_relation_ids(
                metadata.get("text_chunk_ids")
            )

            related_text_ids.update(text_ids)

    # Mengambil pasangan dari ChromaDB
    related_texts = _get_chunks_by_ids(
        text_collection,
        list(related_text_ids),
        "text"
    )

    related_visuals = _get_chunks_by_ids(
        visual_collection,
        list(related_visual_ids),
        "visual"
    )

    # Menghindari duplikasi
    existing_ids = {
        (chunk["source_type"], chunk["id"])
        for chunk in semantic_chunks
    }

    related_chunks = []

    for chunk in related_texts + related_visuals:

        key = (
            chunk["source_type"],
            chunk["id"]
        )

        if key not in existing_ids:
            existing_ids.add(key)
            related_chunks.append(chunk)

    return related_chunks



def retrieve_multimodal(
    query: str,
    top_k: int = RETRIEVAL_TOP_K,
    per_source_k: int | None = None,
    visual_weight: float = 1.0,
    chapter_boost: float = 0.03,
    min_similarity: float | None = None,
) -> dict:

    fetch_k = (
        per_source_k
        if per_source_k is not None
        else top_k
    )

    # 1. Semantic retrieval teks dan visual
    text_chunks = retrieve_text(
        query,
        top_k=fetch_k
    )

    visual_chunks = retrieve_visual(
        query,
        top_k=fetch_k
    )

    candidates = text_chunks + visual_chunks

    # 2. Menentukan bab dominan
    chapter_scores = {}

    for chunk in candidates:

        chapter = chunk.get("chapter")

        if chapter is None:
            continue

        weight = (
            visual_weight
            if chunk["source_type"] == "visual"
            else 1.0
        )

        value = chunk["similarity"] * weight

        chapter_scores[chapter] = max(
            chapter_scores.get(
                chapter,
                float("-inf")
            ),
            value
        )

    dominant_chapter = (
        max(chapter_scores, key=chapter_scores.get)
        if chapter_scores
        else None
    )

    # 3. Menghitung skor semantic retrieval
    for chunk in candidates:

        weight = (
            visual_weight
            if chunk["source_type"] == "visual"
            else 1.0
        )

        bonus = (
            chapter_boost
            if chunk.get("chapter") == dominant_chapter
            else 0.0
        )

        chunk["score"] = (
            chunk["similarity"] * weight + bonus
        )

        chunk["retrieval_method"] = "semantic"

    # 4. Filter similarity
    if min_similarity is not None:

        candidates = [
            chunk
            for chunk in candidates
            if chunk["similarity"] >= min_similarity
        ]

    # 5. Ranking semantic chunks
    candidates.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    semantic_chunks = candidates[:top_k]

    # 6. Relational retrieval
    related_chunks = retrieve_related_chunks(
        semantic_chunks
    )

    # 7. Membatasi pasangan relasi pada bab dominan
    if dominant_chapter is not None:

        related_chunks = [
            chunk
            for chunk in related_chunks
            if chunk.get("chapter") == dominant_chapter
        ]

    # 8. Menggabungkan hasil retrieval
    final_chunks = semantic_chunks + related_chunks

    # 9. Retrieval CP berdasarkan bab dominan
    cp = None

    if dominant_chapter is not None:

        cp_results = retrieve_cp(
            query=query,
            top_k=1,
            chapters=[dominant_chapter]
        )

        cp = cp_results[0] if cp_results else None

    return {
        "dominant_chapter": dominant_chapter,
        "chunks": final_chunks,
        "semantic_chunks": semantic_chunks,
        "related_chunks": related_chunks,
        "cp": cp
    }


