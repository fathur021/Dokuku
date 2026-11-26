# Dokuku

Aplikasi desktop untuk menggabungkan gambar menjadi PDF dan mengecilkan ukuran file gambar/PDF, dengan fitur potong manual (putar dan pilih area) serta potong otomatis (deteksi tepi dokumen dan pelurusan).

## Fitur
- Tambah gambar atau folder, atur urutan halaman.
- Potong manual: putar gambar dan tarik kotak area potong.
- Potong otomatis: deteksi tepi dokumen dan luruskan jika miring.
- Pratinjau gambar dan pengaturan DPI.
- Simpan hasil sebagai file PDF.
- Gabungkan beberapa PDF menjadi satu.
- Ubah ukuran: halaman khusus "Ubah Ukuran" dengan pilihan jenis Gambar/PDF, daftar berkas, pratinjau, target ukuran KB, kualitas, batas sisi gambar, dan folder hasil. File asli tidak ditimpa.
- Bisa dibangun menjadi file `.exe` (Windows).

## Menjalankan dari kode
1. Buat dan aktifkan virtual environment (jika belum ada):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. Pasang kebutuhan:
   ```powershell
   pip install -r requirements.txt
   ```
3. Jalankan aplikasi:
   ```powershell
   python app_gui.py
   ```

## Membuat file .exe
```powershell
.\build.bat
```
Hasil ada di `dist\KonversiGambarPDF.exe`.

## Skrip baris perintah
```powershell
python gambar_ke_pdf.py gambar1.jpg gambar2.png -o hasil.pdf
```
