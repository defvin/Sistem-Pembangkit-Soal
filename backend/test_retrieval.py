from services.retrieval_service import (
    cp_collection,
    retrieve_multimodal,
    retrieve_text,
    retrieve_visual,
    text_collection,
    visual_collection,
)

query = "Sifat-sifat cahaya dan bagaimana cahaya merambat"

def print_chunks(title, chunks):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)
    if not chunks:
        print("(kosong)")
        return

    for idx, item in enumerate(chunks, start=1):
        meta = item.get("metadata") or {}
        sim = item.get("similarity")
        sim_str = f"{sim:.4f}" if isinstance(sim, (int, float)) else "-"
        print(
            f"[{idx}] type={item.get('source_type')} | "
            f"method={item.get('retrieval_method', '-')} | "
            f"id={item.get('id')} | sim={sim_str} | "
            f"chapter={item.get('chapter')} (key={item.get('chapter_key')}) | "
            f"page={meta.get('page') or meta.get('book_page')}"
        )
        print("    rel_visual:", meta.get("visual_chunk_ids"))
        print("    rel_text:  ", meta.get("text_chunk_ids"))
        print("    content:   ", (item.get("content") or "").strip()[:220])

print("Collection counts ->", {
    "text": text_collection.count(),
    "visual": visual_collection.count(),
    "cp": cp_collection.count(),
})

text_res = retrieve_text(query, top_k=5)
visual_res = retrieve_visual(query, top_k=5)
mm_res = retrieve_multimodal(query, top_k=5, min_visual_slots=1)

print_chunks("DIRECT TEXT", text_res)
print_chunks("DIRECT VISUAL", visual_res)
print_chunks("MULTIMODAL: SEMANTIC", mm_res["semantic_chunks"])
print_chunks("MULTIMODAL: RELATED", mm_res["related_chunks"])
print_chunks("MULTIMODAL: FINAL CHUNKS", mm_res["chunks"])
print("\nDominant chapter:", mm_res["dominant_chapter"])
print("CP ID:", (mm_res["cp"] or {}).get("id"))