
import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ChromaDB
CHROMA_DB_PATH = os.path.join(BASE_DIR, "chroma_db")
TEXT_COLLECTION_NAME = "ipas_teks"
VISUAL_COLLECTION_NAME = "ipas_visual"

# Embedding
EMBEDDING_MODEL = (
    "sentence-transformers/"
    "paraphrase-multilingual-MiniLM-L12-v2"
)

# Retrieval
RETRIEVAL_TOP_K = 5

# OpenAI
OPENAI_API_KEY = os.getenv("GEMINI_API_KEY")
OPENAI_MODEL = os.getenv("GEMINI_MODEL")
