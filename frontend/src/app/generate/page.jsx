"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { generateQuestions } from "@/lib/api";
import styles from "./generate.module.css";

const SNIPPET_MAX_LENGTH = 220;

function getSnippet(text = "", maxLen = SNIPPET_MAX_LENGTH) {
  const clean = String(text).trim();
  if (!clean) {
    return { text: "", truncated: false };
  }
  if (clean.length <= maxLen) {
    return { text: clean, truncated: false };
  }
  return {
    text: `${clean.slice(0, maxLen).trim()}...`,
    truncated: true,
  };
}

export default function GeneratePage() {
  const router = useRouter();
  const apiUrl = process.env.NEXT_PUBLIC_API_URL;

  // State untuk sesi pengguna & navigasi
  const [user, setUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);

  // State untuk form pembangkitan soal
  const [topic, setTopic] = useState("");
  const [number, setNumber] = useState(3);
  const [difficulty, setDifficulty] = useState("mudah");
  const [bloom, setBloom] = useState("C1");

  const [questions, setQuestions] = useState([]);
  const [cpChunks, setCpChunks] = useState([]);
  const [retrievedChunks, setRetrievedChunks] = useState([]);
  const [expandedSources, setExpandedSources] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [deletingId, setDeletingId] = useState(null);

  // Cek sesi login seperti di halaman Dashboard
  useEffect(() => {
    let active = true;

    const checkSession = async () => {
      try {
        const response = await fetch(`${apiUrl}/api/me`, {
          method: "GET",
          credentials: "include",
          cache: "no-store",
        });

        if (!response.ok) {
          router.replace("/");
          return;
        }

        const result = await response.json();

        if (active) {
          setUser(result.user);
        }
      } catch (err) {
        console.error("Session error:", err);
        router.replace("/");
      } finally {
        if (active) {
          setAuthLoading(false);
        }
      }
    };

    checkSession();

    return () => {
      active = false;
    };
  }, [apiUrl, router]);

  // Fungsi Logout
  const handleLogout = async () => {
    setLoggingOut(true);

    try {
      const response = await fetch(`${apiUrl}/api/logout`, {
        method: "POST",
        credentials: "include",
      });

      if (!response.ok) {
        throw new Error("Logout gagal.");
      }

      router.replace("/");
    } catch (err) {
      console.error("Logout error:", err);
      setLoggingOut(false);
      alert("Logout gagal. Silakan coba kembali.");
    }
  };

  // Fungsi Generate Soal
  async function handleGenerate(e) {
    e.preventDefault();

    setLoading(true);
    setError("");
    setQuestions([]);
    setCpChunks([]);
    setRetrievedChunks([]);
    setExpandedSources({});

    try {
      const result = await generateQuestions({
        topic,
        number_of_questions: Number(number),
        difficulty,
        bloom_taxonomy: bloom,
      });

      setQuestions(result.data?.questions || []);
      setCpChunks(result.cp_chunks || []);
      setRetrievedChunks(
        result.retrieved_chunks || result.chunks || result.data?.chunks || [],
      );
    } catch (err) {
      setError(err.message || "Gagal membuat soal.");
    } finally {
      setLoading(false);
    }
  }

  // Toggle tampilkan penuh / ringkas cuplikan chunk
  const toggleSourceExpand = (key) => {
    setExpandedSources((prev) => ({
      ...prev,
      [key]: !prev[key],
    }));
  };

  // Hapus soal dari database dan daftar hasil
  const handleDelete = async (question) => {
    const questionId = Number(question.database_id);

    if (!Number.isInteger(questionId) || questionId <= 0) {
      console.error("Data soal:", question);
      alert("ID database soal tidak valid.");
      return;
    }

    const konfirmasi = confirm(
      `Yakin ingin menghapus Soal ${question.nomor}?`,
    );

    if (!konfirmasi) return;

    setDeletingId(questionId);

    try {
      const response = await fetch(`${apiUrl}/api/questions/${questionId}`, {
        method: "DELETE",
        credentials: "include",
      });

      const result = await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(
          result.message || "Gagal menghapus soal di database.",
        );
      }

      // Hapus soal dari tampilan berdasarkan ID database
      setQuestions((prev) =>
        prev.filter((q) => Number(q.database_id) !== questionId),
      );

      // Bersihkan status sumber yang terbuka
      setExpandedSources({});

      alert("Soal berhasil dihapus.");
    } catch (err) {
      console.error("Delete error:", err);
      alert(err.message || "Terjadi kesalahan saat menghapus soal.");
    } finally {
      setDeletingId(null);
    }
  };

  if (authLoading || !user) {
    return null;
  }

  const cpIdSet = new Set(
    cpChunks.map((item) => String(item.id)).filter(Boolean),
  );

  const chunkMap = new Map();
  [...cpChunks, ...retrievedChunks].forEach((chunk) => {
    if (chunk?.id != null) {
      chunkMap.set(String(chunk.id), chunk);
    }
  });

  const userInitial = (user.nama || "?").charAt(0).toUpperCase();

  return (
    <main className="dashboard-layout">
      {/* Sidebar mengikuti struktur Dashboard */}
      <aside className="dashboard-sidebar">
        <div className="dashboard-brand">
          <div>
            <strong>IPAS Generator</strong>
            <span>Question Generator</span>
          </div>
        </div>

        <div className="sidebar-label">MENU UTAMA</div>

        <nav className="dashboard-nav">
          <a href="/dashboard" className="nav-item">
            <span>▦</span>
            Dashboard
          </a>

          <a href="/generate" className="nav-item active">
            <span>＋</span>
            Buat Soal
          </a>

          <a href="/history" className="nav-item">
            <span>◷</span>
            Riwayat Soal
          </a>
        </nav>

        <div className="sidebar-bottom">
          <button
            className="logout-button"
            onClick={handleLogout}
            disabled={loggingOut}
          >
            <span>↪</span>
            {loggingOut ? "Keluar..." : "Logout"}
          </button>
        </div>
      </aside>

      {/* Konten Utama */}
      <section className="dashboard-main">
        <header className="dashboard-topbar">
          <div>
            <h1>Pembangkitan Soal IPAS</h1>
            <p>
              Buat soal pilihan ganda berdasarkan materi IPAS kelas V
              menggunakan Large Language Model.
            </p>
          </div>

          <div className="dashboard-user">
            <div className="user-avatar">{userInitial}</div>
            <div>
              <strong>{user.nama || "Pengguna"}</strong>
              <span>Guru</span>
            </div>
          </div>
        </header>

        <div className="dashboard-body">
          <section className={styles.formCard}>
            <div className={styles.sectionHeader}>
              <h2>Pengaturan Soal</h2>
              <p>Lengkapi informasi berikut untuk membuat soal.</p>
            </div>

            <form onSubmit={handleGenerate} className={styles.form}>
              <div className={styles.field}>
                <label htmlFor="topic">Topik Materi</label>
                <input
                  id="topic"
                  type="text"
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder="Contoh: Sifat-sifat cahaya"
                  required
                />
              </div>

              <div className={styles.field}>
                <label htmlFor="number">Jumlah Soal</label>
                <input
                  id="number"
                  type="number"
                  min="1"
                  max="20"
                  value={number}
                  onChange={(e) => setNumber(e.target.value)}
                  required
                />
                <span className={styles.helper}>
                  Masukkan jumlah soal antara 1 sampai 20.
                </span>
              </div>

              <div className={styles.fieldGrid}>
                <div className={styles.field}>
                  <label htmlFor="difficulty">Tingkat Kesulitan</label>
                  <select
                    id="difficulty"
                    value={difficulty}
                    onChange={(e) => setDifficulty(e.target.value)}
                  >
                    <option value="mudah">Mudah</option>
                    <option value="sedang">Sedang</option>
                    <option value="sulit">Sulit</option>
                  </select>
                </div>

                <div className={styles.field}>
                  <label htmlFor="bloom">Taksonomi Bloom</label>
                  <select
                    id="bloom"
                    value={bloom}
                    onChange={(e) => setBloom(e.target.value)}
                  >
                    <option value="C1">C1 - Mengingat</option>
                    <option value="C2">C2 - Memahami</option>
                    <option value="C3">C3 - Menerapkan</option>
                    <option value="C4">C4 - Menganalisis</option>
                    <option value="C5">C5 - Mengevaluasi</option>
                    <option value="C6">C6 - Mencipta</option>
                  </select>
                </div>
              </div>

              <button
                type="submit"
                disabled={loading || !topic.trim()}
                className={styles.generateButton}
              >
                {loading ? "Sedang Membuat Soal..." : "✦ Generate Soal"}
              </button>
            </form>
          </section>

          {error && (
            <div className={styles.error}>
              <strong>Terjadi Kesalahan</strong>
              <p>{error}</p>
            </div>
          )}

          {loading && (
            <div className={styles.loading}>
              <div className={styles.spinner}></div>
              <p>Sedang memproses materi dan menyusun soal...</p>
            </div>
          )}

          {cpChunks.length > 0 && (
            <section className={styles.formCard}>
              <div className={styles.sectionHeader}>
                <h2>Capaian Pembelajaran (CP) Terkait</h2>
                <p>Acuan kompetensi berdasarkan bab materi yang ditemukan.</p>
              </div>
              <div>
                {cpChunks.map((cp, idx) => (
                  <div key={cp.id || idx}>
                    <strong>
                      {cp.chapter ?? cp.metadata?.chapter ?? "-"}
                      {cp.id ? ` · ${cp.id}` : ""}
                    </strong>
                    <p>{cp.content}</p>
                  </div>
                ))}
              </div>
            </section>
          )}

          {questions.length > 0 && (
            <section className={styles.resultSection}>
              <div className={styles.resultHeader}>
                <div>
                  <h2>Hasil Pembangkitan Soal</h2>
                  <p>{questions.length} soal ditampilkan</p>
                </div>
                <span className={styles.resultBadge}>
                  {bloom} · {difficulty}
                </span>
              </div>

              {questions.map((question) => {
                const sourceIds = question.source_chunk_ids || [];
                const questionId = Number(question.database_id);
                const isDeleting =
                  Number.isInteger(questionId) && deletingId === questionId;

                return (
                  <article
                    key={question.database_id}
                    className={styles.questionCard}
                  >
                    <div className={styles.questionNumber}>
                      Soal {question.nomor}
                    </div>

                    <h3 className={styles.questionText}>
                      {question.pertanyaan}
                    </h3>

                    <div className={styles.options}>
                      {Object.entries(question.opsi || {}).map(
                        ([option, content]) => {
                          const isCorrect = option === question.kunci_jawaban;

                          return (
                            <div
                              key={option}
                              className={`${styles.option} ${
                                isCorrect ? styles.correctOption : ""
                              }`}
                            >
                              <span className={styles.optionLabel}>{option}</span>
                              <span>{content}</span>
                              {isCorrect && (
                                <span className={styles.correctBadge}>
                                  Kunci Jawaban
                                </span>
                              )}
                            </div>
                          );
                        },
                      )}
                    </div>

                    <div className={styles.explanation}>
                      <strong>Pembahasan</strong>
                      <p>{question.pembahasan_singkat}</p>
                    </div>

                    {sourceIds.length > 0 && (
                      <div className={styles.sources}>
                        <strong>Sumber Acuan & Cuplikan Chunk</strong>
                        <div className={styles.sourceList}>
                          {sourceIds.map((id) => {
                            const strId = String(id);
                            const isCp = cpIdSet.has(strId);
                            const chunk = chunkMap.get(strId);
                            const expandKey = `${question.nomor}-${strId}`;
                            const isExpanded = !!expandedSources[expandKey];
                            const chapter =
                              chunk?.chapter ??
                              chunk?.metadata?.chapter ??
                              null;

                            const topic =
                              chunk?.topic ?? chunk?.metadata?.topic ?? null;

                            const pages =
                              chunk?.pages ?? chunk?.metadata?.pages ?? null;

                            const sourceType =
                              chunk?.source_type ??
                              chunk?.metadata?.source_type ??
                              "text";

                            const rawContent =
                              chunk?.content ??
                              chunk?.text ??
                              chunk?.document ??
                              "";

                            const snippet = getSnippet(rawContent);

                            return (
                              <div key={strId} className={styles.sourceItem}>
                                <div className={styles.sourceMeta}>
                                  <span className={styles.sourceTag}>
                                    {isCp ? `[CP] ${strId}` : strId}
                                  </span>

                                  {chapter && (
                                    <span className={styles.sourceChapter}>
                                      {chapter}-
                                    </span>
                                  )}

                                  {topic && (
                                    <span className={styles.sourceChapter}>
                                      {topic}-
                                    </span>
                                  )}

                                  {pages !== null && (
                                    <span className={styles.sourceChapter}>
                                      Halaman {pages}-
                                    </span>
                                  )}

                                  {!isCp && (
                                    <span className={styles.sourceChapter}>
                                      {sourceType === "visual"
                                        ? "Visual"
                                        : "Teks"}
                                    </span>
                                  )}
                                </div>

                                <p className={styles.sourceSnippet}>
                                  {rawContent
                                    ? isExpanded || !snippet.truncated
                                      ? rawContent
                                      : snippet.text
                                    : "Cuplikan chunk tidak tersedia pada respons retrieval."}
                                </p>

                                {snippet.truncated && (
                                  <button
                                    type="button"
                                    onClick={() => toggleSourceExpand(expandKey)}
                                    className={styles.expandButton}
                                  >
                                    {isExpanded
                                      ? "Sembunyikan"
                                      : "Lihat selengkapnya"}
                                  </button>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    <div className={styles.actionBar}>
                      <button
                        type="button"
                        onClick={() => handleDelete(question)}
                        disabled={isDeleting}
                        className={styles.deleteButton}
                      >
                        {isDeleting ? "Menghapus..." : "🗑 Hapus"}
                      </button>
                    </div>
                  </article>
                );
              })}
            </section>
          )}
        </div>
      </section>
    </main>
  );
}