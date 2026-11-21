"""Fungsi bantu untuk pengolahan berkas PDF."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from pypdf import PdfReader, PdfWriter


def gabung_pdf(sumber: Sequence[Path | str], keluaran: Path | str) -> int:
    """Gabungkan beberapa PDF menjadi satu file. Mengembalikan jumlah halaman."""
    output = Path(keluaran)
    if output.suffix.lower() != ".pdf":
        output = output.with_suffix(".pdf")
    output.parent.mkdir(parents=True, exist_ok=True)

    writer = PdfWriter()
    total = 0
    try:
        for item in sumber:
            path = Path(item)
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                try:
                    reader.decrypt("")
                except Exception as exc:
                    raise ValueError(
                        f"PDF terkunci dan tidak bisa dibuka: {path.name}"
                    ) from exc
            for halaman in reader.pages:
                writer.add_page(halaman)
                total += 1

        with output.open("wb") as f:
            writer.write(f)
    finally:
        writer.close()

    return total
