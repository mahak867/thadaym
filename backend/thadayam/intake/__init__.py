"""Intake: scan a case folder, detect and hash files, and parse confirmed files into the DB."""
from __future__ import annotations

import shutil

from .service import parse, scan, set_record_type

RECORD_TYPES = ("CDR", "IPDR", "CAF", "BANK", "OTHER")


def ocr_available() -> bool:
    """True when the ``tesseract`` binary is installed (FR-6 is optional)."""
    return shutil.which("tesseract") is not None


__all__ = ["scan", "set_record_type", "parse", "ocr_available", "RECORD_TYPES"]
