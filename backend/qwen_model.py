
import torch

from transformers import (
    AutoTokenizer,
    AutoModelForCausalLM,
    BitsAndBytesConfig
)

from config import (
    LLM_MODEL,
    LLM_DEVICE_MAP,
    LLM_DTYPE,
    LLM_LOAD_IN_4BIT,
    LLM_BNB_4BIT_QUANT_TYPE,
    LLM_BNB_4BIT_USE_DOUBLE_QUANT,
    LLM_BNB_4BIT_COMPUTE_DTYPE
)


def _get_torch_dtype(dtype_name):
    dtype_map = {
        "float16": torch.float16,
        "bfloat16": torch.bfloat16,
        "float32": torch.float32,
        "auto": "auto"
    }

    if dtype_name not in dtype_map:
        raise ValueError(
            f"Tipe data tidak didukung: {dtype_name}"
        )

    return dtype_map[dtype_name]


def load_qwen_model():

    if not torch.cuda.is_available():
        raise RuntimeError(
            "CUDA tidak tersedia. Periksa konfigurasi PyTorch."
        )

    compute_dtype = _get_torch_dtype(
        LLM_BNB_4BIT_COMPUTE_DTYPE
    )

    model_dtype = _get_torch_dtype(
        LLM_DTYPE
    )

    quantization_config = None

    if LLM_LOAD_IN_4BIT:
        quantization_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type=LLM_BNB_4BIT_QUANT_TYPE,
            bnb_4bit_compute_dtype=compute_dtype,
            bnb_4bit_use_double_quant=(
                LLM_BNB_4BIT_USE_DOUBLE_QUANT
            )
        )

    print(f"Memuat tokenizer: {LLM_MODEL}")

    tokenizer = AutoTokenizer.from_pretrained(
        LLM_MODEL
    )

    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    print(f"Memuat model: {LLM_MODEL}")

    model = AutoModelForCausalLM.from_pretrained(
        LLM_MODEL,
        quantization_config=quantization_config,
        dtype=model_dtype,
        device_map=LLM_DEVICE_MAP
    )

    model.eval()

    print("Qwen3 berhasil dimuat!")
    print("GPU:", torch.cuda.get_device_name(0))
    print("Model device:", model.device)

    return tokenizer, model


# Model dimuat satu kali saat modul diimpor.
tokenizer, model = load_qwen_model()
