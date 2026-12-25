from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    project_root: Path
    database_path: Path
    database_url: str
    google_client_id: str
    google_client_secret: str
    google_redirect_uri: str
    credential_encryption_key: str
    max_upload_mb: int
    default_delay_seconds: float
    max_recipients: int

    @classmethod
    def from_env(cls) -> "Settings":
        database_value = os.getenv("MAILPILOT_DATABASE_PATH", "").strip()
        database_path = Path(database_value).expanduser() if database_value else PROJECT_ROOT / "data" / "mailpilot.sqlite3"
        if not database_path.is_absolute():
            database_path = PROJECT_ROOT / database_path
        google_redirect_uri = (
            os.getenv("GOOGLE_REDIRECT_URI", "").strip()
            or os.getenv("RENDER_EXTERNAL_URL", "").strip()
            or "http://localhost:8501"
        )

        return cls(
            project_root=PROJECT_ROOT,
            database_path=database_path,
            database_url=os.getenv("MAILPILOT_DATABASE_URL", "").strip(),
            google_client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
            google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
            google_redirect_uri=google_redirect_uri,
            credential_encryption_key=os.getenv("CREDENTIAL_ENCRYPTION_KEY", "").strip(),
            max_upload_mb=min(5, max(1, int(os.getenv("MAILPILOT_MAX_UPLOAD_MB", "5")))),
            default_delay_seconds=max(0.0, float(os.getenv("MAILPILOT_DEFAULT_DELAY_SECONDS", "2"))),
            max_recipients=max(1, int(os.getenv("MAILPILOT_MAX_RECIPIENTS", "500"))),
        )
