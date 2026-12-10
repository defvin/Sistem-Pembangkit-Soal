"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { downloadQuestionsPDF } from "@/lib/exportPdf";
import { useParams, useRouter } from "next/navigation";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:5000";

function HistoryDetailContent() {
  const params = useParams();
  const router = useRouter();
  const historyId = params.id;

  // State sesi pengguna & navigasi
  const [user, setUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);

  // State detail riwayat
  const [history, setHistory] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;

    async function initPage() {
      try {
        // 1. Cek sesi login
        const meResponse = await fetch(`${API_URL}/api/me`, {
          method: "GET",
          credentials: "include",
          cache: "no-store",
        });

        if (!meResponse.ok) {
          router.replace("/");
          return;
        }

        const meResult = await meResponse.json();
        if (active) {
          setUser(meResult.user);
          setAuthLoading(false);
        }

        // 2. Ambil detail riwayat berdasarkan ID
        if (!historyId) return;

        const response = await fetch(`${API_URL}/api/history/${historyId}`, {
          method: "GET",
          credentials: "include",
          headers: {
            "Content-Type": "application/json",
          },
        });

        const result = await response.json();

        if (!response.ok || !result.success) {
          throw new Error(result.message || "Gagal mengambil detail riwayat.");
        }

        if (active) {
          setHistory(result.data);
        }
      } catch (err) {
        if (active) {
          setError(err.message || "Terjadi kesalahan.");
        }
      } finally {
        if (active) {
          setAuthLoading(false);
          setLoading(false);
        }
      }
    }

    initPage();

    return () => {
      active = false;
    };
  }, [historyId, router]);

  const handleLogout = async () => {
    setLoggingOut(true);

    try {
      const response = await fetch(`${API_URL}/api/logout`, {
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

  const handleDownloadPDF = () => {
    if (!history || !history.questions?.length) return;

    downloadQuestionsPDF({
      topic: history.topic,
      difficulty: history.difficulty,
      bloom: history.bloom_taxonomy,
      questions: history.questions,
    });
  };

  function formatDate(dateString) {
    if (!dateString) return "-";

    return new Date(dateString).toLocaleString("id-ID", {
      day: "2-digit",
      month: "long",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  if (authLoading) {
    return (
      <main className="dashboard-loading">
        Memeriksa sesi pengguna...
      </main>
    );
  }

  if (!user) {
    return null;
  }

  const hasQuestions = Boolean(history?.questions?.length);

  return (
    <main className="dashboard-layout">
      {/* Sidebar Kiri (globals.css) */}
      <aside className="dashboard-sidebar">
        <div className="dashboard-brand">
        
          <div>
            <strong>IPAS Generator</strong>
            <span>Question Generator</span>
          </div>
        </div>

        <div className="sidebar-label">MENU UTAMA</div>

        <nav className="dashboard-nav">
          <Link href="/dashboard" className="nav-item">
            <span>▦</span>
            Dashboard
          </Link>

          <Link href="/generate" className="nav-item">
            <span>＋</span>
            Buat Soal
          </Link>

          <Link href="/history" className="nav-item active">
            <span>◷</span>
            Riwayat Soal
          </Link>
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
        {/* Topbar Atas (globals.css) */}
        <header className="dashboard-topbar">
          <div>
            <h1>Detail Riwayat Pembuatan Soal</h1>
            <p>Informasi dan hasil soal yang telah disimpan.</p>
          </div>

          <div className="dashboard-user">
            <div className="user-avatar">
              {user.nama?.charAt(0).toUpperCase()}
            </div>
            <div>
              <strong>{user.nama}</strong>
              <span>Guru</span>
            </div>
          </div>
        </header>

        {/* Isi Halaman */}
        <div className="dashboard-body">
          <Link href="/history" style={styles.backLink}>
            ← Kembali ke Riwayat
          </Link>

          {loading && <p style={styles.statusText}>Memuat detail riwayat...</p>}

          {!loading && error && (
            <div style={styles.errorBox}>
              <p style={styles.errorText}>{error}</p>
              <Link href="/history" style={styles.backButton}>
                Kembali ke Riwayat
              </Link>
            </div>
          )}

          {!loading && !error && !history && (
            <div style={styles.emptyBox}>
              <p>Data riwayat tidak ditemukan.</p>
              <Link href="/history" style={styles.backButton}>
                Kembali ke Riwayat
              </Link>
            </div>
          )}

          {!loading && !error && history && (
            <>
              <section style={styles.infoCard}>
                <h2 style={styles.sectionTitle}>Informasi Pembuatan Soal</h2>

                <div style={styles.infoGrid}>
                  <InfoItem label="Topik" value={history.topic} />
                  <InfoItem label="Jumlah Soal" value={history.question_count} />
                  <InfoItem label="Tingkat Kesulitan" value={history.difficulty} />
                  <InfoItem
                    label="Taksonomi Bloom"
                    value={history.bloom_taxonomy}
                  />
                  <InfoItem
                    label="Tanggal Pembuatan"
                    value={formatDate(history.created_at)}
                  />
                  <InfoItem label="ID Riwayat" value={history.id} />
                </div>
              </section>

              <section style={styles.questionsSection}>
                {/* Header Section + Tombol Download PDF */}
                <div style={styles.questionsHeader}>
                  <h2 style={{ ...styles.sectionTitle, marginBottom: 0 }}>
                    Soal yang Dihasilkan
                  </h2>

                  <div style={styles.actionGroup}>
                    <span style={styles.resultBadge}>
                      {history.bloom_taxonomy || "-"} ·{" "}
                      {history.difficulty || "-"}
                    </span>

                    <button
                      type="button"
                      onClick={handleDownloadPDF}
                      disabled={!hasQuestions}
                      style={{
                        ...styles.downloadButton,
                        ...(!hasQuestions ? styles.downloadButtonDisabled : {}),
                      }}
                    >
                      ↓ Download PDF
                    </button>
                  </div>
                </div>

                {hasQuestions ? (
                  history.questions.map((question, index) => (
                    <article
                      key={question.nomor ?? index}
                      style={styles.questionCard}
                    >
                      <h3 style={styles.questionTitle}>
                        Soal Nomor {question.nomor}
                      </h3>

                      <p style={styles.questionText}>{question.pertanyaan}</p>

                      <div style={styles.options}>
                        {Object.entries(question.opsi || {}).map(
                          ([label, optionText]) => {
                            const isCorrect = label === question.kunci_jawaban;

                            return (
                              <div
                                key={label}
                                style={{
                                  ...styles.option,
                                  ...(isCorrect ? styles.correctOption : {}),
                                }}
                              >
                                <strong>{label}.</strong> {optionText}
                                {isCorrect && (
                                  <span style={styles.correctLabel}>
                                    {" "}
                                    ✓ Kunci Jawaban
                                  </span>
                                )}
                              </div>
                            );
                          }
                        )}
                      </div>

                      <div style={styles.explanation}>
                        <strong>Pembahasan:</strong>
                        <p style={styles.explanationText}>
                          {question.pembahasan_singkat || "-"}
                        </p>
                      </div>

                      <div style={styles.sources}>
                        <strong>Sumber Materi:</strong>
                        {question.source_chunk_ids?.length > 0 ? (
                          <div style={styles.sourceTags}>
                            {question.source_chunk_ids.map((sourceId) => (
                              <span key={sourceId} style={styles.sourceTag}>
                                {sourceId}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <p style={styles.noSource}>
                            Tidak ada informasi sumber materi.
                          </p>
                        )}
                      </div>
                    </article>
                  ))
                ) : (
                  <p style={styles.statusText}>
                    Belum ada soal dalam riwayat ini.
                  </p>
                )}
              </section>
            </>
          )}
        </div>
      </section>
    </main>
  );
}

export default function HistoryDetailPage() {
  return (
    <Suspense
      fallback={
        <main className="dashboard-loading">Memuat halaman detail...</main>
      }
    >
      <HistoryDetailContent />
    </Suspense>
  );
}

function InfoItem({ label, value }) {
  return (
    <div style={styles.infoItem}>
      <span style={styles.infoLabel}>{label}</span>
      <strong style={styles.infoValue}>{value ?? "-"}</strong>
    </div>
  );
}

const styles = {
  backLink: {
    display: "inline-block",
    marginBottom: "20px",
    color: "#2563eb",
    textDecoration: "none",
    fontSize: "13px",
    fontWeight: "600",
  },
  backButton: {
    display: "inline-block",
    marginTop: "12px",
    padding: "8px 14px",
    background: "#2563eb",
    color: "#ffffff",
    borderRadius: "8px",
    textDecoration: "none",
    fontSize: "13px",
    fontWeight: "600",
  },
  statusText: {
    color: "#64748b",
    fontSize: "14px",
  },
  infoCard: {
    padding: "24px",
    border: "1px solid #e2e8f0",
    borderRadius: "12px",
    marginBottom: "28px",
    background: "#ffffff",
  },
  sectionTitle: {
    fontSize: "17px",
    fontWeight: "700",
    color: "#1e293b",
    marginTop: 0,
    marginBottom: "18px",
  },
  infoGrid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
    gap: "20px",
  },
  infoItem: {
    display: "flex",
    flexDirection: "column",
    gap: "5px",
  },
  infoLabel: {
    fontSize: "12px",
    color: "#64748b",
  },
  infoValue: {
    fontSize: "14px",
    color: "#1e293b",
  },
  questionsSection: {
    display: "grid",
    gap: "18px",
  },
  questionsHeader: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    flexWrap: "wrap",
    gap: "12px",
  },
  actionGroup: {
    display: "flex",
    alignItems: "center",
    gap: "10px",
  },
  resultBadge: {
    padding: "6px 12px",
    backgroundColor: "#eff6ff",
    color: "#1d4ed8",
    border: "1px solid #bfdbfe",
    borderRadius: "999px",
    fontSize: "12px",
    fontWeight: "600",
  },
  downloadButton: {
    padding: "9px 14px",
    backgroundColor: "#16a34a",
    color: "#ffffff",
    border: "none",
    borderRadius: "8px",
    fontSize: "13px",
    fontWeight: "600",
    cursor: "pointer",
  },
  downloadButtonDisabled: {
    backgroundColor: "#94a3b8",
    cursor: "not-allowed",
  },
  questionCard: {
    border: "1px solid #e2e8f0",
    borderRadius: "12px",
    padding: "24px",
    background: "#ffffff",
  },
  questionTitle: {
    fontSize: "14px",
    fontWeight: "700",
    color: "#2563eb",
    marginTop: 0,
    marginBottom: "10px",
  },
  questionText: {
    fontSize: "15px",
    lineHeight: "1.7",
    color: "#1e293b",
    marginBottom: "18px",
  },
  options: {
    display: "grid",
    gap: "10px",
  },
  option: {
    padding: "12px 14px",
    border: "1px solid #e2e8f0",
    borderRadius: "8px",
    fontSize: "14px",
    lineHeight: "1.6",
    color: "#334155",
  },
  correctOption: {
    border: "1px solid #16a34a",
    background: "#f0fdf4",
  },
  correctLabel: {
    color: "#15803d",
    fontSize: "12px",
    fontWeight: "700",
    marginLeft: "6px",
  },
  explanation: {
    marginTop: "20px",
    padding: "14px 16px",
    background: "#f8fafc",
    border: "1px solid #e2e8f0",
    borderRadius: "8px",
    fontSize: "13px",
    lineHeight: "1.6",
    color: "#334155",
  },
  explanationText: {
    marginTop: "6px",
  },
  sources: {
    marginTop: "16px",
    fontSize: "13px",
    color: "#475569",
  },
  sourceTags: {
    display: "flex",
    flexWrap: "wrap",
    gap: "8px",
    marginTop: "8px",
  },
  sourceTag: {
    background: "#eff6ff",
    color: "#2563eb",
    padding: "4px 10px",
    borderRadius: "6px",
    fontSize: "12px",
    fontWeight: "600",
  },
  noSource: {
    marginTop: "4px",
    color: "#94a3b8",
  },
  errorBox: {
    padding: "16px",
    background: "#fef2f2",
    border: "1px solid #fecaca",
    borderRadius: "10px",
  },
  errorText: {
    color: "#b91c1c",
    fontSize: "14px",
  },
  emptyBox: {
    padding: "32px",
    textAlign: "center",
    background: "#ffffff",
    border: "1px dashed #cbd5e1",
    borderRadius: "12px",
    color: "#64748b",
  },
};