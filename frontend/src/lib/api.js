
const API_URL = process.env.NEXT_PUBLIC_API_URL;

export async function generateQuestions(payload) {
  const response = await fetch(`${API_URL}/api/generate`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });

  const result = await response.json();

  if (!response.ok) {
    throw new Error(
      result.message || "Gagal membuat soal."
    );
  }

  return result;
}
