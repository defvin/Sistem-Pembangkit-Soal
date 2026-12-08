
import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")
model = os.getenv("GEMINI_MODEL")

if not api_key:
    raise RuntimeError("GEMINI_API_KEY tidak terbaca")

if not model:
    raise RuntimeError("GEMINI_MODEL tidak terbaca")

client = genai.Client(api_key=api_key)

print("Model yang diuji:", model)

try:
    response = client.models.generate_content(
        model=model,
        contents="Balas dengan satu kata: BERHASIL"
    )

    print("Respons Gemini:")
    print(response.text)

except Exception as e:
    print("Request Gemini gagal:")
    print(e)
