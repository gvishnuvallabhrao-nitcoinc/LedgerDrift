"""Turns an uploaded contract file (PDF or plain text) into raw text for the
extraction pipeline. This is the only place free-text handling happens
before structured LLM extraction takes over (Section 9: no regex parsing of
contract content)."""
import io

from pypdf import PdfReader


def extract_text(filename: str, file_bytes: bytes) -> str:
    if filename.lower().endswith(".pdf"):
        reader = PdfReader(io.BytesIO(file_bytes))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    return file_bytes.decode("utf-8", errors="replace")
