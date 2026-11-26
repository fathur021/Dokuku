"""Antarmuka desktop untuk menggabungkan gambar menjadi PDF."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from alat_pdf import gabung_pdf
from gambar_ke_pdf import EKSTENSI, buat_pdf, kumpulkan_gambar
from kompresi_ukuran import (
    EKSTENSI_GAMBAR,
    EKSTENSI_PDF,
    HasilKompresi,
    format_ukuran,
    kompres_gambar,
    kompres_pdf,
)
from pemroses_gambar import deteksi_dan_luruskan, potong_gambar, putar_gambar


@dataclass
class ItemGambar:
    path: Path
    hasil: Image.Image | None = None

    @property
    def status(self) -> str:
        return "Disesuaikan" if self.hasil is not None else "Asli"

    def gambar_saat_ini(self) -> Image.Image:
        if self.hasil is not None:
            return self.hasil.copy()
        with Image.open(self.path) as img:
            img.load()
            return img.copy()

    def info_ukuran(self) -> str:
        try:
            if self.hasil is not None:
                lebar, tinggi = self.hasil.size
                sumber = "hasil edit"
            else:
                with Image.open(self.path) as img:
                    lebar, tinggi = img.size
                sumber = "asli"
            ukuran = self.path.stat().st_size
            if ukuran >= 1024 * 1024:
                teks = f"{ukuran / (1024 * 1024):.1f} MB"
            else:
                teks = f"{max(1, ukuran // 1024)} KB"
            return f"{lebar} x {tinggi} px  •  {teks}  •  {sumber}"
        except OSError:
            return "Info ukuran tidak tersedia"


class Tooltip:
    def __init__(self, widget: tk.Widget, teks: str) -> None:
        self.widget = widget
        self.teks = teks
        self.tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self.tampil)
        widget.bind("<Leave>", self.sembunyi)
        widget.bind("<ButtonPress>", self.sembunyi)

    def tampil(self, _event: object = None) -> None:
        if self.tip or not self.teks:
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        label = tk.Label(
            self.tip,
            text=self.teks,
            justify="left",
            background="#ffffe0",
            foreground="#222222",
            relief="solid",
            borderwidth=1,
            padx=6,
            pady=3,
        )
        label.pack()

    def sembunyi(self, _event: object = None) -> None:
        if self.tip:
            self.tip.destroy()
            self.tip = None


class DialogPotongManual(tk.Toplevel):
    def __init__(self, induk: tk.Tk, item: ItemGambar) -> None:
        super().__init__(induk)
        self.title(f"Potong Manual - {item.path.name}")
        self.transient(induk)
        self.grab_set()
        self.geometry("1000x720")
        self.minsize(760, 520)

        self.item = item
        self.kerja = item.gambar_saat_ini()
        self.hasil: Image.Image | None = None
        self.photo: ImageTk.PhotoImage | None = None
        self.skala = 1.0
        self.offset = (0, 0)
        self.awal: tuple[int, int] | None = None
        self.kotak: tuple[int, int, int, int] | None = None
        self.id_kotak: int | None = None

        self._bangun()
        self._tampilkan()
        self.protocol("WM_DELETE_WINDOW", self.batal)

    def _bangun(self) -> None:
        atas = ttk.Frame(self, padding=(10, 10, 10, 6))
        atas.pack(fill="x")

        grup_putar = ttk.LabelFrame(atas, text="Putar", padding=6)
        grup_putar.pack(side="left", padx=(0, 8))
        ttk.Button(grup_putar, text="↺ 90° Kiri", command=lambda: self.putar(-90)).pack(side="left", padx=2)
        ttk.Button(grup_putar, text="↻ 90° Kanan", command=lambda: self.putar(90)).pack(side="left", padx=2)

        grup_pilih = ttk.LabelFrame(atas, text="Pilihan", padding=6)
        grup_pilih.pack(side="left", padx=(0, 8))
        ttk.Button(grup_pilih, text="Hapus Pilihan", command=self.hapus_pilihan).pack(side="left", padx=2)
        ttk.Button(grup_pilih, text="Reset ke Asli", command=self.reset_asli).pack(side="left", padx=2)

        info = ttk.Frame(atas)
        info.pack(side="right", fill="x", expand=True)
        self.lbl_info = ttk.Label(info, text="", anchor="e")
        self.lbl_info.pack(fill="x")
        self.lbl_pilih = ttk.Label(info, text="Belum ada area dipilih", anchor="e")
        self.lbl_pilih.pack(fill="x")

        bingkai = ttk.Frame(self, padding=(10, 0, 10, 8))
        bingkai.pack(fill="both", expand=True)
        self.kanvas = tk.Canvas(bingkai, background="#1f1f1f", highlightthickness=1, highlightbackground="#444444")
        self.kanvas.pack(fill="both", expand=True)
        self.kanvas.bind("<ButtonPress-1>", self.mulai_pilih)
        self.kanvas.bind("<B1-Motion>", self.ubah_pilih)
        self.kanvas.bind("<ButtonRelease-1>", self.akhir_pilih)
        self.kanvas.bind("<Configure>", lambda _e: self._tampilkan())

        bawah = ttk.Frame(self, padding=(10, 0, 10, 10))
        bawah.pack(fill="x")
        ttk.Label(
            bawah,
            text="Tarik kotak pada gambar untuk memilih area potong. Jika tidak ada kotak, seluruh gambar akan dipakai.",
        ).pack(side="left")
        ttk.Button(bawah, text="Batal", command=self.batal).pack(side="right")
        ttk.Button(bawah, text="Terapkan", command=self.terapkan).pack(side="right", padx=(0, 8))

    def _tampilkan(self) -> None:
        lebar = max(1, self.kanvas.winfo_width())
        tinggi = max(1, self.kanvas.winfo_height())
        if lebar <= 1 or tinggi <= 1:
            self.after(50, self._tampilkan)
            return

        skala = min(lebar / self.kerja.width, tinggi / self.kerja.height, 1.0)
        tampil_lebar = max(1, int(self.kerja.width * skala))
        tampil_tinggi = max(1, int(self.kerja.height * skala))
        tampil = self.kerja.resize((tampil_lebar, tampil_tinggi), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(tampil)
        self.skala = skala
        ox = (lebar - tampil_lebar) // 2
        oy = (tinggi - tampil_tinggi) // 2
        self.offset = (ox, oy)

        self.kanvas.delete("all")
        self.kanvas.create_image(ox, oy, anchor="nw", image=self.photo)
        self.id_kotak = None
        if self.kotak:
            self._gambar_kotak()
        self.lbl_info.configure(text=f"Ukuran gambar: {self.kerja.width} × {self.kerja.height} px")
        self._perbarui_info_pilihan()

    def _ke_gambar(self, x: int, y: int) -> tuple[int, int]:
        ox, oy = self.offset
        gx = int((x - ox) / self.skala)
        gy = int((y - oy) / self.skala)
        gx = max(0, min(gx, self.kerja.width - 1))
        gy = max(0, min(gy, self.kerja.height - 1))
        return gx, gy

    def _ke_kanvas(self, gx: int, gy: int) -> tuple[int, int]:
        ox, oy = self.offset
        return int(ox + gx * self.skala), int(oy + gy * self.skala)

    def _gambar_kotak(self) -> None:
        if not self.kotak:
            return
        x1, y1 = self._ke_kanvas(self.kotak[0], self.kotak[1])
        x2, y2 = self._ke_kanvas(self.kotak[2], self.kotak[3])
        if self.id_kotak is None:
            self.id_kotak = self.kanvas.create_rectangle(
                x1, y1, x2, y2, outline="#00aaff", width=2, dash=(5, 3)
            )
        else:
            self.kanvas.coords(self.id_kotak, x1, y1, x2, y2)

    def _perbarui_info_pilihan(self) -> None:
        if not self.kotak:
            self.lbl_pilih.configure(text="Belum ada area dipilih")
            return
        kiri, atas, kanan, bawah = self.kotak
        self.lbl_pilih.configure(
            text=f"Area pilihan: {max(0, kanan-kiri)} × {max(0, bawah-atas)} px"
        )

    def mulai_pilih(self, event: tk.Event) -> None:  # type: ignore[type-arg]
        self.awal = self._ke_gambar(event.x, event.y)
        self.kotak = (*self.awal, self.awal[0] + 1, self.awal[1] + 1)
        self._gambar_kotak()
        self._perbarui_info_pilihan()

    def ubah_pilih(self, event: tk.Event) -> None:  # type: ignore[type-arg]
        if not self.awal:
            return
        gx, gy = self._ke_gambar(event.x, event.y)
        ax, ay = self.awal
        self.kotak = (min(ax, gx), min(ay, gy), max(ax, gx), max(ay, gy))
        self._gambar_kotak()
        self._perbarui_info_pilihan()

    def akhir_pilih(self, _event: tk.Event) -> None:  # type: ignore[type-arg]
        self.awal = None
        if self.kotak:
            kiri, atas, kanan, bawah = self.kotak
            if kanan - kiri < 5 or bawah - atas < 5:
                self.hapus_pilihan()

    def hapus_pilihan(self) -> None:
        self.kotak = None
        self.awal = None
        if self.id_kotak is not None:
            self.kanvas.delete(self.id_kotak)
            self.id_kotak = None
        self._perbarui_info_pilihan()

    def putar(self, derajat: int) -> None:
        self.kerja = putar_gambar(self.kerja, derajat)
        self.hapus_pilihan()
        self._tampilkan()

    def reset_asli(self) -> None:
        with Image.open(self.item.path) as img:
            img.load()
            self.kerja = img.copy()
        self.hapus_pilihan()
        self._tampilkan()

    def terapkan(self) -> None:
        hasil = self.kerja.copy()
        if self.kotak:
            kiri, atas, kanan, bawah = self.kotak
            if kanan - kiri >= 5 and bawah - atas >= 5:
                hasil = potong_gambar(hasil, self.kotak)
        self.hasil = hasil
        self.destroy()

    def batal(self) -> None:
        self.hasil = None
        self.destroy()


class PanelGabungPDF(ttk.Frame):
    def __init__(self, induk: ttk.Widget, root: tk.Tk) -> None:
        super().__init__(induk, padding=12)
        self.root = root
        self.item: list[Path] = []
        self.tombol: list[ttk.Button] = []
        self.var_output = tk.StringVar(value=str(Path.cwd() / "gabungan.pdf"))
        self.var_status = tk.StringVar(value="Tambahkan file PDF yang ingin digabung.")

        self._bangun()

    def _bangun(self) -> None:
        alat = ttk.Frame(self)
        alat.pack(fill="x", pady=(0, 8))
        self._tombol(alat, "Tambah PDF...", self.tambah)
        self._tombol(alat, "Hapus", self.hapus)
        self._tombol(alat, "Naik", lambda: self.pindah(-1))
        self._tombol(alat, "Turun", lambda: self.pindah(1))
        self._tombol(alat, "Bersihkan", self.bersihkan)

        daftar = ttk.LabelFrame(self, text="Daftar PDF (urutan atas ke bawah = urutan gabungan)", padding=6)
        daftar.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(daftar, columns=("no", "nama", "halaman", "lokasi"), show="headings", selectmode="extended")
        self.tree.heading("no", text="#")
        self.tree.heading("nama", text="Nama file")
        self.tree.heading("halaman", text="Halaman")
        self.tree.heading("lokasi", text="Lokasi")
        self.tree.column("no", width=44, anchor="center", stretch=False)
        self.tree.column("nama", width=240)
        self.tree.column("halaman", width=80, anchor="center", stretch=False)
        self.tree.column("lokasi", width=420)
        self.tree.bind("<Delete>", lambda _e: self.hapus())
        gulung = ttk.Scrollbar(daftar, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=gulung.set)
        self.tree.pack(side="left", fill="both", expand=True)
        gulung.pack(side="right", fill="y")

        bawah = ttk.LabelFrame(self, text="Output", padding=10)
        bawah.pack(fill="x", pady=(10, 0))
        ttk.Label(bawah, text="File PDF:").grid(row=0, column=0, sticky="w")
        ttk.Entry(bawah, textvariable=self.var_output).grid(row=0, column=1, sticky="ew", padx=8)
        self._tombol_grid(bawah, "Simpan sebagai...", self.pilih_output, row=0, column=2)
        self.tombol_gabung = ttk.Button(bawah, text="Gabungkan PDF", command=self.gabung, style="Utama.TButton")
        self.tombol_gabung.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        bawah.columnconfigure(1, weight=1)

        status = ttk.Frame(self)
        status.pack(fill="x", pady=(10, 0))
        self.progres = ttk.Progressbar(status, mode="indeterminate")
        self.progres.pack(fill="x", pady=(0, 6))
        ttk.Label(status, textvariable=self.var_status, anchor="w", relief="sunken", padding=(8, 5)).pack(fill="x")

    def _tombol(self, induk: ttk.Widget, teks: str, perintah: object) -> ttk.Button:
        tombol = ttk.Button(induk, text=teks, command=perintah)
        tombol.pack(side="left", padx=3, pady=2)
        self.tombol.append(tombol)
        return tombol

    def _tombol_grid(self, induk: ttk.Widget, teks: str, perintah: object, row: int, column: int) -> ttk.Button:
        tombol = ttk.Button(induk, text=teks, command=perintah)
        tombol.grid(row=row, column=column, sticky="w")
        self.tombol.append(tombol)
        return tombol

    def _jumlah_halaman(self, path: Path) -> str:
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                try:
                    reader.decrypt("")
                except Exception:
                    return "Terkunci"
            return str(len(reader.pages))
        except Exception:
            return "?"

    def segarkan(self) -> None:
        for baris in self.tree.get_children():
            self.tree.delete(baris)
        for i, path in enumerate(self.item, 1):
            self.tree.insert("", "end", iid=str(i - 1), values=(i, path.name, self._jumlah_halaman(path), str(path)))
        self.var_status.set(f"{len(self.item)} file PDF dalam daftar." if self.item else "Tambahkan file PDF yang ingin digabung.")

    def terpilih(self) -> list[int]:
        return sorted(int(i) for i in self.tree.selection())

    def pilih_baris(self, indeks: list[int]) -> None:
        self.tree.selection_set(tuple(str(i) for i in indeks if 0 <= i < len(self.item)))
        if indeks:
            self.tree.focus(str(indeks[0]))

    def tambah(self) -> None:
        berkas = filedialog.askopenfilenames(
            title="Pilih file PDF",
            filetypes=[("Berkas PDF", "*.pdf"), ("Semua berkas", "*.*")],
            parent=self.root,
        )
        if not berkas:
            return
        sudah = {p.resolve() for p in self.item}
        ditambah = 0
        for b in berkas:
            p = Path(b)
            k = p.resolve()
            if k in sudah:
                continue
            sudah.add(k)
            self.item.append(p)
            ditambah += 1
        if ditambah:
            self.segarkan()
            if self.var_output.get().strip() in {"", str(Path.cwd() / "gabungan.pdf")}:
                self.var_output.set(str(self.item[0].parent / "gabungan.pdf"))

    def hapus(self) -> None:
        indeks = self.terpilih()
        if not indeks:
            return
        for i in reversed(indeks):
            del self.item[i]
        self.segarkan()

    def pindah(self, langkah: int) -> None:
        indeks = self.terpilih()
        if not indeks:
            return
        hasil: list[int] = []
        if langkah < 0:
            for i in indeks:
                t = i - 1
                if t < 0 or (hasil and t == hasil[-1]):
                    hasil.append(i)
                    continue
                self.item[i], self.item[t] = self.item[t], self.item[i]
                hasil.append(t)
        else:
            for i in reversed(indeks):
                t = i + 1
                if t >= len(self.item) or (hasil and t == hasil[-1]):
                    hasil.append(i)
                    continue
                self.item[i], self.item[t] = self.item[t], self.item[i]
                hasil.append(t)
        self.segarkan()
        self.pilih_baris(sorted(hasil))

    def bersihkan(self) -> None:
        if self.item and messagebox.askyesno("Bersihkan", "Hapus semua PDF dari daftar?", parent=self.root):
            self.item.clear()
            self.segarkan()

    def pilih_output(self) -> None:
        sekarang = Path(self.var_output.get().strip() or "gabungan.pdf")
        pilihan = filedialog.asksaveasfilename(
            title="Simpan PDF gabungan sebagai",
            defaultextension=".pdf",
            initialdir=str(sekarang.parent if sekarang.parent.exists() else Path.cwd()),
            initialfile=sekarang.name or "gabungan.pdf",
            filetypes=[("Berkas PDF", "*.pdf")],
            parent=self.root,
        )
        if pilihan:
            self.var_output.set(pilihan)

    def atursibuk(self, sibuk: bool, pesan: str = "") -> None:
        keadaan = "disabled" if sibuk else "normal"
        for t in [*self.tombol, self.tombol_gabung]:
            try:
                t.configure(state=keadaan)
            except tk.TclError:
                pass
        if sibuk:
            if pesan:
                self.var_status.set(pesan)
            self.progres.start(12)
        else:
            self.progres.stop()

    def gabung(self) -> None:
        if len(self.item) < 2:
            messagebox.showwarning("Perlu minimal 2 PDF", "Tambahkan minimal dua file PDF untuk digabung.", parent=self.root)
            return
        teks_output = self.var_output.get().strip()
        if not teks_output:
            messagebox.showerror("Nama PDF kosong", "Isi lokasi dan nama file PDF hasil.", parent=self.root)
            return
        output = Path(teks_output).expanduser()
        if output.suffix.lower() != ".pdf":
            output = output.with_suffix(".pdf")
        if output.exists() and not messagebox.askyesno("Timpa file", f"{output.name} sudah ada. Timpa file itu?", parent=self.root):
            return

        sumber = list(self.item)
        self.atursibuk(True, "Menggabungkan PDF, harap tunggu...")
        threading.Thread(target=self._proses_gabung, args=(sumber, output), daemon=True).start()

    def _proses_gabung(self, sumber: list[Path], output: Path) -> None:
        try:
            total = gabung_pdf(sumber, output)
        except Exception as exc:
            self.root.after(0, self._selesai_gabung, False, str(exc), output, 0)
        else:
            self.root.after(0, self._selesai_gabung, True, "", output, total)

    def _selesai_gabung(self, sukses: bool, pesan: str, output: Path, total: int) -> None:
        self.atursibuk(False)
        if not sukses:
            messagebox.showerror("Gagal menggabungkan PDF", pesan, parent=self.root)
            self.var_status.set("Gagal menggabungkan PDF.")
            return
        self.var_status.set(f"Berhasil: {output} ({total} halaman)")
        if messagebox.askyesno(
            "Selesai",
            f"PDF berhasil digabung:\n{output}\n\nTotal: {total} halaman.\n\nBuka folder hasil?",
            parent=self.root,
        ):
            try:
                os.startfile(output.parent)
            except (AttributeError, OSError):
                pass


class PanelUbahUkuran(ttk.Frame):
    """Halaman untuk mengecilkan ukuran file gambar atau PDF."""

    def __init__(self, induk: ttk.Widget, root: tk.Tk) -> None:
        super().__init__(induk, padding=0)
        self.root = root
        self.mode = tk.StringVar(value="gambar")
        self.item: list[Path] = []
        self.hasil: dict[int, HasilKompresi] = {}
        self.tombol: list[ttk.Widget] = []
        self.var_target = tk.StringVar()
        self.var_kualitas = tk.StringVar(value="80")
        self.var_sisi = tk.StringVar(value="")
        self.var_folder = tk.StringVar()
        self.var_status = tk.StringVar(value="Tambahkan file gambar untuk memulai.")
        self.preview_photo: ImageTk.PhotoImage | None = None
        self._bangun()
        self.mode.trace_add("write", self._mode_berubah)

    def _bangun(self) -> None:
        header = ttk.Frame(self, padding=(16, 12, 16, 4))
        header.pack(fill="x")
        ttk.Label(header, text="Ubah Ukuran File", font=("Segoe UI", 15, "bold")).pack(anchor="w")
        ttk.Label(
            header,
            text="Kecilkan ukuran file gambar atau PDF. Berkas asli tidak akan ditimpa.",
            foreground="#555555",
        ).pack(anchor="w", pady=(2, 0))

        pilih = ttk.LabelFrame(self, text="Jenis berkas", padding=(12, 8))
        pilih.pack(fill="x", padx=16, pady=(8, 8))
        ttk.Radiobutton(
            pilih, text="Gambar (JPG, PNG, WebP, dll.)", variable=self.mode, value="gambar"
        ).pack(side="left", padx=(0, 20))
        ttk.Radiobutton(pilih, text="PDF", variable=self.mode, value="pdf").pack(side="left")

        utama = ttk.Panedwindow(self, orient="horizontal")
        utama.pack(fill="both", expand=True, padx=16, pady=(0, 8))

        kiri = ttk.Frame(utama)
        kanan = ttk.Frame(utama, padding=(12, 0, 0, 0))
        utama.add(kiri, weight=3)
        utama.add(kanan, weight=2)

        alat = ttk.Frame(kiri)
        alat.pack(fill="x", pady=(0, 8))
        self.tombol_tambah = ttk.Button(
            alat, text="Tambah Gambar...", command=self.tambah, style="Utama.TButton"
        )
        self.tombol_tambah.pack(side="left", padx=(0, 6))
        self._tombol(alat, "Hapus", self.hapus)
        self._tombol(alat, "Bersihkan", self.bersihkan)

        daftar = ttk.LabelFrame(kiri, text="Daftar berkas", padding=6)
        daftar.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            daftar,
            columns=("no", "nama", "awal", "akhir", "hasil"),
            show="headings",
            selectmode="extended",
        )
        self.tree.heading("no", text="#")
        self.tree.heading("nama", text="Nama berkas")
        self.tree.heading("awal", text="Awal")
        self.tree.heading("akhir", text="Akhir")
        self.tree.heading("hasil", text="Hasil")
        self.tree.column("no", width=40, anchor="center", stretch=False)
        self.tree.column("nama", width=240)
        self.tree.column("awal", width=80, anchor="center", stretch=False)
        self.tree.column("akhir", width=80, anchor="center", stretch=False)
        self.tree.column("hasil", width=150)
        self.tree.bind("<Delete>", lambda _e: self.hapus())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.perbarui_pratinjau())
        gulung = ttk.Scrollbar(daftar, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=gulung.set)
        self.tree.pack(side="left", fill="both", expand=True)
        gulung.pack(side="right", fill="y")

        pratinjau = ttk.LabelFrame(kiri, text="Pratinjau", padding=8)
        pratinjau.pack(fill="x", pady=(8, 0))
        self.lbl_pratinjau = ttk.Label(
            pratinjau, text="Pilih satu gambar untuk melihat pratinjau.", foreground="#555555"
        )
        self.lbl_pratinjau.pack(anchor="w")
        self.kanvas_preview = tk.Canvas(
            pratinjau, height=150, background="#f2f2f2", highlightthickness=1, highlightbackground="#cccccc"
        )
        self.kanvas_preview.pack(fill="x", pady=(6, 0))
        self.kanvas_preview.bind("<Configure>", lambda _e: self.perbarui_pratinjau())

        pengaturan = ttk.LabelFrame(kanan, text="Pengaturan kompresi", padding=12)
        pengaturan.pack(fill="both", expand=True)

        ttk.Label(pengaturan, text="Target ukuran (KB)").grid(row=0, column=0, sticky="w")
        ttk.Entry(pengaturan, textvariable=self.var_target, width=14).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Label(
            pengaturan, text="Contoh: 2 MB = 2048 KB. Kosongkan untuk kompresi biasa.",
            foreground="#555555", wraplength=260, justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 10))

        ttk.Label(pengaturan, text="Kualitas (10-100)").grid(row=2, column=0, sticky="w")
        ttk.Entry(pengaturan, textvariable=self.var_kualitas, width=14).grid(row=2, column=1, sticky="ew", padx=8)
        ttk.Label(
            pengaturan, text="Angka lebih kecil membuat file lebih kecil.", foreground="#555555"
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 10))

        ttk.Label(pengaturan, text="Sisi gambar maks (px)").grid(row=4, column=0, sticky="w")
        ttk.Entry(pengaturan, textvariable=self.var_sisi, width=14).grid(row=4, column=1, sticky="ew", padx=8)
        ttk.Label(
            pengaturan, text="Kosongkan untuk tidak mengubah dimensi.", foreground="#555555"
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(2, 10))

        ttk.Label(pengaturan, text="Folder hasil").grid(row=6, column=0, sticky="w")
        ttk.Entry(pengaturan, textvariable=self.var_folder).grid(row=6, column=1, sticky="ew", padx=8)
        self._tombol_grid(pengaturan, "Pilih...", self.pilih_folder, row=7, column=1, pady=(4, 0))
        ttk.Label(
            pengaturan, text="Kosongkan untuk menyimpan di folder berkas asli.",
            foreground="#555555", wraplength=260, justify="left",
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 10))

        self.tombol_kompres = ttk.Button(
            pengaturan, text="Kompresi Sekarang", command=self.kompres, style="Utama.TButton"
        )
        self.tombol_kompres.grid(row=9, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        pengaturan.columnconfigure(1, weight=1)

        bawah = ttk.Frame(self, padding=(16, 0, 16, 12))
        bawah.pack(fill="x")
        self.progres = ttk.Progressbar(bawah, mode="indeterminate")
        self.progres.pack(fill="x", pady=(0, 6))
        ttk.Label(bawah, textvariable=self.var_status, anchor="w", relief="sunken", style="Status.TLabel").pack(
            fill="x"
        )

    def _tombol(self, induk: ttk.Widget, teks: str, perintah: object) -> ttk.Button:
        tombol = ttk.Button(induk, text=teks, command=perintah)
        tombol.pack(side="left", padx=3, pady=2)
        self.tombol.append(tombol)
        return tombol

    def _tombol_grid(
        self, induk: ttk.Widget, teks: str, perintah: object, row: int, column: int, pady: int = 0
    ) -> ttk.Button:
        tombol = ttk.Button(induk, text=teks, command=perintah)
        tombol.grid(row=row, column=column, sticky="w", pady=pady)
        self.tombol.append(tombol)
        return tombol

    def _mode_berubah(self, *_: object) -> None:
        gambar = self.mode.get() == "gambar"
        self.item.clear()
        self.hasil.clear()
        self.tombol_tambah.configure(text="Tambah Gambar..." if gambar else "Tambah PDF...")
        self.var_kualitas.set("80" if gambar else "70")
        self.var_sisi.set("" if gambar else "1600")
        self.var_status.set(
            "Tambahkan file gambar untuk memulai." if gambar else "Tambahkan file PDF untuk memulai."
        )
        self.preview_photo = None
        self.kanvas_preview.delete("all")
        self.lbl_pratinjau.configure(
            text="Pilih satu gambar untuk melihat pratinjau." if gambar else "Pratinjau PDF tidak tersedia."
        )
        self.segarkan()

    def segarkan(self) -> None:
        for baris in self.tree.get_children():
            self.tree.delete(baris)
        for nomor, path in enumerate(self.item, 1):
            try:
                awal = format_ukuran(path.stat().st_size)
            except OSError:
                awal = "-"
            hasil = self.hasil.get(nomor - 1)
            if hasil is None:
                nilai = (nomor, path.name, awal, "-", "Belum diproses")
            else:
                keterangan = f"hemat {hasil.persentase}%"
                if hasil.pesan:
                    keterangan += f" • {hasil.pesan}"
                nilai = (nomor, path.name, awal, format_ukuran(hasil.ukuran_akhir), keterangan)
            self.tree.insert("", "end", iid=str(nomor - 1), values=nilai)

    def tambah(self) -> None:
        gambar = self.mode.get() == "gambar"
        ekstensi = sorted(EKSTENSI_GAMBAR if gambar else EKSTENSI_PDF)
        pola = " ".join(f"*{e}" for e in ekstensi)
        berkas = filedialog.askopenfilenames(
            title="Pilih gambar" if gambar else "Pilih PDF",
            filetypes=[("Berkas gambar" if gambar else "Berkas PDF", pola), ("Semua berkas", "*.*")],
            parent=self.root,
        )
        if not berkas:
            return
        sudah = {p.resolve() for p in self.item}
        ditambah = 0
        for b in berkas:
            path = Path(b)
            if path.suffix.lower() not in ekstensi or path.resolve() in sudah:
                continue
            sudah.add(path.resolve())
            self.item.append(path)
            ditambah += 1
        if ditambah:
            self.segarkan()
            jenis = "gambar" if gambar else "PDF"
            self.var_status.set(f"Ditambahkan {ditambah} {jenis}. Total {len(self.item)} berkas.")

    def hapus(self) -> None:
        indeks = sorted(int(i) for i in self.tree.selection())
        if not indeks:
            messagebox.showinfo("Hapus", "Pilih dulu berkas yang ingin dihapus.", parent=self.root)
            return
        for i in reversed(indeks):
            del self.item[i]
        self.hasil.clear()
        self.segarkan()
        self.var_status.set(f"{len(self.item)} berkas dalam daftar.")

    def bersihkan(self) -> None:
        if not self.item:
            return
        if not messagebox.askyesno("Bersihkan", "Hapus semua berkas dari daftar?", parent=self.root):
            return
        self.item.clear()
        self.hasil.clear()
        self.segarkan()
        self.var_status.set("Daftar dikosongkan.")

    def pilih_folder(self) -> None:
        pilihan = filedialog.askdirectory(title="Pilih folder hasil", parent=self.root)
        if pilihan:
            self.var_folder.set(pilihan)

    def perbarui_pratinjau(self) -> None:
        self.preview_photo = None
        self.kanvas_preview.delete("all")
        if self.mode.get() != "gambar":
            self.lbl_pratinjau.configure(text="Pratinjau PDF tidak tersedia.")
            return
        indeks = sorted(int(i) for i in self.tree.selection())
        if len(indeks) != 1 or indeks[0] >= len(self.item):
            self.lbl_pratinjau.configure(text="Pilih satu gambar untuk melihat pratinjau.")
            return
        try:
            with Image.open(self.item[indeks[0]]) as img:
                img.load()
                img = img.convert("RGB")
        except Exception:
            self.lbl_pratinjau.configure(text="Pratinjau tidak dapat ditampilkan.")
            return
        self.lbl_pratinjau.configure(text=f"{self.item[indeks[0]].name}  •  {img.width} x {img.height} px")
        lebar = max(1, self.kanvas_preview.winfo_width() - 8)
        tinggi = max(1, self.kanvas_preview.winfo_height() - 8)
        skala = min(lebar / img.width, tinggi / img.height, 1.0)
        tampil = img.resize(
            (max(1, int(img.width * skala)), max(1, int(img.height * skala))), Image.Resampling.LANCZOS
        )
        self.preview_photo = ImageTk.PhotoImage(tampil)
        self.kanvas_preview.create_image(lebar // 2 + 4, tinggi // 2 + 4, anchor="center", image=self.preview_photo)

    def _baca_pengaturan(self) -> tuple[float | None, int, int | None, Path | None] | None:
        target: float | None = None
        teks = self.var_target.get().strip().replace(",", ".")
        if teks:
            try:
                target = float(teks)
            except ValueError:
                messagebox.showerror("Target tidak valid", "Isi target ukuran dengan angka.", parent=self.root)
                return None
            if target <= 0:
                messagebox.showerror("Target tidak valid", "Target ukuran harus lebih dari nol.", parent=self.root)
                return None

        try:
            kualitas = int(self.var_kualitas.get().strip().replace(",", "."))
        except ValueError:
            messagebox.showerror("Kualitas tidak valid", "Isi kualitas dengan angka.", parent=self.root)
            return None
        if not 10 <= kualitas <= 100:
            messagebox.showerror("Kualitas tidak valid", "Kualitas harus antara 10 dan 100.", parent=self.root)
            return None

        sisi: int | None = None
        teks_sisi = self.var_sisi.get().strip().replace(",", "")
        if teks_sisi:
            try:
                sisi = int(float(teks_sisi))
            except ValueError:
                messagebox.showerror("Ukuran tidak valid", "Isi sisi gambar dengan angka.", parent=self.root)
                return None
            if sisi < 100:
                messagebox.showerror("Ukuran tidak valid", "Sisi gambar minimal 100 pixel.", parent=self.root)
                return None

        folder: Path | None = None
        teks_folder = self.var_folder.get().strip()
        if teks_folder:
            folder = Path(teks_folder).expanduser()
            if not folder.is_dir():
                messagebox.showerror("Folder tidak ditemukan", f"Folder tidak ada: {folder}", parent=self.root)
                return None
        return target, kualitas, sisi, folder

    def _nama_keluaran(self, sumber: Path, folder: Path | None) -> Path:
        dasar = folder or sumber.parent
        ekstensi = ".jpg" if self.mode.get() == "gambar" else ".pdf"
        nomor = 2
        while True:
            nama = sumber.stem if nomor == 2 else f"{sumber.stem}_kecil{nomor}"
            kandidat = dasar / f"{nama}_kecil{ekstensi}"
            if kandidat.resolve() != sumber.resolve() and not kandidat.exists():
                return kandidat
            nomor += 1

    def atursibuk(self, sibuk: bool, pesan: str = "") -> None:
        keadaan = "disabled" if sibuk else "normal"
        for tombol in [*self.tombol, self.tombol_tambah, self.tombol_kompres]:
            try:
                tombol.configure(state=keadaan)
            except tk.TclError:
                pass
        if sibuk:
            if pesan:
                self.var_status.set(pesan)
            self.progres.start(12)
        else:
            self.progres.stop()

    def kompres(self) -> None:
        if not self.item:
            jenis = "gambar" if self.mode.get() == "gambar" else "PDF"
            messagebox.showwarning("Belum ada file", f"Tambahkan file {jenis} terlebih dahulu.", parent=self.root)
            return
        pengaturan = self._baca_pengaturan()
        if pengaturan is None:
            return
        self.atursibuk(True, "Mengompresi berkas, harap tunggu...")
        threading.Thread(target=self._proses, args=(pengaturan,), daemon=True).start()

    def _proses(self, pengaturan: tuple[float | None, int, int | None, Path | None]) -> None:
        target, kualitas, sisi, folder = pengaturan
        gambar = self.mode.get() == "gambar"
        berhasil = 0
        gagal: list[str] = []
        for indeks, sumber in enumerate(self.item):
            try:
                keluaran = self._nama_keluaran(sumber, folder)
                if gambar:
                    hasil = kompres_gambar(
                        sumber, keluaran, target_kb=target, kualitas=kualitas, sisi_maks=sisi
                    )
                else:
                    hasil = kompres_pdf(
                        sumber, keluaran, target_kb=target, kualitas=kualitas, sisi_maks=sisi
                    )
                self.hasil[indeks] = hasil
                berhasil += 1
            except Exception as exc:
                gagal.append(f"{sumber.name}: {exc}")
        self.root.after(0, self._selesai, berhasil, gagal)

    def _selesai(self, berhasil: int, gagal: list[str]) -> None:
        self.atursibuk(False)
        self.segarkan()
        jenis = "gambar" if self.mode.get() == "gambar" else "PDF"
        if gagal:
            self.var_status.set(f"Berhasil {berhasil} berkas, gagal {len(gagal)} berkas.")
            messagebox.showerror("Ada berkas yang gagal", "\n".join(gagal[:5]), parent=self.root)
            return
        self.var_status.set(f"Berhasil mengompresi {berhasil} berkas {jenis}.")
        if berhasil and messagebox.askyesno(
            "Selesai", f"{berhasil} berkas {jenis} berhasil dikompresi.\n\nBuka folder hasil?", parent=self.root
        ):
            try:
                os.startfile(self.hasil[0].keluaran.parent)
            except (AttributeError, OSError, KeyError):
                pass


class AplikasiKonversi:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.item: list[ItemGambar] = []
        self.tombol: list[ttk.Button | ttk.Widget] = []
        self.output_diatur = False
        self._mengatur_output = False
        self.preview_photo: ImageTk.PhotoImage | None = None

        self.var_output = tk.StringVar(value=str(Path.cwd() / "hasil.pdf"))
        self.var_dpi = tk.StringVar()
        self.var_rekursif = tk.BooleanVar(value=False)
        self.var_status = tk.StringVar(value="Siap. Tambahkan gambar untuk memulai.")
        self.var_pratinjau_nama = tk.StringVar(value="Belum ada gambar dipilih")
        self.var_pratinjau_info = tk.StringVar(value="Pilih gambar di daftar untuk melihat pratinjau.")

        self.var_output.trace_add("write", self._output_berubah)
        self._atur_gaya()
        self._bangun_tampilan()

    def _atur_gaya(self) -> None:
        style = ttk.Style(self.root)
        tersedia = style.theme_names()
        for tema in ("vista", "xpnative", "clam"):
            if tema in tersedia:
                style.theme_use(tema)
                break
        style.configure("TButton", padding=(8, 4))
        style.configure("Utama.TButton", padding=(14, 7))
        style.configure("Treeview", rowheight=26)
        style.configure("Status.TLabel", padding=(8, 5))

    def _bangun_tampilan(self) -> None:
        self.root.title("Dokuku - Alat Gambar & PDF")
        self.root.geometry("1280x780")
        self.root.minsize(1080, 680)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)

        tab_gambar = ttk.Frame(self.notebook, padding=10)
        tab_gabung = ttk.Frame(self.notebook)
        tab_ukuran = ttk.Frame(self.notebook)
        self.notebook.add(tab_gambar, text="  Gambar ke PDF  ")
        self.notebook.add(tab_gabung, text="  Gabungkan PDF  ")
        self.notebook.add(tab_ukuran, text="  Ubah Ukuran  ")

        self.panel_gabung = PanelGabungPDF(tab_gabung, self.root)
        self.panel_gabung.pack(fill="both", expand=True)

        self.panel_ukuran = PanelUbahUkuran(tab_ukuran, self.root)
        self.panel_ukuran.pack(fill="both", expand=True)

        menubar = tk.Menu(self.root)
        menu_alat = tk.Menu(menubar, tearoff=0)
        menu_alat.add_command(label="Gambar ke PDF", command=lambda: self.notebook.select(tab_gambar))
        menu_alat.add_command(label="Gabungkan PDF", command=lambda: self.notebook.select(tab_gabung))
        menu_alat.add_command(label="Ubah Ukuran", command=lambda: self.notebook.select(tab_ukuran))
        menubar.add_cascade(label="Menu", menu=menu_alat)
        self.root.config(menu=menubar)

        utama = tab_gambar

        # Baris alat
        alat = ttk.Frame(utama)
        alat.pack(fill="x", pady=(0, 10))

        grup_daftar = ttk.LabelFrame(alat, text="Daftar", padding=6)
        grup_daftar.pack(side="left", padx=(0, 8))
        self._tombol(grup_daftar, "Tambah Gambar", self.tambah_gambar, "Pilih satu atau beberapa file gambar")
        self._tombol(grup_daftar, "Tambah Folder", self.tambah_folder, "Ambil semua gambar dari sebuah folder")
        self._tombol(grup_daftar, "Hapus", self.hapus, "Hapus gambar terpilih dari daftar")
        self._tombol(grup_daftar, "Bersihkan", self.bersihkan, "Kosongkan seluruh daftar")

        grup_urut = ttk.LabelFrame(alat, text="Urutan", padding=6)
        grup_urut.pack(side="left", padx=(0, 8))
        self._tombol(grup_urut, "Naik", lambda: self.pindah(-1), "Pindahkan gambar terpilih ke atas")
        self._tombol(grup_urut, "Turun", lambda: self.pindah(1), "Pindahkan gambar terpilih ke bawah")

        grup_edit = ttk.LabelFrame(alat, text="Edit Gambar", padding=6)
        grup_edit.pack(side="left")
        self._tombol(grup_edit, "Potong Manual", self.potong_manual, "Buka editor: putar dan tarik kotak potong")
        self._tombol(grup_edit, "Potong Otomatis", self.potong_otomatis, "Deteksi tepi dokumen dan luruskan otomatis")
        self._tombol(grup_edit, "Reset Potongan", self.reset_potongan, "Kembalikan gambar terpilih ke kondisi asli")

        # Tengah: daftar + pratinjau
        tengah = ttk.Panedwindow(utama, orient="horizontal")
        tengah.pack(fill="both", expand=True)

        daftar_frame = ttk.LabelFrame(tengah, text="Daftar gambar", padding=6)
        tengah.add(daftar_frame, weight=3)

        self.tree = ttk.Treeview(
            daftar_frame,
            columns=("no", "nama", "status", "lokasi"),
            show="headings",
            selectmode="extended",
        )
        self.tree.heading("no", text="#")
        self.tree.heading("nama", text="Nama file")
        self.tree.heading("status", text="Status")
        self.tree.heading("lokasi", text="Lokasi")
        self.tree.column("no", width=44, anchor="center", stretch=False)
        self.tree.column("nama", width=220, anchor="w")
        self.tree.column("status", width=110, anchor="center", stretch=False)
        self.tree.column("lokasi", width=360, anchor="w")
        self.tree.bind("<Delete>", lambda _e: self.hapus())
        self.tree.bind("<Double-1>", lambda _e: self.potong_manual())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.perbarui_pratinjau())

        gulung = ttk.Scrollbar(daftar_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=gulung.set)
        self.tree.pack(side="left", fill="both", expand=True)
        gulung.pack(side="right", fill="y")

        self.lbl_kosong = ttk.Label(
            daftar_frame,
            text="Belum ada gambar.\nKlik \"Tambah Gambar\" atau \"Tambah Folder\" untuk memulai.",
            anchor="center",
            justify="center",
        )
        self._atur_label_kosong()

        pratinjau = ttk.LabelFrame(tengah, text="Pratinjau", padding=8)
        tengah.add(pratinjau, weight=2)

        ttk.Label(pratinjau, textvariable=self.var_pratinjau_nama, font=("Segoe UI", 10, "bold")).pack(
            anchor="w"
        )
        ttk.Label(pratinjau, textvariable=self.var_pratinjau_info, foreground="#555555", wraplength=320).pack(
            anchor="w", pady=(2, 8)
        )
        self.kanvas_preview = tk.Canvas(pratinjau, background="#e9e9e9", highlightthickness=1, highlightbackground="#cccccc")
        self.kanvas_preview.pack(fill="both", expand=True)
        self.kanvas_preview.bind("<Configure>", lambda _e: self.perbarui_pratinjau())

        # Pengaturan
        pengaturan = ttk.LabelFrame(utama, text="Pengaturan PDF", padding=10)
        pengaturan.pack(fill="x", pady=(10, 0))

        ttk.Label(pengaturan, text="File PDF:").grid(row=0, column=0, sticky="w")
        ttk.Entry(pengaturan, textvariable=self.var_output).grid(row=0, column=1, sticky="ew", padx=8)
        self._tombol_grid(pengaturan, "Simpan sebagai...", self.pilih_output, "Pilih lokasi dan nama file PDF", row=0, column=2)

        ttk.Label(pengaturan, text="DPI:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(pengaturan, textvariable=self.var_dpi, width=12).grid(row=1, column=1, sticky="w", padx=8, pady=(8, 0))
        ttk.Label(pengaturan, text="Kosongkan untuk memakai DPI gambar pertama.", foreground="#555555").grid(
            row=1, column=2, sticky="w", pady=(8, 0)
        )

        ttk.Checkbutton(
            pengaturan,
            text="Sertakan subfolder saat menambah dari folder",
            variable=self.var_rekursif,
        ).grid(row=2, column=1, sticky="w", padx=8, pady=(8, 0))

        self.tombol_konversi = ttk.Button(
            pengaturan, text="Konversi ke PDF", command=self.konversi, style="Utama.TButton"
        )
        self.tombol_konversi.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        Tooltip(self.tombol_konversi, "Gabungkan semua gambar dalam daftar menjadi satu file PDF")
        pengaturan.columnconfigure(1, weight=1)

        bawah = ttk.Frame(utama)
        bawah.pack(fill="x", pady=(10, 0))
        self.progres = ttk.Progressbar(bawah, mode="indeterminate")
        self.progres.pack(fill="x", pady=(0, 6))
        ttk.Label(bawah, textvariable=self.var_status, anchor="w", relief="sunken", style="Status.TLabel").pack(
            fill="x"
        )

    def _tombol(self, induk: ttk.Widget, teks: str, perintah: object, tip: str = "") -> ttk.Button:
        tombol = ttk.Button(induk, text=teks, command=perintah)
        tombol.pack(side="left", padx=3, pady=2)
        if tip:
            Tooltip(tombol, tip)
        self.tombol.append(tombol)
        return tombol

    def _tombol_grid(
        self, induk: ttk.Widget, teks: str, perintah: object, tip: str = "", row: int = 0, column: int = 0
    ) -> ttk.Button:
        tombol = ttk.Button(induk, text=teks, command=perintah)
        tombol.grid(row=row, column=column, sticky="w")
        if tip:
            Tooltip(tombol, tip)
        self.tombol.append(tombol)
        return tombol

    def _atur_label_kosong(self) -> None:
        if not self.item:
            self.lbl_kosong.place(relx=0.5, rely=0.5, anchor="center")
        else:
            self.lbl_kosong.place_forget()

    def _output_berubah(self, *_: object) -> None:
        if not self._mengatur_output:
            self.output_diatur = True

    def atur_output_awal(self, path: Path) -> None:
        if self.output_diatur:
            return
        dasar = path if path.is_dir() else path.parent
        self._mengatur_output = True
        self.var_output.set(str(dasar / "hasil.pdf"))
        self._mengatur_output = False

    def segarkan_daftar(self, status_pesan: bool = True) -> None:
        for baris in self.tree.get_children():
            self.tree.delete(baris)

        for nomor, item in enumerate(self.item, 1):
            self.tree.insert(
                "",
                "end",
                iid=str(nomor - 1),
                values=(nomor, item.path.name, item.status, str(item.path)),
            )

        self._atur_label_kosong()
        self.perbarui_pratinjau()
        if status_pesan:
            jumlah = len(self.item)
            self.var_status.set(f"{jumlah} gambar dalam daftar." if jumlah else "Siap. Tambahkan gambar untuk memulai.")

    def indeks_terpilih(self) -> list[int]:
        return sorted(int(i) for i in self.tree.selection())

    def pilih_baris(self, indeks: list[int]) -> None:
        self.tree.selection_set(tuple(str(i) for i in indeks if 0 <= i < len(self.item)))
        if indeks:
            self.tree.focus(str(indeks[0]))
            self.tree.see(str(indeks[0]))

    def perbarui_pratinjau(self) -> None:
        indeks = self.indeks_terpilih()
        if len(indeks) != 1 or indeks[0] >= len(self.item):
            self.preview_photo = None
            self.kanvas_preview.delete("all")
            if len(indeks) > 1:
                self.var_pratinjau_nama.set(f"{len(indeks)} gambar dipilih")
                self.var_pratinjau_info.set("Pilih satu gambar untuk melihat pratinjau.")
            else:
                self.var_pratinjau_nama.set("Belum ada gambar dipilih")
                self.var_pratinjau_info.set("Pilih gambar di daftar untuk melihat pratinjau.")
            return

        item = self.item[indeks[0]]
        self.var_pratinjau_nama.set(item.path.name)
        self.var_pratinjau_info.set(f"Status: {item.status}  •  {item.info_ukuran()}")

        try:
            img = item.gambar_saat_ini()
        except Exception:
            self.preview_photo = None
            self.kanvas_preview.delete("all")
            self.var_pratinjau_info.set("Pratinjau tidak dapat ditampilkan.")
            return

        lebar = max(1, self.kanvas_preview.winfo_width() - 10)
        tinggi = max(1, self.kanvas_preview.winfo_height() - 10)
        if lebar <= 20 or tinggi <= 20:
            self.root.after(60, self.perbarui_pratinjau)
            return

        skala = min(lebar / img.width, tinggi / img.height, 1.0)
        tampil = img.resize((max(1, int(img.width * skala)), max(1, int(img.height * skala))), Image.Resampling.LANCZOS)
        self.preview_photo = ImageTk.PhotoImage(tampil)
        self.kanvas_preview.delete("all")
        self.kanvas_preview.create_image(lebar // 2 + 5, tinggi // 2 + 5, anchor="center", image=self.preview_photo)

    def tambah_daftar(self, paths: list[Path]) -> None:
        sudah = {it.path.resolve() for it in self.item}
        ditambah = 0
        pertama: Path | None = None

        for path in paths:
            kunci = path.resolve()
            if kunci in sudah:
                continue
            sudah.add(kunci)
            self.item.append(ItemGambar(path=path))
            if pertama is None:
                pertama = path
            ditambah += 1

        if not ditambah:
            return

        self.segarkan_daftar(status_pesan=False)
        if pertama is not None:
            self.atur_output_awal(pertama)
        self.var_status.set(f"Ditambahkan {ditambah} gambar. Total sekarang {len(self.item)} gambar.")

    def tambah_gambar(self) -> None:
        pola = " ".join(f"*{ekstensi}" for ekstensi in sorted(EKSTENSI))
        berkas = filedialog.askopenfilenames(
            title="Pilih gambar",
            filetypes=[("Berkas gambar", pola), ("Semua berkas", "*.*")],
        )
        if berkas:
            self.tambah_daftar([Path(x) for x in berkas])

    def tambah_folder(self) -> None:
        folder = filedialog.askdirectory(title="Pilih folder berisi gambar")
        if not folder:
            return
        try:
            paths = kumpulkan_gambar([folder], self.var_rekursif.get())
        except (OSError, ValueError) as exc:
            messagebox.showerror("Gagal", str(exc), parent=self.root)
            return
        if not paths:
            messagebox.showinfo(
                "Tidak ada gambar",
                "Folder itu tidak berisi gambar dengan format yang didukung.",
                parent=self.root,
            )
            return
        self.tambah_daftar(paths)

    def hapus(self) -> None:
        indeks = self.indeks_terpilih()
        if not indeks:
            messagebox.showinfo("Hapus", "Pilih dulu gambar yang ingin dihapus.", parent=self.root)
            return
        for i in reversed(indeks):
            del self.item[i]
        self.segarkan_daftar()

    def pindah(self, langkah: int) -> None:
        indeks = self.indeks_terpilih()
        if not indeks:
            messagebox.showinfo("Pindah", "Pilih dulu gambar yang ingin dipindah.", parent=self.root)
            return

        hasil: list[int] = []
        if langkah < 0:
            for i in indeks:
                target = i - 1
                if target < 0 or (hasil and target == hasil[-1]):
                    hasil.append(i)
                    continue
                self.item[i], self.item[target] = self.item[target], self.item[i]
                hasil.append(target)
        else:
            for i in reversed(indeks):
                target = i + 1
                if target >= len(self.item) or (hasil and target == hasil[-1]):
                    hasil.append(i)
                    continue
                self.item[i], self.item[target] = self.item[target], self.item[i]
                hasil.append(target)

        self.segarkan_daftar(status_pesan=False)
        self.pilih_baris(sorted(hasil))
        self.var_status.set("Urutan gambar diperbarui.")

    def bersihkan(self) -> None:
        if not self.item:
            return
        if not messagebox.askyesno("Bersihkan", "Hapus semua gambar dari daftar?", parent=self.root):
            return
        self.item.clear()
        self.output_diatur = False
        self._mengatur_output = True
        self.var_output.set(str(Path.cwd() / "hasil.pdf"))
        self._mengatur_output = False
        self.segarkan_daftar()

    def potong_manual(self) -> None:
        indeks = self.indeks_terpilih()
        if len(indeks) != 1:
            messagebox.showinfo("Potong Manual", "Pilih satu gambar untuk dipotong secara manual.", parent=self.root)
            return
        item = self.item[indeks[0]]
        try:
            dialog = DialogPotongManual(self.root, item)
            self.root.wait_window(dialog)
        except Exception as exc:
            messagebox.showerror("Gagal membuka editor", str(exc), parent=self.root)
            return
        if dialog.hasil is not None:
            item.hasil = dialog.hasil
            self.segarkan_daftar(status_pesan=False)
            self.pilih_baris(indeks)
            self.var_status.set(f"Potongan manual diterapkan: {item.path.name}")

    def potong_otomatis(self) -> None:
        indeks = self.indeks_terpilih()
        if not indeks:
            messagebox.showinfo(
                "Potong Otomatis",
                "Pilih satu atau beberapa gambar untuk dipotong otomatis.",
                parent=self.root,
            )
            return

        target = [self.item[i] for i in indeks]
        self.atursibuk(True, "Mendeteksi tepi dokumen, harap tunggu...")
        threading.Thread(target=self._proses_otomatis, args=(target, indeks), daemon=True).start()

    def _proses_otomatis(self, target: list[ItemGambar], indeks: list[int]) -> None:
        berhasil = 0
        gagal: list[str] = []
        for item in target:
            try:
                sumber = item.gambar_saat_ini()
                hasil = deteksi_dan_luruskan(sumber)
            except Exception:
                hasil = None
            if hasil is None:
                gagal.append(item.path.name)
            else:
                item.hasil = hasil
                berhasil += 1
        self.root.after(0, self._selesai_otomatis, berhasil, gagal, indeks)

    def _selesai_otomatis(self, berhasil: int, gagal: list[str], indeks: list[int]) -> None:
        self.atursibuk(False)
        self.segarkan_daftar(status_pesan=False)
        self.pilih_baris(indeks)

        if gagal:
            contoh = ", ".join(gagal[:3])
            if len(gagal) > 3:
                contoh += ", ..."
            pesan = (
                f"Berhasil: {berhasil} gambar. "
                f"Tidak terdeteksi: {len(gagal)} gambar ({contoh}). "
                "Anda bisa coba potong manual untuk gambar tersebut."
            )
            self.var_status.set(pesan)
            messagebox.showwarning("Potong otomatis selesai", pesan, parent=self.root)
        else:
            self.var_status.set(f"Potong otomatis berhasil untuk {berhasil} gambar.")
            messagebox.showinfo(
                "Potong otomatis selesai",
                f"Tepi dokumen terdeteksi dan diluruskan untuk {berhasil} gambar.",
                parent=self.root,
            )

    def reset_potongan(self) -> None:
        indeks = self.indeks_terpilih()
        if not indeks:
            messagebox.showinfo(
                "Reset Potongan",
                "Pilih gambar yang ingin dikembalikan ke kondisi asli.",
                parent=self.root,
            )
            return
        for i in indeks:
            self.item[i].hasil = None
        self.segarkan_daftar(status_pesan=False)
        self.pilih_baris(indeks)
        self.var_status.set(f"Potongan direset untuk {len(indeks)} gambar.")

    def pilih_output(self) -> None:
        sekarang = Path(self.var_output.get().strip() or "hasil.pdf").expanduser()
        awal = str(sekarang.parent if sekarang.parent.exists() else Path.cwd())
        pilihan = filedialog.asksaveasfilename(
            title="Simpan PDF sebagai",
            defaultextension=".pdf",
            initialdir=awal,
            initialfile=sekarang.name or "hasil.pdf",
            filetypes=[("Berkas PDF", "*.pdf")],
            parent=self.root,
        )
        if pilihan:
            self.output_diatur = True
            self.var_output.set(pilihan)

    def konversi(self) -> None:
        if not self.item:
            messagebox.showwarning("Belum ada gambar", "Tambahkan gambar terlebih dahulu.", parent=self.root)
            return

        teks_output = self.var_output.get().strip()
        if not teks_output:
            messagebox.showerror("Nama PDF kosong", "Isi lokasi dan nama file PDF.", parent=self.root)
            return

        output = Path(teks_output).expanduser()
        if output.suffix.lower() != ".pdf":
            output = output.with_suffix(".pdf")

        if output.exists() and not messagebox.askyesno(
            "Timpa file", f"{output.name} sudah ada. Timpa file itu?", parent=self.root
        ):
            return

        dpi: float | None = None
        teks_dpi = self.var_dpi.get().strip().replace(",", ".")
        if teks_dpi:
            try:
                dpi = float(teks_dpi)
            except ValueError:
                messagebox.showerror("DPI tidak valid", "Isi DPI dengan angka.", parent=self.root)
                return
            if dpi <= 0:
                messagebox.showerror("DPI tidak valid", "Nilai DPI harus lebih dari nol.", parent=self.root)
                return

        sumber = [it.hasil.copy() if it.hasil is not None else it.path for it in self.item]
        self.atursibuk(True, "Memproses gambar, harap tunggu...")
        threading.Thread(target=self._proses, args=(sumber, output, dpi), daemon=True).start()

    def atursibuk(self, sibuk: bool, pesan: str = "") -> None:
        keadaan = "disabled" if sibuk else "normal"
        for tombol in [*self.tombol, self.tombol_konversi]:
            try:
                tombol.configure(state=keadaan)
            except tk.TclError:
                pass

        if sibuk:
            if pesan:
                self.var_status.set(pesan)
            self.progres.start(12)
        else:
            self.progres.stop()

    def _proses(self, gambar: list, output: Path, dpi: float | None) -> None:
        try:
            buat_pdf(gambar, output, dpi)
        except Exception as exc:
            self.root.after(0, self._selesai, False, str(exc), output)
        else:
            self.root.after(0, self._selesai, True, "", output)

    def _selesai(self, sukses: bool, pesan: str, output: Path) -> None:
        self.atursibuk(False)
        if not sukses:
            messagebox.showerror("Gagal membuat PDF", pesan, parent=self.root)
            self.var_status.set("Gagal membuat PDF.")
            return

        self.var_status.set(f"Berhasil dibuat: {output}")
        if messagebox.askyesno(
            "Selesai",
            f"PDF berhasil dibuat di:\n{output}\n\nBuka folder hasil?",
            parent=self.root,
        ):
            try:
                os.startfile(output.parent)
            except (AttributeError, OSError):
                pass


def main() -> None:
    root = tk.Tk()
    AplikasiKonversi(root)
    root.mainloop()


if __name__ == "__main__":
    main()
