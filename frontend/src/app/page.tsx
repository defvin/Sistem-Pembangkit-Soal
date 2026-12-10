
"use client";

import { useState } from "react";

export default function LoginPage() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  
const handleLogin = async (e: React.FormEvent<HTMLFormElement>) => {
  e.preventDefault();
  setError("");

  if (!username.trim() || !password) {
    setError("Username dan password wajib diisi.");
    return;
  }

  const apiUrl = process.env.NEXT_PUBLIC_API_URL;

  if (!apiUrl) {
    setError("Konfigurasi alamat backend belum ditemukan.");
    console.error("NEXT_PUBLIC_API_URL belum dikonfigurasi.");
    return;
  }

  setLoading(true);

  try {
    const response = await fetch(`${apiUrl}/api/login`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      credentials: "include",
      body: JSON.stringify({
        username: username.trim(),
        password,
      }),
    });

    const contentType = response.headers.get("content-type") || "";

    if (!contentType.includes("application/json")) {
      const responseText = await response.text();

      console.error("Respons bukan JSON:", {
        status: response.status,
        url: response.url,
        response: responseText.slice(0, 500),
      });

      setError(
        `Server memberikan respons yang tidak sesuai. Status: ${response.status}. Periksa alamat API dan endpoint Flask.`
      );
      return;
    }

    const result = await response.json();

    if (!response.ok) {
      setError(result.message || "Login gagal.");
      return;
    }

    window.location.href = "/dashboard";

  } catch (err) {
    console.error("Login error:", err);
    setError(
      "Tidak dapat terhubung ke server Flask. Pastikan backend berjalan."
    );
  } finally {
    setLoading(false);
  }
};


  return (
    <main className="login-container">
      <section className="login-brand">
        <div className="brand-content">
          <div className="brand-logo">IQ</div>

          <p className="brand-label">
            EDUCATIONAL TECHNOLOGY
          </p>

          <h1>
            Membuat Soal IPAS
            <br />
            Menjadi Lebih Mudah.
          </h1>

          <p className="brand-description">
            Sistem pembangkitan soal pilihan ganda
            mata pelajaran IPAS kelas V Sekolah Dasar
            dengan dukungan Large Language Model.
          </p>

          <div className="brand-footer">
            Sistem Pembangkitan Soal IPAS
            <br />
            Kelas V Sekolah Dasar
          </div>
        </div>
      </section>

      <section className="login-form-section">
        <div className="login-card">
          <div className="mobile-logo">IQ</div>

          <div className="form-heading">
            <span>SELAMAT DATANG</span>
            <h2>Masuk ke Akun</h2>
            <p>
              Silakan masuk untuk menggunakan
              sistem pembangkitan soal IPAS.
            </p>
          </div>

          <form onSubmit={handleLogin}>
            <div className="form-group">
              <label htmlFor="username">
                Username
              </label>

              <input
                id="username"
                type="text"
                placeholder="Masukkan username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                required
              />
            </div>

            <div className="form-group">
              <label htmlFor="password">
                Password
              </label>

              <div className="password-wrapper">
                <input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  placeholder="Masukkan password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  required
                />

                <button
                  type="button"
                  className="show-password"
                  onClick={() => setShowPassword(!showPassword)}
                >
                  {showPassword ? "Sembunyikan" : "Lihat"}
                </button>
              </div>
            </div>

            {error && (
  <div className="login-error" role="alert">
    {error}
  </div>
)}

<button
  type="submit"
  className="login-button"
  disabled={loading}
>
  {loading ? "Memproses..." : "Masuk"}
</button>
          </form>

          <div className="login-note">
            Akses hanya diperuntukkan bagi guru
            yang memiliki akun terdaftar.
          </div>
        </div>
      </section>
    </main>
  );
}
