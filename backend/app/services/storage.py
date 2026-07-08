"""Local filesystem storage for uploaded files. MVP-scoped: one managed
volume is enough at this stage (Section 4/8) — swap for object storage post-MVP
if/when it's actually needed."""
import uuid
from pathlib import Path

UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)


def save_upload(file_bytes: bytes, original_filename: str) -> str:
    safe_name = f"{uuid.uuid4()}_{Path(original_filename).name}"
    path = UPLOAD_DIR / safe_name
    path.write_bytes(file_bytes)
    return str(path)


def read_upload(stored_path: str) -> bytes:
    return Path(stored_path).read_bytes()
