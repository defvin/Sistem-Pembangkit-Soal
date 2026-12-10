"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:5000";

export default function HistoryPage() {
  const router = useRouter();

  // State untuk sesi pengguna & navigasi
  const [user, setUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);
  const [deletingId, setDeletingId] = useState(null);

  // State untuk data riwayat
  const [histories, setHistories] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  // 1. Cek sesi login & ambil data riwayat
  useEffect(() => {
    let active = true;

    async function initPage() {
      try {
        // Cek sesi pengguna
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

        // Ambil data riwayat
        const historyResponse = await fetch(`${API_URL}/api/history`, {
          method: "GET",
          credentials: "include",
          headers: {
            "Content-Type": "application/json",
          },
        });

        const historyResult = await historyResponse.json();

        if (!historyResponse.ok || !historyResult.success) {
          throw new Error(
            historyResult.message || "Gagal mengambil data riwayat."
          );
        }

        if (active) {
          setHistories(historyResult.data || []);
        }
      } catch (err) {
        if (active) {
          setError(err.message || "Terjadi kesalahan saat mengambil riwayat.");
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
  }, [router]);

  // 2. Fungsi Logout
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
// Fungsi menghapus riwayat
const handleDelete = async (historyId) => {
  const confirmed = window.confirm(
    "Apakah Anda yakin ingin menghapus riwayat ini? Data soal yang tersimpan juga akan dihapus."
  );

  if (!confirmed) return;

  setDeletingId(historyId);
  setError("");

  try {
    const response = await fetch(
      `${API_URL}/api/history/${historyId}`,
      {
        method: "DELETE",
        credentials: "include",
      }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(
        result.message || "Gagal menghapus riwayat."
      );
    }

    // Hapus riwayat dari tampilan
    setHistories((prev) =>
      prev.filter((history) => history.id !== historyId)
    );

  } catch (err) {
    alert(err.message || "Terjadi kesalahan saat menghapus riwayat.");
  } finally {
    setDeletingId(null);
  }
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

  return (
    <main className="dashboard-layout">
      {/* Sidebar Kiri (Menggunakan globals.css) */}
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

          <a href="/generate" className="nav-item">
            <span>＋</span>
            Buat Soal
          </a>

          <a href="/history" className="nav-item active">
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
        {/* Topbar Atas (Menggunakan globals.css) */}
        <header className="dashboard-topbar">
          <div>
            <h1>Riwayat Pembuatan Soal</h1>
            <p>Daftar soal pilihan ganda yang pernah Anda buat.</p>
          </div>

          <div className="dashboard-user">
            <div className="user-avatar">
              {user.nama.charAt(0).toUpperCase()}
            </div>
            <div>
              <strong>{user.nama}</strong>
              <span>Guru</span>
            </div>
          </div>
        </header>

        {/* Isi Halaman */}
        <div className="dashboard-body">
          <div style={styles.actionBar}>
            <Link href="/generate" style={styles.primaryButton}>
              + Buat Soal Baru
            </Link>
          </div>

          {loading && <p style={styles.loadingText}>Memuat riwayat...</p>}

          {!loading && error && <div style={styles.error}>{error}</div>}

          {!loading && !error && histories.length === 0 && (
            <div style={styles.empty}>
              <h3 style={styles.emptyTitle}>
                Belum ada riwayat pembuatan soal
              </h3>
              <p style={styles.emptySubtitle}>
                Soal yang berhasil dibuat akan muncul di halaman ini.
              </p>
              <Link href="/generate" style={styles.primaryButton}>
                Mulai Buat Soal
              </Link>
            </div>
          )}

          {!loading && !error && histories.length > 0 && (
            <div style={styles.list}>
              {histories.map((history) => (
                <article key={history.id} style={styles.card}>
                  <div style={styles.cardHeader}>
                    <div>
                      <h2 style={styles.topic}>{history.topic}</h2>
                      <p style={styles.date}>
                        {formatDate(history.created_at)}
                      </p>
                    </div>

                    <span style={styles.historyId}>ID: {history.id}</span>
                  </div>

                  <div style={styles.metadata}>
                    <span>Jumlah soal: {history.question_count}</span>
                    <span>Kesulitan: {history.difficulty}</span>
                    <span>Taksonomi Bloom: {history.bloom_taxonomy}</span>
                  </div>

                 <div style={styles.cardFooter}>
  <span>
    Soal tersimpan:{" "}
    {history.generated_count ?? history.question_count}
  </span>

  <div style={styles.footerActions}>
    <Link
      href={`/history/${history.id}`}
      style={styles.detailButton}
    >
      Lihat Detail →
    </Link>

    <button
      onClick={() => handleDelete(history.id)}
      disabled={deletingId === history.id}
      style={{
        ...styles.deleteButton,
        opacity: deletingId === history.id ? 0.6 : 1,
        cursor:
          deletingId === history.id ? "not-allowed" : "pointer",
      }}
    >
      {deletingId === history.id ? "Menghapus..." : "Hapus"}
    </button>
  </div>
</div>
                </article>
              ))}
            </div>
          )}
        </div>
      </section>
    </main>
  );
}

const styles = {
  actionBar: {
    display: "flex",
    justifyContent: "flex-end",
    marginBottom: "20px",
  },
  loadingText: {
    color: "#64748b",
    fontSize: "14px",
  },
  list: {
    display: "grid",
    gap: "16px",
  },
  card: {
    border: "1px solid #e2e8f0",
    borderRadius: "12px",
    padding: "22px",
    background: "#ffffff",
  },
  cardHeader: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "flex-start",
    gap: "12px",
  },
  topic: {
    fontSize: "17px",
    fontWeight: "700",
    color: "#1e293b",
    margin: 0,
  },
  date: {
    color: "#94a3b8",
    fontSize: "12px",
    marginTop: "6px",
  },
  historyId: {
    color: "#64748b",
    background: "#f1f5f9",
    padding: "4px 10px",
    borderRadius: "6px",
    fontSize: "12px",
    fontWeight: "600",
  },
  metadata: {
    display: "flex",
    flexWrap: "wrap",
    gap: "10px 24px",
    marginTop: "16px",
    fontSize: "13px",
    color: "#475569",
  },
  cardFooter: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: "12px",
    borderTop: "1px solid #f1f5f9",
    marginTop: "18px",
    paddingTop: "16px",
    fontSize: "13px",
    color: "#64748b",
  },
  primaryButton: {
    display: "inline-block",
    background: "#2563eb",
    color: "#ffffff",
    padding: "10px 16px",
    borderRadius: "8px",
    textDecoration: "none",
    fontSize: "13px",
    fontWeight: "600",
  },
  detailButton: {
    display: "inline-block",
    background: "#eff6ff",
    color: "#2563eb",
    padding: "8px 14px",
    borderRadius: "8px",
    textDecoration: "none",
    fontSize: "13px",
    fontWeight: "600",
  },
  empty: {
    textAlign: "center",
    background: "#ffffff",
    border: "1px dashed #cbd5e1",
    borderRadius: "12px",
    padding: "48px 20px",
  },
  emptyTitle: {
    fontSize: "16px",
    color: "#1e293b",
    marginBottom: "8px",
  },
  emptySubtitle: {
    fontSize: "13px",
    color: "#64748b",
    marginBottom: "20px",
  },
  error: {
    background: "#fef2f2",
    border: "1px solid #fecaca",
    color: "#b91c1c",
    padding: "14px",
    borderRadius: "8px",
    fontSize: "13px",
  },
  footerActions: {
  display: "flex",
  alignItems: "center",
  gap: "8px",
},

deleteButton: {
  display: "inline-block",
  background: "#fef2f2",
  color: "#dc2626",
  border: "1px solid #fecaca",
  padding: "8px 14px",
  borderRadius: "8px",
  fontSize: "13px",
  fontWeight: "600",
},
};