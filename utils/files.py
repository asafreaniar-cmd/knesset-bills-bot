"""
utils/files.py — File download and text extraction.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional

import requests

logger = logging.getLogger(__name__)


def download_file(
    url: str,
    dest_path: Path,
    overwrite: bool = False,
    timeout: int = 30,
    retry_attempts: int = 3,
    retry_delay: float = 2.0,
) -> bool:
    """
    Download url → dest_path.
    Returns True on success, False on permanent failure.
    """
    if not overwrite and dest_path.exists() and dest_path.stat().st_size > 0:
        logger.debug(f"File exists, skipping download: {dest_path.name}")
        return True

    dest_path.parent.mkdir(parents=True, exist_ok=True)

    for attempt in range(1, retry_attempts + 1):
        try:
            resp = requests.get(
                url,
                timeout=timeout,
                stream=True,
                headers={"User-Agent": "KnessetBillsBot/1.0 (non-commercial research)"},
            )
            resp.raise_for_status()
            with open(dest_path, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=8192):
                    fh.write(chunk)
            logger.info(f"  ↓ Downloaded: {dest_path.name} ({dest_path.stat().st_size // 1024} KB)")
            return True
        except requests.RequestException as exc:
            logger.warning(f"  Download attempt {attempt}/{retry_attempts} failed: {exc}")
            if attempt < retry_attempts:
                time.sleep(retry_delay * attempt)

    logger.error(f"  Failed to download after {retry_attempts} attempts: {url}")
    return False


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------

def extract_text_from_pdf(file_path: Path) -> str:
    try:
        import pdfplumber
    except ImportError:
        logger.error("pdfplumber not installed — cannot extract PDF text.")
        return ""
    texts: list[str] = []
    try:
        with pdfplumber.open(str(file_path)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    texts.append(t.strip())
    except Exception as exc:
        logger.warning(f"  PDF extraction error ({file_path.name}): {exc}")
    return "\n\n".join(texts)


def extract_text_from_docx(file_path: Path) -> str:
    try:
        from docx import Document
    except ImportError:
        logger.error("python-docx not installed — cannot extract DOCX text.")
        return ""
    parts: list[str] = []
    try:
        doc = Document(str(file_path))
        for para in doc.paragraphs:
            t = para.text.strip()
            if t:
                parts.append(t)
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    t = cell.text.strip()
                    if t:
                        parts.append(t)
    except Exception as exc:
        logger.warning(f"  DOCX extraction error ({file_path.name}): {exc}")
    return "\n\n".join(parts)


def convert_docx_to_pdf(docx_path: Path) -> Optional[Path]:
    """
    Convert a .docx file to PDF using LibreOffice (headless).
    Returns the PDF path on success, None on failure.
    LibreOffice must be installed: apt-get install -y libreoffice
    """
    import subprocess

    pdf_path = docx_path.with_suffix(".pdf")
    if pdf_path.exists() and pdf_path.stat().st_size > 0:
        return pdf_path  # already converted

    try:
        result = subprocess.run(
            [
                "libreoffice", "--headless",
                "--convert-to", "pdf",
                "--outdir", str(docx_path.parent),
                str(docx_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0 and pdf_path.exists():
            logger.info(f"  ✓ PDF: {pdf_path.name}")
            return pdf_path
        else:
            logger.warning(f"  LibreOffice conversion failed: {result.stderr[:200]}")
            return None
    except FileNotFoundError:
        logger.warning("  LibreOffice not installed — cannot convert to PDF")
        return None
    except Exception as exc:
        logger.warning(f"  PDF conversion error ({docx_path.name}): {exc}")
        return None


def extract_text(file_path: Path) -> str:
    """Dispatch text extraction by file extension. Returns '' on failure."""
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        return extract_text_from_pdf(file_path)
    if suffix in (".docx", ".doc"):
        return extract_text_from_docx(file_path)
    if suffix == ".txt":
        try:
            return file_path.read_text(encoding="utf-8", errors="replace").strip()
        except Exception as exc:
            logger.warning(f"  TXT read error ({file_path.name}): {exc}")
            return ""
    logger.warning(f"  Unsupported file extension for text extraction: {suffix}")
    return ""
