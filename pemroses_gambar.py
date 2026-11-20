"""Fungsi bantu untuk memutar, memotong, dan mendeteksi tepi dokumen."""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image


def putar_gambar(img: Image.Image, derajat: int) -> Image.Image:
    """Putar gambar searah jarum jam dalam kelipatan 90 derajat."""
    derajat = derajat % 360
    if derajat == 0:
        return img.copy()
    if derajat == 90:
        return img.transpose(Image.Transpose.ROTATE_270)
    if derajat == 180:
        return img.transpose(Image.Transpose.ROTATE_180)
    if derajat == 270:
        return img.transpose(Image.Transpose.ROTATE_90)

    # fallback untuk sudut lain (jaga ukuran penuh)
    return img.rotate(-derajat, expand=True, fillcolor=(255, 255, 255))


def potong_gambar(img: Image.Image, kotak: tuple[int, int, int, int]) -> Image.Image:
    """Potong gambar dengan kotak (kiri, atas, kanan, bawah) yang aman."""
    kiri, atas, kanan, bawah = kotak
    kiri = max(0, min(int(kiri), img.width - 1))
    atas = max(0, min(int(atas), img.height - 1))
    kanan = max(kiri + 1, min(int(kanan), img.width))
    bawah = max(atas + 1, min(int(bawah), img.height))
    return img.crop((kiri, atas, kanan, bawah))


def _urutkan_titik(pts: np.ndarray) -> np.ndarray:
    """Urutkan 4 titik menjadi: kiri-atas, kanan-atas, kanan-bawah, kiri-bawah."""
    pts = pts.reshape(4, 2).astype("float32")
    jumlah = pts.sum(axis=1)
    selisih = np.diff(pts, axis=1).reshape(-1)

    kiri_atas = pts[np.argmin(jumlah)]
    kanan_bawah = pts[np.argmax(jumlah)]
    kanan_atas = pts[np.argmin(selisih)]
    kiri_bawah = pts[np.argmax(selisih)]
    return np.array([kiri_atas, kanan_atas, kanan_bawah, kiri_bawah], dtype="float32")


def _cari_kontur_dokumen(tepi: np.ndarray, luas_gambar: float) -> np.ndarray | None:
    kontur, _ = cv2.findContours(tepi, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    kontur = sorted(kontur, key=cv2.contourArea, reverse=True)

    for c in kontur[:8]:
        luas = cv2.contourArea(c)
        if luas < luas_gambar * 0.2:
            continue
        keliling = cv2.arcLength(c, True)
        hampiran = cv2.approxPolyDP(c, 0.02 * keliling, True)
        if len(hampiran) == 4 and cv2.isContourConvex(hampiran):
            return hampiran
    return None


def deteksi_dan_luruskan(img: Image.Image) -> Image.Image | None:
    """Deteksi tepi dokumen dan luruskan perspektif. Kembalikan None jika gagal."""
    if img.width < 80 or img.height < 80:
        return None

    # Bekerja pada salinan yang diperkecil agar cepat
    maks = 1600
    skala = min(1.0, maks / max(img.width, img.height))
    lebar_kecil = max(1, int(img.width * skala))
    tinggi_kecil = max(1, int(img.height * skala))
    kecil = img.convert("RGB").resize((lebar_kecil, tinggi_kecil), Image.Resampling.LANCZOS)
    arr = np.array(kecil)

    abu = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    abu = cv2.GaussianBlur(abu, (5, 5), 0)

    # Coba beberapa metode tepi
    kandidat: list[np.ndarray] = []
    tepi_canny = cv2.Canny(abu, 50, 150)
    tepi_canny = cv2.dilate(tepi_canny, np.ones((3, 3), np.uint8), iterations=1)
    kandidat.append(tepi_canny)

    _, tepi_otsu = cv2.threshold(abu, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    kandidat.append(tepi_otsu)
    kandidat.append(cv2.bitwise_not(tepi_otsu))

    tepi_adapt = cv2.adaptiveThreshold(
        abu, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
    )
    kandidat.append(tepi_adapt)

    luas_kecil = float(lebar_kecil * tinggi_kecil)
    kontur = None
    for tepi in kandidat:
        kontur = _cari_kontur_dokumen(tepi, luas_kecil)
        if kontur is not None:
            break

    if kontur is None:
        return None

    titik = _urutkan_titik(kontur.reshape(4, 2))
    if skala != 1.0:
        titik = titik / skala

    (ka, kna, knb, kb) = titik
    lebar_atas = np.linalg.norm(kna - ka)
    lebar_bawah = np.linalg.norm(knb - kb)
    lebar_baru = int(max(lebar_atas, lebar_bawah))

    tinggi_kiri = np.linalg.norm(kb - ka)
    tinggi_kanan = np.linalg.norm(knb - kna)
    tinggi_baru = int(max(tinggi_kiri, tinggi_kanan))

    if lebar_baru < 50 or tinggi_baru < 50:
        return None

    tujuan = np.array(
        [
            [0, 0],
            [lebar_baru - 1, 0],
            [lebar_baru - 1, tinggi_baru - 1],
            [0, tinggi_baru - 1],
        ],
        dtype="float32",
    )

    matriks = cv2.getPerspectiveTransform(titik.astype("float32"), tujuan)
    asli = np.array(img.convert("RGB"))
    hasil = cv2.warpPerspective(asli, matriks, (lebar_baru, tinggi_baru))
    return Image.fromarray(hasil)
