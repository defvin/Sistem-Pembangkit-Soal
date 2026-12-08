
import chromadb
from sentence_transformers import SentenceTransformer

from config import (
    CHROMA_DB_PATH,
    TEXT_COLLECTION_NAME,
    EMBEDDING_MODEL,
    RETRIEVAL_TOP_K
)


# Inisialisasi model dan database satu kali
embedding_model = SentenceTransformer(EMBEDDING_MODEL)

chroma_client = chromadb.PersistentClient(
    path=CHROMA_DB_PATH
)

text_collection = chroma_client.get_collection(
    name=TEXT_COLLECTION_NAME
)


def retrieve_text(query, top_k=RETRIEVAL_TOP_K):
    """
    Mengambil konteks teks IPAS berdasarkan semantic similarity.
    """

    if not query or not query.strip():
        raise ValueError("Query tidak boleh kosong.")

    # Mengubah query menjadi embedding
    query_embedding = embedding_model.encode(
        query.strip(),
        normalize_embeddings=True
    ).tolist()

    # Retrieval dari ChromaDB
    results = text_collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        include=[
            "documents",
            "metadatas",
            "distances"
        ]
    )

    retrieved_chunks = []

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]
    ids = results.get("ids", [[]])[0]

    for chunk_id, document, metadata, distance in zip(
        ids,
        documents,
        metadatas,
        distances
    ):
        # Berlaku jika collection menggunakan cosine distance
        similarity = 1 - distance

        retrieved_chunks.append({
            "id": chunk_id,
            "content": document,
            "metadata": metadata or {},
            "distance": float(distance),
            "similarity": float(similarity)
        })

    return retrieved_chunks
