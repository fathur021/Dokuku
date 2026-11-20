"""Menggabungkan satu atau beberapa gambar menjadi satu berkas PDF."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Sequence

from PIL import Image, UnidentifiedImageError

EKSTENSI = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp"}


def kunci_urutan(path: Path) -> list[tuple[int, object]]:
    """Urutkan nama seperti gambar2.jpg sebelum gambar10.jpg."""
    return [
        (0, int(bagian)) if bagian.isdigit() else (1, bagian.lower())
        for bagian in re.split(r"(\d+)", path.name)
        if bagian
    ]


def kumpulkan_gambar(inputan: list[str], rekursif: bool) -> list[Path]:
    hasil: list[Path] = []

    for item in inputan:
        path = Path(item).expanduser()

        if path.is_dir():
            pencarian = path.rglob("*") if rekursif else path.glob("*")
            hasil.extend(
                p
                for p in sorted(pencarian, key=kunci_urutan)
                if p.is_file() and p.suffix.lower() in EKSTENSI
            )
        elif path.is_file():
            if path.suffix.lower() not in EKSTENSI:
                raise ValueError(f"Format tidak didukung: {path}")
            hasil.append(path)
        else:
            raise FileNotFoundError(f"Tidak ditemukan: {path}")

    unik: list[Path] = []
    sudah: set[Path] = set()
    for path in hasil:
        kunci = path.resolve()
        if kunci not in sudah:
            sudah.add(kunci)
            unik.append(path)

    return unik


def jadi_halaman(gambar: Image.Image) -> Image.Image:
    """Ubah gambar ke RGB karena PDF tidak menyimpan transparansi."""
    if (
        gambar.mode in {"RGBA", "LA"}
        or (gambar.mode == "P" and "transparency" in gambar.info)
    ):
        rgba = gambar.convert("RGBA")
        latar = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(latar, rgba).convert("RGB")

    if gambar.mode != "RGB":
        return gambar.convert("RGB")

    return gambar.copy()


def buat_pdf(
    gambar: Sequence[Path | str | Image.Image],
    keluaran: Path,
    dpi: float | None,
) -> None:
    halaman: list[Image.Image] = []
    dpi_pertama: float | None = None

    try:
        for sumber in gambar:
            if isinstance(sumber, Image.Image):
                img = sumber
                if dpi_pertama is None and img.info.get("dpi"):
                    dpi_pertama = float(img.info["dpi"][0])
                halaman.append(jadi_halaman(img))
                continue

            path = Path(sumber)
            with Image.open(path) as img:
                img.load()
                if dpi_pertama is None and img.info.get("dpi"):
                    dpi_pertama = float(img.info["dpi"][0])
                halaman.append(jadi_halaman(img))
    except UnidentifiedImageError as exc:
        raise ValueError(f"Gambar tidak bisa dibaca: {exc}") from exc

    if not halaman:
        raise ValueError("Tidak ada gambar untuk dikonversi.")

    resolusi = dpi if dpi is not None else (dpi_pertama or 72.0)
    keluaran.parent.mkdir(parents=True, exist_ok=True)

    try:
        halaman[0].save(
            keluaran,
            "PDF",
            save_all=True,
            append_images=halaman[1:],
            resolution=resolusi,
            title=keluaran.stem,
        )
    finally:
        for h in halaman:
            h.close()


def parse_argumen() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Menggabungkan satu atau beberapa gambar menjadi satu PDF."
    )
    parser.add_argument(
        "gambar",
        nargs="+",
        help="Berkas gambar atau folder berisi gambar.",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="output.pdf",
        help="Nama PDF hasil (default: output.pdf).",
    )
    parser.add_argument(
        "--dpi",
        type=float,
        default=None,
        help="Resolusi PDF. Tanpa ini, dpi gambar pertama dipakai (default: 72).",
    )
    parser.add_argument(
        "--rekursif",
        action="store_true",
        help="Cari gambar juga di subfolder.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_argumen()
    keluaran = Path(args.output).expanduser()
    if keluaran.suffix.lower() != ".pdf":
        keluaran = keluaran.with_suffix(".pdf")

    try:
        gambar = kumpulkan_gambar(args.gambar, args.rekursif)
        if not gambar:
            raise ValueError("Tidak ada gambar yang cocok ditemukan.")
        buat_pdf(gambar, keluaran, args.dpi)
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(f"Gagal: {exc}", file=sys.stderr)
        return 1

    print(f"Selesai: {keluaran.resolve()} ({len(gambar)} halaman)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
