"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

interface User {
  id: number;
  username: string;
  nama: string;
}

interface DashboardStats {
  total_questions: number;
  total_histories: number;
}

export default function DashboardPage() {
  const router = useRouter();

  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);
  const [stats, setStats] = useState<DashboardStats>({
    total_questions: 0,
    total_histories: 0,
  });
  const [statsLoading, setStatsLoading] = useState(true);

  const apiUrl = process.env.NEXT_PUBLIC_API_URL;

  const fetchDashboardStats = useCallback(async () => {
    try {
      const response = await fetch(`${apiUrl}/api/dashboard/stats`, {
        method: "GET",
        credentials: "include",
        cache: "no-store",
      });

      if (!response.ok) {
        throw new Error("Gagal mengambil statistik dashboard.");
      }

      const result = await response.json();

      if (result.success) {
        setStats(result.data);
      }
    } catch (error) {
      console.error("Dashboard stats error:", error);
    } finally {
      setStatsLoading(false);
    }
  }, [apiUrl]);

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
          fetchDashboardStats();
        }
      } catch (error) {
        console.error("Session error:", error);
        router.replace("/");
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    };

    checkSession();

    return () => {
      active = false;
    };
  }, [apiUrl, router, fetchDashboardStats]);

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
    } catch (error) {
      console.error("Logout error:", error);
      setLoggingOut(false);
      alert("Logout gagal. Silakan coba kembali.");
    }
  };

  if (loading) {
    return (
      <main className="dashboard-loading">Memeriksa sesi pengguna...</main>
    );
  }

  if (!user) {
    return null;
  }

  return (
    <main className="dashboard-layout">
      <aside className="dashboard-sidebar">
        <div className="dashboard-brand">
          
          <div>
            <strong>IPAS Generator</strong>
            <span>Question Generator</span>
          </div>
        </div>

        <div className="sidebar-label">MENU UTAMA</div>

        <nav className="dashboard-nav">
          <a href="/dashboard" className="nav-item active">
            <span>▦</span>
            Dashboard
          </a>

          <a href="/generate" className="nav-item">
            <span>＋</span>
            Buat Soal
          </a>

          <a href="/history" className="nav-item">
            <span>◷</span>
            Riwayat Soal
          </a>
        </nav>
      </aside>

      <section className="dashboard-main">
        <header className="dashboard-topbar">
          <div>
            <h1>Dashboard</h1>
            <p>Ringkasan aktivitas sistem pembangkitan soal.</p>
          </div>

          <div className="dashboard-user">
            <div className="user-avatar">
              {user.nama.charAt(0).toUpperCase()}
            </div>
            <div>
              <strong>{user.nama}</strong>
              <span>Guru</span>
            </div>
            <button
              onClick={handleLogout}
              disabled={loggingOut}
              style={{
                marginLeft: "12px",
                padding: "6px 12px",
                backgroundColor: "#ef4444",
                color: "white",
                border: "none",
                borderRadius: "6px",
                cursor: "pointer",
              }}
            >
              {loggingOut ? "Keluar..." : "Logout"}
            </button>
          </div>
        </header>

        <div className="dashboard-body">
          <section className="welcome-panel">
            <div>
              <span>IPAS QUESTION GENERATOR</span>
              <h2>Selamat datang, {user.nama}!</h2>
              <p>
                Buat soal pilihan ganda IPAS kelas V dengan bantuan Large
                Language Model.
              </p>
              <a href="/generate" className="primary-action">
                Mulai Buat Soal
              </a>
            </div>
           
          </section>

          <section className="dashboard-stats">
            <article className="stat-card">
              <div className="stat-icon">▤</div>
              <div>
                <span>Total Soal Dibuat</span>
                <h3>{statsLoading ? "..." : stats.total_questions}</h3>
                <p>
                  {statsLoading
                    ? "Memuat data..."
                    : `${stats.total_questions} soal berhasil disimpan`}
                </p>
              </div>
            </article>

            <article className="stat-card">
              <div className="stat-icon">◷</div>
              <div>
                <span>Riwayat Pembuatan</span>
                <h3>{statsLoading ? "..." : stats.total_histories}</h3>
                <p>
                  {statsLoading
                    ? "Memuat data..."
                    : `${stats.total_histories} aktivitas pembuatan`}
                </p>
              </div>
            </article>
          </section>

          
        </div>
      </section>
    </main>
  );
}