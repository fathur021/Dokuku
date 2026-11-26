"""Fungsi untuk mengecilkan ukuran file gambar dan PDF."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter

EKSTENSI_GAMBAR = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp"}
EKSTENSI_PDF = {".pdf"}


@dataclass
class HasilKompresi:
    sumber: Path
    keluaran: Path
    ukuran_awal: int
    ukuran_akhir: int
    pesan: str = ""

    @property
    def persentase(self) -> int:
        if not self.ukuran_awal:
            return 0
        return max(0, round((1 - self.ukuran_akhir / self.ukuran_awal) * 100))


def format_ukuran(jumlah: int) -> str:
    if jumlah >= 1024 * 1024:
        return f"{jumlah / (1024 * 1024):.1f} MB"
    return f"{max(1, jumlah // 1024)} KB"


def _baca_gambar(path: Path) -> Image.Image:
    try:
        with Image.open(path) as img:
            img.load()
            if img.mode in {"RGBA", "LA", "P"}:
                rgba = img.convert("RGBA")
                latar = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                return Image.alpha_composite(latar, rgba).convert("RGB")
            return img.convert("RGB")
    except UnidentifiedImageError as exc:
        raise ValueError(f"Gambar tidak bisa dibaca: {path.name}") from exc


def _perkecil(img: Image.Image, sisi_maks: int | None) -> Image.Image:
    if not sisi_maks:
        return img.copy()
    sisi_terbesar = max(img.size)
    if sisi_terbesar <= sisi_maks:
        return img.copy()
    skala = sisi_maks / sisi_terbesar
    ukuran = (max(1, round(img.width * skala)), max(1, round(img.height * skala)))
    return img.resize(ukuran, Image.Resampling.LANCZOS)


def kompres_gambar(
    sumber: Path | str,
    keluaran: Path | str,
    *,
    target_kb: float | None = None,
    kualitas: int = 80,
    sisi_maks: int | None = None,
) -> HasilKompresi:
    """Kecilkan berkas gambar. Hasil memakai format yang paling kecil."""
    sumber = Path(sumber)
    keluaran = Path(keluaran)
    ukuran_awal = sumber.stat().st_size
    batas = int(target_kb * 1024) if target_kb else None

    img = _perkecil(_baca_gambar(sumber), sisi_maks)
    mutu = max(10, min(100, int(kualitas)))
    data = b""

    for _ in range(12):
        penyangga = io.BytesIO()
        img.save(penyangga, "JPEG", quality=mutu, optimize=True, progressive=True)
        data = penyangga.getvalue()
        if batas is None or len(data) <= batas:
            break
        if mutu > 35:
            mutu = max(30, mutu - 10)
        else:
            lebih_kecil = _perkecil(img, max(1, round(max(img.size) * 0.85)))
            if lebih_kecil.size == img.size:
                break
            img = lebih_kecil
            mutu = min(mutu, 55)

    keluaran.parent.mkdir(parents=True, exist_ok=True)
    keluaran_akhir = keluaran

    # JPG bisa lebih besar dari berkas asli; pakai format yang benar-benar lebih kecil.
    if len(data) > ukuran_awal:
        penyangga_png = io.BytesIO()
        img.save(penyangga_png, "PNG", optimize=True)
        data_png = penyangga_png.getvalue()
        if len(data_png) < len(data):
            data = data_png
            keluaran_akhir = keluaran.with_suffix(".png")

    if len(data) >= ukuran_awal:
        data = sumber.read_bytes()
        keluaran_akhir = keluaran.with_suffix(sumber.suffix.lower())
        pesan = "sudah optimal, disalin apa adanya"
    else:
        pesan = "target belum tercapai" if batas and len(data) > batas else ""

    keluaran_akhir.write_bytes(data)
    return HasilKompresi(sumber, keluaran_akhir, ukuran_awal, len(data), pesan)


def kompres_pdf(
    sumber: Path | str,
    keluaran: Path | str,
    *,
    target_kb: float | None = None,
    kualitas: int = 70,
    sisi_maks: int | None = 1600,
) -> HasilKompresi:
    """Kecilkan PDF dengan mengompresi gambar di dalamnya."""
    sumber = Path(sumber)
    keluaran = Path(keluaran)
    ukuran_awal = sumber.stat().st_size
    batas = int(target_kb * 1024) if target_kb else None

    reader = PdfReader(str(sumber))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ValueError(f"PDF terkunci dan tidak bisa dibuka: {sumber.name}") from exc

    mutu = max(10, min(100, int(kualitas)))
    batas_sisi = sisi_maks
    data = b""
    gambar_diubah = 0

    for _ in range(8):
        writer = PdfWriter()
        writer.append(reader)
        gambar_diubah = 0

        for halaman in writer.pages:
            for gambar in list(halaman.images):
                try:
                    img = gambar.image.convert("RGB")
                    img = _perkecil(img, batas_sisi)
                    gambar.replace(img, quality=mutu, optimize=True)
                    gambar_diubah += 1
                except Exception:
                    continue

        for halaman in writer.pages:
            try:
                halaman.compress_content_streams()
            except Exception:
                pass

        try:
            writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)
        except Exception:
            pass

        penyangga = io.BytesIO()
        writer.write(penyangga)
        data = penyangga.getvalue()
        writer.close()

        if batas is None or len(data) <= batas:
            break
        if mutu > 40:
            mutu = max(35, mutu - 10)
        elif batas_sisi and batas_sisi > 400:
            batas_sisi = max(400, int(batas_sisi * 0.8))
        else:
            break

    keluaran.parent.mkdir(parents=True, exist_ok=True)
    if len(data) >= ukuran_awal:
        data = sumber.read_bytes()
        pesan = "sudah optimal, disalin apa adanya"
    elif batas and len(data) > batas:
        pesan = "target belum tercapai"
    elif not gambar_diubah:
        pesan = "tidak ada gambar di dalam PDF"
    else:
        pesan = ""
    keluaran.write_bytes(data)
    return HasilKompresi(sumber, keluaran, ukuran_awal, len(data), pesan)
