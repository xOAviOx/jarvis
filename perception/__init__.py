"""Perception (Phase 3) — screen context on escalation.

When (and only when) the router escalates, capture the screen with
`screencapture -x`, OCR it (ocrmac / Apple Vision, with Tesseract fallback),
and fold the extracted text into the Claude prompt. A change-detection guard
avoids re-OCRing identical frames. Empty for now.
"""
