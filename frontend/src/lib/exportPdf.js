import { jsPDF } from "jspdf";

export function downloadQuestionsPDF({ topic, difficulty, bloom, questions }) {
  const doc = new jsPDF({
    orientation: "portrait",
    unit: "mm",
    format: "a4",
  });

  const pageWidth = doc.internal.pageSize.getWidth();
  const pageHeight = doc.internal.pageSize.getHeight();
  const margin = 18;
  const maxWidth = pageWidth - margin * 2;
  let y = 20;

  // Fungsi bantu untuk cek batas bawah halaman
  const checkPageBreak = (neededHeight = 10) => {
    if (y + neededHeight > pageHeight - margin) {
      doc.addPage();
      y = 20;
    }
  };

  // --- HEADER DOKUMEN ---
  doc.setFont("helvetica", "bold");
  doc.setFontSize(16);
  doc.text("SOAL IPAS KELAS V", margin, y);
  y += 7;

  doc.setFont("helvetica", "normal");
  doc.setFontSize(10);
  doc.setTextColor(80, 80, 80);
  doc.text(`Topik: ${topic || "-"}  `, margin, y);
  y += 4;

  // Garis pembatas header
  doc.setDrawColor(200, 200, 200);
  doc.line(margin, y, pageWidth - margin, y);
  y += 10;

  // --- DAFTAR SOAL ---
  doc.setTextColor(20, 20, 20);

  questions.forEach((q, index) => {
    const nomor = q.nomor ?? index + 1;

    // 1. Teks Pertanyaan
    doc.setFont("helvetica", "bold");
    doc.setFontSize(11);
    const questionLines = doc.splitTextToSize(
      `${nomor}. ${q.pertanyaan}`,
      maxWidth,
    );
    checkPageBreak(questionLines.length * 6 + 25);
    doc.text(questionLines, margin, y);
    y += questionLines.length * 5.5 + 2;

    // 2. Opsi Jawaban (A, B, C, D)
    doc.setFont("helvetica", "normal");
    doc.setFontSize(10.5);

    Object.entries(q.opsi || {}).forEach(([label, text]) => {
      const optionLines = doc.splitTextToSize(
        `${label}. ${text}`,
        maxWidth - 6,
      );
      checkPageBreak(optionLines.length * 5.5);
      doc.text(optionLines, margin + 5, y);
      y += optionLines.length * 5 + 1.5;
    });

    y += 2;

    // Kembalikan warna teks & beri jarak antar soal
    doc.setTextColor(20, 20, 20);
    y += 7;
  });

  // Nama file otomatis berdasarkan topik
  const safeTopic = (topic || "IPAS")
    .trim()
    .replace(/[^a-zA-Z0-9\s-]/g, "")
    .replace(/\s+/g, "_");

  doc.save(`Soal_${safeTopic}.pdf`);
}
