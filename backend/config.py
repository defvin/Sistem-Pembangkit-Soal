
import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# =====================================================
# CHROMADB
# =====================================================

CHROMA_DB_PATH = os.path.join(BASE_DIR, "chroma_db")

TEXT_COLLECTION_NAME = "ipas_teks"
VISUAL_COLLECTION_NAME = "ipas_visual"
CP_COLLECTION_NAME = "ipas_cp"


# =====================================================
# EMBEDDING MODEL
# =====================================================

EMBEDDING_MODEL = "BAAI/bge-m3"


# =====================================================
# RETRIEVAL
# =====================================================

RETRIEVAL_TOP_K = 5


# =====================================================
# LLM - QWEN3
# =====================================================

LLM_MODEL = os.getenv(
    "LLM_MODEL",
    "Qwen/Qwen3-1.7B"
)

LLM_DEVICE_MAP = "auto"

# Tipe data komputasi model
LLM_DTYPE = "float16"

# Quantization 4-bit
LLM_LOAD_IN_4BIT = True
LLM_BNB_4BIT_QUANT_TYPE = "nf4"
LLM_BNB_4BIT_USE_DOUBLE_QUANT = True
LLM_BNB_4BIT_COMPUTE_DTYPE = "float16"


# =====================================================
# GENERATION CONFIGURATION
# =====================================================

LLM_MAX_NEW_TOKENS = 1024

LLM_TEMPERATURE = 0.3
LLM_TOP_P = 0.8
LLM_DO_SAMPLE = True

LLM_ENABLE_THINKING = False

# Pengaturan pengulangan teks
LLM_REPETITION_PENALTY = 1.05
