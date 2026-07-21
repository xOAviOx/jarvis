"""OCR: Apple Vision via `ocrmac` (primary), Tesseract via `pytesseract` (fallback).

Both are free and on-device. Vision is native and best on macOS; Tesseract is
only used if Vision fails and the `tesseract` binary + pytesseract are present.
"""
from __future__ import annotations


def _ocr_vision(path: str) -> str:
    from ocrmac import ocrmac
    annotations = ocrmac.OCR(path).recognize()  # [(text, confidence, bbox), ...]
    return "\n".join(a[0] for a in annotations if a and a[0])


def _ocr_tesseract(path: str) -> str:
    import pytesseract          # optional; only if installed
    from PIL import Image
    return pytesseract.image_to_string(Image.open(path))


def ocr_image(path: str) -> tuple[str, str]:
    """Return (text, engine) where engine is 'vision', 'tesseract', or 'none'."""
    try:
        return _ocr_vision(path), "vision"
    except Exception:
        pass
    try:
        return _ocr_tesseract(path), "tesseract"
    except Exception:
        return "", "none"
