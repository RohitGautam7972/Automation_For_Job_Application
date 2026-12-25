from __future__ import annotations

import hashlib
from pathlib import Path

from database.db import Database
from modules.gmail_sender import EmailAttachment


MAX_RESUME_BYTES = 10 * 1024 * 1024
RESUME_EXTENSIONS = {".pdf", ".docx", ".txt"}


def resume_directory(owner_email: str) -> Path:
    owner_key = hashlib.sha256(owner_email.strip().lower().encode("utf-8")).hexdigest()[:24]
    return Path("data") / "resumes" / owner_key


def resume_file_path(owner_email: str, stored_filename: str) -> Path:
    if (
        not stored_filename
        or stored_filename in {".", ".."}
        or "/" in stored_filename
        or "\\" in stored_filename
    ):
        raise ValueError("The stored resume filename is invalid.")

    directory = resume_directory(owner_email).resolve()
    path = (directory / stored_filename).resolve()
    if path.parent != directory:
        raise ValueError("The stored resume path is invalid.")
    return path


def load_resume_attachment(
    database: Database,
    owner_email: str,
    resume_id: str,
) -> EmailAttachment:
    resume = database.get_resume(owner_email, resume_id)
    if resume is None:
        raise LookupError("The selected resume is no longer available.")

    filename = str(resume["original_filename"])
    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or any(ord(character) < 32 for character in filename)
        or Path(filename).suffix.lower() not in RESUME_EXTENSIONS
    ):
        raise ValueError("The selected resume has an invalid filename or file type.")

    path = resume_file_path(owner_email, str(resume["stored_filename"]))
    try:
        content = path.read_bytes()
    except OSError as error:
        raise ValueError("The selected resume file is unavailable. Re-upload it in My Profile.") from error

    if not content:
        raise ValueError("The selected resume file is empty.")
    if len(content) > MAX_RESUME_BYTES:
        raise ValueError("Resume attachments must be 10 MB or smaller.")
    return EmailAttachment(filename=filename, content=content)
