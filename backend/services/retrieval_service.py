from collections import defaultdict
import chromadb
from sentence_transformers import SentenceTransformer
import sys
from pathlib import Path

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

def retrieve_multimodal(
    query: str,
    top_k: int = RETRIEVAL_TOP_K,
    per_source_k: int | None = None,
    visual_weight: float = 1.0,
    chapter_boost: float = 0.03,
    min_similarity: float | None = None,
) -> dict:
    """
    Bab dipilih dari text dan visual saja, lalu CP diambil dari bab tersebut.
    """
    fetch_k = per_source_k if per_source_k is not None else top_k

    # 1. Kandidat dari text dan visual
    text_chunks = retrieve_text(query, top_k=fetch_k)
    visual_chunks = retrieve_visual(query, top_k=fetch_k)
    candidates = text_chunks + visual_chunks

    # 2. Skor bab = similarity tertinggi (bukan jumlah)
    chapter_scores = {}
    for c in candidates:
        ch = c.get("chapter")
        if ch is None:
            continue
        weight = visual_weight if c["source_type"] == "visual" else 1.0
        value = c["similarity"] * weight
        chapter_scores[ch] = max(chapter_scores.get(ch, float("-inf")), value)

    dominant_chapter = (
        max(chapter_scores, key=chapter_scores.get) if chapter_scores else None
    )

    # 3. Skor akhir chunk dengan bonus bab dominan
    for c in candidates:
        weight = visual_weight if c["source_type"] == "visual" else 1.0
        bonus = chapter_boost if c.get("chapter") == dominant_chapter else 0.0
        c["score"] = c["similarity"] * weight + bonus

    if min_similarity is not None:
        candidates = [c for c in candidates if c["similarity"] >= min_similarity]

    candidates.sort(key=lambda x: x["score"], reverse=True)
    chunks = candidates[:top_k]

    # 4. CP hanya diambil dari bab dominan
    cp = None
    if dominant_chapter is not None:
        cp_results = retrieve_cp(query, top_k=1, chapters=[dominant_chapter])
        cp = cp_results[0] if cp_results else None

    return {
        "dominant_chapter": dominant_chapter,
        "chunks": chunks,
        "cp": cp,
    }

