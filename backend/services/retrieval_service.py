from collections import defaultdict
import json
import logging
import re
import sys
from pathlib import Path
import chromadb
from sentence_transformers import SentenceTransformer

sys.path.append(str(Path(__file__).resolve().parent.parent))

from config import (
    CHROMA_DB_PATH,
    CP_COLLECTION_NAME,
    EMBEDDING_MODEL,
    RETRIEVAL_TOP_K,
    TEXT_COLLECTION_NAME,
    VISUAL_COLLECTION_NAME,
)

logger = logging.getLogger(__name__)

# Inisialisasi model dan database satu kali[cite: 3]
embedding_model = SentenceTransformer(EMBEDDING_MODEL)

chroma_client = chromadb.PersistentClient(path=CHROMA_DB_PATH)

text_collection = chroma_client.get_collection(name=TEXT_COLLECTION_NAME)
visual_collection = chroma_client.get_collection(name=VISUAL_COLLECTION_NAME)
cp_collection = chroma_client.get_collection(name=CP_COLLECTION_NAME)


def _normalize_chapter(chapter) -> str | None:
    if chapter is None:
        return None
    raw = str(chapter).strip().lower()
    if not raw:
        return None
    match = re.search(r"(?:bab\s*)?(\d+[a-z]?)$", raw)
    return match.group(1) if match else re.sub(r"\s+", " ", raw)


def _encode_query(query: str) -> list[float]:
    if not query or not query.strip():
        raise ValueError("Query tidak boleh kosong.")
    return embedding_model.encode(query.strip(), normalize_embeddings=True).tolist()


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
        chapter = enriched_metadata.get("chapter")

        chunks.append(
            {
                "id": chunk_id,
                "content": document,
                "source_type": source_type,
                "chapter": chapter,
                "chapter_key": _normalize_chapter(chapter),
                "metadata": enriched_metadata,
                "distance": float(distance),
                "similarity": similarity,
            }
        )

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
    chapter_scores = {}
    groups = [
        (cp_chunks, cp_anchor_weight),
        (text_chunks, 1.0),
        (visual_chunks, visual_weight),
    ]

    for chunks, weight in groups:
        for chunk in chunks:
            ch_key = chunk.get("chapter_key") or _normalize_chapter(chunk.get("chapter"))
            if ch_key is None:
                continue
            value = chunk["similarity"] * weight
            chapter_scores[ch_key] = max(chapter_scores.get(ch_key, float("-inf")), value)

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
    seen = set()
    chapters = []
    for chunk in source_chunks:
        chapter = chunk.get("chapter")
        if chapter is None:
            chapter = (chunk.get("metadata") or {}).get("chapter")
        ch_key = _normalize_chapter(chapter)
        if chapter is not None and ch_key not in seen:
            seen.add(ch_key)
            chapters.append(chapter)

    if not chapters:
        return []

    return retrieve_cp(query=query, top_k=top_k, chapters=chapters)


def _parse_relation_ids(value) -> list[str]:
    if not value:
        return []

    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if item is not None and str(item).strip()]

    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []

        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [
                        str(item).strip()
                        for item in parsed
                        if item is not None and str(item).strip()
                    ]
            except json.JSONDecodeError:
                pass

        return [token.strip() for token in re.split(r"[,;|]", raw) if token.strip()]

    return []


def _get_chunks_by_ids(collection, chunk_ids: list[str], source_type: str) -> list[dict]:
    unique_ids = list(dict.fromkeys(cid.strip() for cid in chunk_ids if cid and cid.strip()))
    if not unique_ids:
        return []

    results = collection.get(ids=unique_ids, include=["documents", "metadatas"])
    found_ids = set(results.get("ids", []))
    missing_ids = [cid for cid in unique_ids if cid not in found_ids]
    if missing_ids:
        logger.warning(
            "ID relasi %s tidak ditemukan di koleksi %s: %s",
            source_type,
            collection.name,
            missing_ids,
        )

    chunks = []
    for chunk_id, document, metadata in zip(
        results.get("ids", []),
        results.get("documents", []),
        results.get("metadatas", []),
    ):
        enriched_metadata = dict(metadata or {})
        enriched_metadata.setdefault("source_type", source_type)
        chapter = enriched_metadata.get("chapter")

        chunks.append(
            {
                "id": chunk_id,
                "content": document,
                "source_type": source_type,
                "chapter": chapter,
                "chapter_key": _normalize_chapter(chapter),
                "metadata": enriched_metadata,
                "distance": None,
                "similarity": None,
                "score": None,
                "retrieval_method": "relation",
            }
        )

    return chunks


def retrieve_related_chunks(semantic_chunks: list[dict]) -> list[dict]:
    related_text_ids: list[str] = []
    related_visual_ids: list[str] = []

    for chunk in semantic_chunks:
        metadata = chunk.get("metadata") or {}
        if chunk.get("source_type") == "text":
            related_visual_ids.extend(_parse_relation_ids(metadata.get("visual_chunk_ids")))
        elif chunk.get("source_type") == "visual":
            related_text_ids.extend(_parse_relation_ids(metadata.get("text_chunk_ids")))

    related_texts = _get_chunks_by_ids(text_collection, related_text_ids, "text")
    related_visuals = _get_chunks_by_ids(visual_collection, related_visual_ids, "visual")

    existing_ids = {
        (chunk.get("source_type"), str(chunk.get("id")))
        for chunk in semantic_chunks
    }

    related_chunks = []
    for chunk in related_texts + related_visuals:
        key = (chunk["source_type"], str(chunk["id"]))
        if key not in existing_ids:
            existing_ids.add(key)
            related_chunks.append(chunk)

    return related_chunks


def _select_semantic_chunks(
    candidates: list[dict],
    top_k: int,
    min_visual_slots: int,
) -> list[dict]:
    if top_k <= 0 or not candidates:
        return []

    ranked = sorted(candidates, key=lambda x: x["score"], reverse=True)
    visual_candidates = [c for c in ranked if c["source_type"] == "visual"]

    selected: list[dict] = []
    selected_keys: set[tuple[str, str]] = set()

    visual_quota = min(max(0, min_visual_slots), len(visual_candidates), top_k)
    for chunk in visual_candidates[:visual_quota]:
        key = (chunk["source_type"], str(chunk["id"]))
        selected.append(chunk)
        selected_keys.add(key)

    for chunk in ranked:
        if len(selected) >= top_k:
            break
        key = (chunk["source_type"], str(chunk["id"]))
        if key not in selected_keys:
            selected.append(chunk)
            selected_keys.add(key)

    return selected


def retrieve_multimodal(
    query: str,
    top_k: int = RETRIEVAL_TOP_K,
    per_source_k: int | None = None,
    visual_weight: float = 1.0,
    chapter_boost: float = 0.03,
    min_similarity: float | None = None,
    min_visual_slots: int = 1,
) -> dict:
    fetch_k = per_source_k if per_source_k is not None else top_k

    text_chunks = retrieve_text(query, top_k=fetch_k)
    visual_chunks = retrieve_visual(query, top_k=fetch_k)

    if not visual_chunks:
        logger.warning(
            "Koleksi visual (%s) tidak mengembalikan chunk untuk query=%r (count=%d).",
            VISUAL_COLLECTION_NAME,
            query,
            visual_collection.count(),
        )

    candidates = text_chunks + visual_chunks

    chapter_scores = {}
    for chunk in candidates:
        ch_key = chunk.get("chapter_key")
        if ch_key is None:
            continue
        weight = visual_weight if chunk["source_type"] == "visual" else 1.0
        value = chunk["similarity"] * weight
        chapter_scores[ch_key] = max(chapter_scores.get(ch_key, float("-inf")), value)

    dominant_chapter_key = (
        max(chapter_scores, key=chapter_scores.get) if chapter_scores else None
    )
    dominant_chapter = next(
        (c.get("chapter") for c in candidates if c.get("chapter_key") == dominant_chapter_key),
        None,
    )

    for chunk in candidates:
        weight = visual_weight if chunk["source_type"] == "visual" else 1.0
        bonus = chapter_boost if chunk.get("chapter_key") == dominant_chapter_key else 0.0
        chunk["score"] = chunk["similarity"] * weight + bonus
        chunk["retrieval_method"] = "semantic"

    if min_similarity is not None:
        candidates = [c for c in candidates if c["similarity"] >= min_similarity]

    effective_visual_slots = min_visual_slots if top_k >= 2 else 0
    semantic_chunks = _select_semantic_chunks(
        candidates=candidates,
        top_k=top_k,
        min_visual_slots=effective_visual_slots,
    )

    related_chunks = retrieve_related_chunks(semantic_chunks)

    if dominant_chapter_key is not None:
        related_chunks = [
            chunk
            for chunk in related_chunks
            if chunk.get("chapter_key") == dominant_chapter_key
            or chunk.get("chapter_key") is None
        ]

    final_chunks = semantic_chunks + related_chunks

    cp = None
    if dominant_chapter is not None:
        cp_results = retrieve_cp(query=query, top_k=1, chapters=[dominant_chapter])
        if not cp_results and dominant_chapter_key:
            cp_results = retrieve_cp(query=query, top_k=1, chapters=[dominant_chapter_key])
        cp = cp_results[0] if cp_results else None

    return {
        "dominant_chapter": dominant_chapter,
        "chunks": final_chunks,
        "semantic_chunks": semantic_chunks,
        "related_chunks": related_chunks,
        "cp": cp,
    }