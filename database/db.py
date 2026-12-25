from __future__ import annotations

import hashlib
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class DatabaseConnection:
    def __init__(self, connection: Any, *, postgres: bool):
        self._connection = connection
        self._postgres = postgres

    def execute(self, query: str, parameters: tuple[object, ...] = ()) -> Any:
        if self._postgres:
            query = self._postgres_placeholders(query)
        return self._connection.execute(query, parameters)

    def executemany(self, query: str, parameters: Iterable[tuple[object, ...]]) -> Any:
        if self._postgres:
            query = self._postgres_placeholders(query)
            return self._connection.cursor().executemany(query, parameters)
        return self._connection.executemany(query, parameters)

    def _postgres_placeholders(self, query: str) -> str:
        result: list[str] = []
        in_string = False
        index = 0
        while index < len(query):
            char = query[index]
            if char == "'":
                result.append(char)
                if in_string and index + 1 < len(query) and query[index + 1] == "'":
                    result.append("'")
                    index += 2
                    continue
                in_string = not in_string
            elif char == "?" and not in_string:
                result.append("%s")
            elif char == "%":
                result.append("%%")
            else:
                result.append(char)
            index += 1
        return "".join(result)

    def __enter__(self) -> DatabaseConnection:
        self._connection.__enter__()
        return self

    def __exit__(self, error_type: object, error: object, traceback: object) -> object:
        try:
            return self._connection.__exit__(error_type, error, traceback)
        finally:
            self._connection.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)


DatabaseRow = sqlite3.Row | dict[str, Any]


class Database:
    def __init__(self, path: Path | str, *, initialize: bool = True):
        self.path = path
        self.is_postgres = isinstance(path, str) and path.startswith(
            ("postgres://", "postgresql://", "postgresql+psycopg://")
        )
        if self.is_postgres:
            self.path = self._secure_postgres_url(path)
        else:
            self.path = Path(path)
            self.path.parent.mkdir(parents=True, exist_ok=True)
        if initialize:
            self.initialize()

    @staticmethod
    def _secure_postgres_url(url: str) -> str:
        parsed = urlsplit(url)
        scheme = "postgresql" if parsed.scheme == "postgresql+psycopg" else parsed.scheme
        query = parse_qsl(parsed.query, keep_blank_values=True)
        sslmodes = [value.lower() for key, value in query if key.lower() == "sslmode"]
        loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if sslmodes and sslmodes[-1] not in {"require", "verify-ca", "verify-full"}:
            if sslmodes[-1] != "disable" or not loopback:
                raise ValueError("PostgreSQL connections must use SSL except on localhost loopback.")
        if not sslmodes:
            query.append(("sslmode", "disable" if loopback else "require"))
        else:
            query = [(key, value) for key, value in query if key.lower() != "sslmode"]
            query.append(("sslmode", sslmodes[-1]))
        return urlunsplit((scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))

    def connect(self) -> DatabaseConnection:
        if self.is_postgres:
            try:
                import psycopg
                from psycopg.rows import dict_row
            except ImportError as error:
                raise RuntimeError(
                    "PostgreSQL support requires psycopg. Install the project requirements."
                ) from error
            connection = psycopg.connect(self.path, connect_timeout=15, row_factory=dict_row)
            return DatabaseConnection(connection, postgres=True)
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        return DatabaseConnection(connection, postgres=False)

    @contextmanager
    def session(self) -> Iterator[DatabaseConnection]:
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[DatabaseConnection]:
        connection = self.connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as connection:
            if not self.is_postgres:
                connection.execute("PRAGMA journal_mode = WAL")
            schema = """
                CREATE TABLE IF NOT EXISTS connected_accounts (
                    email TEXT PRIMARY KEY COLLATE NOCASE,
                    encrypted_credentials TEXT NOT NULL,
                    is_connected INTEGER NOT NULL DEFAULT 1 CHECK (is_connected IN (0, 1)),
                    connected_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state_hash TEXT PRIMARY KEY,
                    expires_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS oauth_states_expiry ON oauth_states(expires_at);
                CREATE TABLE IF NOT EXISTS contacts (
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    email TEXT NOT NULL COLLATE NOCASE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (owner_email, email),
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE UNIQUE INDEX IF NOT EXISTS contacts_normalized_unique
                    ON contacts(LOWER(owner_email), LOWER(email));
                CREATE TABLE IF NOT EXISTS campaigns (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    name TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    body TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    delay_seconds REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS campaigns_owner_created
                    ON campaigns(owner_email, created_at DESC);
                CREATE TABLE IF NOT EXISTS campaign_recipients (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id TEXT NOT NULL,
                    original_email TEXT NOT NULL,
                    normalized_email TEXT NOT NULL,
                    status TEXT NOT NULL,
                    gmail_message_id TEXT NOT NULL,
                    error_message TEXT,
                    sent_at TEXT,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    last_attempt_at TEXT,
                    reconciled_at TEXT,
                    application_id TEXT,
                    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS recipients_campaign_status
                    ON campaign_recipients(campaign_id, status, id);
                CREATE TABLE IF NOT EXISTS sending_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id TEXT NOT NULL,
                    recipient_id INTEGER NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    error_details TEXT,
                    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE,
                    FOREIGN KEY (recipient_id) REFERENCES campaign_recipients(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS templates (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    name TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    body TEXT NOT NULL,
                    resume_id TEXT,
                    resume_used TEXT NOT NULL DEFAULT '',
                    delay_seconds REAL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS templates_owner_name ON templates(owner_email, name);
                CREATE TABLE IF NOT EXISTS applications (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    campaign_id TEXT,
                    recipient_id INTEGER,
                    company_name TEXT NOT NULL DEFAULT '',
                    job_position TEXT NOT NULL DEFAULT '',
                    job_location TEXT NOT NULL DEFAULT '',
                    recruiter_name TEXT NOT NULL DEFAULT '',
                    recruiter_email TEXT NOT NULL DEFAULT '',
                    application_date TEXT NOT NULL,
                    application_method TEXT NOT NULL DEFAULT 'Email',
                    email_subject TEXT NOT NULL DEFAULT '',
                    resume_used TEXT NOT NULL DEFAULT '',
                    job_link TEXT NOT NULL DEFAULT '',
                    job_description TEXT NOT NULL DEFAULT '',
                    resume_id TEXT,
                    cover_letter TEXT NOT NULL DEFAULT '',
                    email_content TEXT NOT NULL DEFAULT '',
                    personal_notes TEXT NOT NULL DEFAULT '',
                    preparation_status TEXT NOT NULL DEFAULT 'Not started',
                    status TEXT NOT NULL DEFAULT 'Draft',
                    email_status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE,
                    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL,
                    FOREIGN KEY (recipient_id) REFERENCES campaign_recipients(id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS applications_owner_date
                    ON applications(owner_email, application_date DESC);
                CREATE INDEX IF NOT EXISTS applications_recipient
                    ON applications(owner_email, recruiter_email, status);
                CREATE TABLE IF NOT EXISTS application_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    occurred_at TEXT NOT NULL,
                    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS application_events_timeline
                    ON application_events(application_id, occurred_at, id);
                CREATE TABLE IF NOT EXISTS application_follow_ups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    response TEXT NOT NULL DEFAULT '',
                    completed_at TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS application_follow_ups_due
                    ON application_follow_ups(due_at, completed_at);
                CREATE TABLE IF NOT EXISTS workspace_settings (
                    owner_email TEXT PRIMARY KEY COLLATE NOCASE,
                    block_previously_contacted INTEGER NOT NULL DEFAULT 0 CHECK (block_previously_contacted IN (0, 1)),
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS user_profiles (
                    owner_email TEXT PRIMARY KEY COLLATE NOCASE,
                    full_name TEXT NOT NULL DEFAULT '',
                    professional_email TEXT NOT NULL DEFAULT '',
                    phone_number TEXT NOT NULL DEFAULT '',
                    current_city TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT '',
                    country TEXT NOT NULL DEFAULT '',
                    professional_headline TEXT NOT NULL DEFAULT '',
                    professional_summary TEXT NOT NULL DEFAULT '',
                    linkedin_url TEXT NOT NULL DEFAULT '',
                    github_url TEXT NOT NULL DEFAULT '',
                    portfolio_url TEXT NOT NULL DEFAULT '',
                    profile_photo_path TEXT NOT NULL DEFAULT '',
                    onboarding_completed INTEGER NOT NULL DEFAULT 0 CHECK (onboarding_completed IN (0, 1)),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS profile_education (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    institution_name TEXT NOT NULL DEFAULT '',
                    degree TEXT NOT NULL DEFAULT '',
                    specialization TEXT NOT NULL DEFAULT '',
                    start_year TEXT NOT NULL DEFAULT '',
                    graduation_year TEXT NOT NULL DEFAULT '',
                    cgpa_or_percentage TEXT NOT NULL DEFAULT '',
                    relevant_coursework TEXT NOT NULL DEFAULT '',
                    additional_information TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS profile_education_owner ON profile_education(owner_email);
                CREATE TABLE IF NOT EXISTS profile_experience (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    company_name TEXT NOT NULL DEFAULT '',
                    designation TEXT NOT NULL DEFAULT '',
                    employment_type TEXT NOT NULL DEFAULT '',
                    start_date TEXT NOT NULL DEFAULT '',
                    end_date TEXT NOT NULL DEFAULT '',
                    currently_working INTEGER NOT NULL DEFAULT 0 CHECK (currently_working IN (0, 1)),
                    location TEXT NOT NULL DEFAULT '',
                    responsibilities TEXT NOT NULL DEFAULT '',
                    achievements TEXT NOT NULL DEFAULT '',
                    technologies_used TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS profile_experience_owner ON profile_experience(owner_email);
                CREATE TABLE IF NOT EXISTS profile_skills (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    category TEXT NOT NULL,
                    skill_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE,
                    UNIQUE(owner_email, category, skill_name)
                );
                CREATE INDEX IF NOT EXISTS profile_skills_owner_category ON profile_skills(owner_email, category);
                CREATE TABLE IF NOT EXISTS profile_projects (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    project_name TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    technologies_used TEXT NOT NULL DEFAULT '',
                    project_url TEXT NOT NULL DEFAULT '',
                    github_url TEXT NOT NULL DEFAULT '',
                    role_and_contributions TEXT NOT NULL DEFAULT '',
                    key_achievements TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS profile_projects_owner ON profile_projects(owner_email);
                CREATE TABLE IF NOT EXISTS profile_certifications (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    certification_name TEXT NOT NULL DEFAULT '',
                    issuing_organization TEXT NOT NULL DEFAULT '',
                    issue_date TEXT NOT NULL DEFAULT '',
                    expiration_date TEXT NOT NULL DEFAULT '',
                    credential_url TEXT NOT NULL DEFAULT '',
                    achievement_description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS profile_certifications_owner ON profile_certifications(owner_email);
                CREATE TABLE IF NOT EXISTS profile_preferences (
                    owner_email TEXT PRIMARY KEY COLLATE NOCASE,
                    preferred_job_titles TEXT NOT NULL DEFAULT '',
                    target_industries TEXT NOT NULL DEFAULT '',
                    preferred_locations TEXT NOT NULL DEFAULT '',
                    work_preference TEXT NOT NULL DEFAULT '',
                    minimum_salary TEXT NOT NULL DEFAULT '',
                    preferred_employment_type TEXT NOT NULL DEFAULT '',
                    notice_period TEXT NOT NULL DEFAULT '',
                    experience_level TEXT NOT NULL DEFAULT '',
                    availability TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS user_resumes (
                    id TEXT PRIMARY KEY,
                    owner_email TEXT NOT NULL COLLATE NOCASE,
                    display_name TEXT NOT NULL,
                    original_filename TEXT NOT NULL,
                    stored_filename TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
                    uploaded_at TEXT NOT NULL,
                    FOREIGN KEY (owner_email) REFERENCES connected_accounts(email) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS user_resumes_owner ON user_resumes(owner_email, is_primary, uploaded_at);
                """
            if self.is_postgres:
                schema = schema.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
                schema = schema.replace(" COLLATE NOCASE", "")
            for statement in schema.split(";"):
                if statement.strip():
                    connection.execute(statement)

            def column_names(table: str) -> set[str]:
                if self.is_postgres:
                    rows = connection.execute(
                        """
                        SELECT column_name AS name FROM information_schema.columns
                        WHERE table_schema = current_schema() AND table_name = ?
                        """,
                        (table,),
                    )
                else:
                    rows = connection.execute(f"PRAGMA table_info({table})")
                return {row["name"] for row in rows}

            campaign_columns = column_names("campaigns")
            if "error_message" not in campaign_columns:
                connection.execute("ALTER TABLE campaigns ADD COLUMN error_message TEXT")
            account_columns = column_names("connected_accounts")
            if "is_connected" not in account_columns:
                connection.execute(
                    "ALTER TABLE connected_accounts ADD COLUMN is_connected INTEGER NOT NULL DEFAULT 1"
                )
            recipient_columns = column_names("campaign_recipients")
            if "application_id" not in recipient_columns:
                connection.execute("ALTER TABLE campaign_recipients ADD COLUMN application_id TEXT")
            application_columns = column_names("applications")
            application_migrations = {
                "job_description": "TEXT NOT NULL DEFAULT ''",
                "resume_id": "TEXT",
                "cover_letter": "TEXT NOT NULL DEFAULT ''",
                "email_content": "TEXT NOT NULL DEFAULT ''",
                "personal_notes": "TEXT NOT NULL DEFAULT ''",
                "preparation_status": "TEXT NOT NULL DEFAULT 'Not started'",
            }
            for column, column_definition in application_migrations.items():
                if column not in application_columns:
                    connection.execute(
                        f"ALTER TABLE applications ADD COLUMN {column} {column_definition}"
                    )
            template_columns = column_names("templates")
            template_migrations = {
                "resume_id": "TEXT",
                "resume_used": "TEXT NOT NULL DEFAULT ''",
                "delay_seconds": "REAL",
            }
            for column, column_definition in template_migrations.items():
                if column not in template_columns:
                    connection.execute(
                        f"ALTER TABLE templates ADD COLUMN {column} {column_definition}"
                    )

    def missing_profile_schema(self) -> list[str]:
        required_tables = (
            "user_profiles",
            "profile_education",
            "profile_experience",
            "profile_skills",
            "profile_projects",
            "profile_certifications",
            "profile_preferences",
            "user_resumes",
        )
        required_application_columns = (
            "job_description",
            "resume_id",
            "cover_letter",
            "email_content",
            "personal_notes",
            "preparation_status",
        )
        with self.session() as connection:
            if self.is_postgres:
                placeholders = ", ".join("?" for _ in required_tables)
                rows = connection.execute(
                    f"""
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = current_schema()
                      AND table_name IN ({placeholders})
                    """,
                    required_tables,
                )
                existing_tables = {str(row["table_name"]) for row in rows}
                application_columns = {
                    str(row["column_name"])
                    for row in connection.execute(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = current_schema()
                          AND table_name = 'applications'
                        """
                    )
                }
            else:
                existing_tables = {
                    str(row["name"])
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                application_columns = {
                    str(row["name"])
                    for row in connection.execute("PRAGMA table_info(applications)")
                }

        missing = [f"table {table}" for table in required_tables if table not in existing_tables]
        missing.extend(
            f"applications.{column}"
            for column in required_application_columns
            if column not in application_columns
        )
        return missing

    def save_oauth_state(self, state: str, lifetime_seconds: int = 600) -> None:
        if not state:
            raise ValueError("OAuth state must not be empty.")
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc)
        expires_at = (now + timedelta(seconds=lifetime_seconds)).isoformat(timespec="milliseconds")
        with self.transaction() as connection:
            connection.execute("DELETE FROM oauth_states WHERE expires_at <= ?", (now.isoformat(timespec="milliseconds"),))
            connection.execute(
                """
                INSERT INTO oauth_states(state_hash, expires_at) VALUES (?, ?)
                ON CONFLICT(state_hash) DO UPDATE SET expires_at = excluded.expires_at
                """,
                (state_hash, expires_at),
            )

    def has_pending_oauth_state(self, state: str) -> bool:
        if not state:
            return False
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        with self.session() as connection:
            row = connection.execute(
                "SELECT 1 FROM oauth_states WHERE state_hash = ? AND expires_at > ?",
                (state_hash, utc_now()),
            ).fetchone()
        return row is not None

    def get_profile(self, owner_email: str) -> DatabaseRow | None:
        with self.session() as connection:
            return connection.execute(
                "SELECT * FROM user_profiles WHERE owner_email = ?", (owner_email,)
            ).fetchone()

    def save_profile(
        self,
        owner_email: str,
        fields: dict[str, object],
        *,
        onboarding_completed: bool | None = None,
    ) -> None:
        allowed = {
            "full_name", "professional_email", "phone_number", "current_city", "state",
            "country", "professional_headline", "professional_summary", "linkedin_url",
            "github_url", "portfolio_url", "profile_photo_path",
        }
        values = {key: str(fields.get(key, "")).strip() for key in allowed if key in fields}
        now = utc_now()
        with self.transaction() as connection:
            existing = connection.execute(
                "SELECT 1 FROM user_profiles WHERE owner_email = ?", (owner_email,)
            ).fetchone()
            if existing is None:
                columns = ["owner_email", "created_at", "updated_at"]
                parameters: list[object] = [owner_email, now, now]
                for key, value in values.items():
                    columns.append(key)
                    parameters.append(value)
                if onboarding_completed is not None:
                    columns.append("onboarding_completed")
                    parameters.append(int(onboarding_completed))
                placeholders = ", ".join("?" for _ in columns)
                connection.execute(
                    f"INSERT INTO user_profiles({', '.join(columns)}) VALUES ({placeholders})",
                    tuple(parameters),
                )
                return
            if values:
                assignments = ", ".join(f"{key} = ?" for key in values)
                parameters = [*values.values(), now, owner_email]
                query = f"UPDATE user_profiles SET {assignments}, updated_at = ? WHERE owner_email = ?"
                connection.execute(query, tuple(parameters))
            if onboarding_completed is not None:
                connection.execute(
                    "UPDATE user_profiles SET onboarding_completed = ?, updated_at = ? WHERE owner_email = ?",
                    (int(onboarding_completed), now, owner_email),
                )

    def list_profile_rows(self, owner_email: str, table: str) -> list[DatabaseRow]:
        allowed = {
            "profile_education": "created_at",
            "profile_experience": "created_at",
            "profile_skills": "category, skill_name",
            "profile_projects": "created_at",
            "profile_certifications": "created_at",
        }
        if table not in allowed:
            raise ValueError("Unknown profile table.")
        with self.session() as connection:
            return list(connection.execute(
                f"SELECT * FROM {table} WHERE owner_email = ? ORDER BY {allowed[table]}",
                (owner_email,),
            ))

    def save_profile_row(
        self,
        owner_email: str,
        table: str,
        fields: dict[str, object],
        row_id: str | None = None,
    ) -> str:
        table_fields = {
            "profile_education": {
                "institution_name", "degree", "specialization", "start_year", "graduation_year",
                "cgpa_or_percentage", "relevant_coursework", "additional_information",
            },
            "profile_experience": {
                "company_name", "designation", "employment_type", "start_date", "end_date",
                "currently_working", "location", "responsibilities", "achievements", "technologies_used",
            },
            "profile_projects": {
                "project_name", "description", "technologies_used", "project_url", "github_url",
                "role_and_contributions", "key_achievements",
            },
            "profile_certifications": {
                "certification_name", "issuing_organization", "issue_date", "expiration_date",
                "credential_url", "achievement_description",
            },
            "profile_skills": {"category", "skill_name"},
        }
        if table not in table_fields:
            raise ValueError("Unknown profile table.")
        clean = {}
        for key in table_fields[table]:
            if key in fields:
                clean[key] = int(fields[key]) if key == "currently_working" else str(fields[key]).strip()
        if table == "profile_skills" and (not clean.get("category") or not clean.get("skill_name")):
            raise ValueError("Skill category and name are required.")
        now = utc_now()
        with self.transaction() as connection:
            if row_id:
                existing = connection.execute(
                    f"SELECT id FROM {table} WHERE id = ? AND owner_email = ?", (row_id, owner_email)
                ).fetchone()
                if existing is None:
                    raise LookupError("Profile record not found.")
                assignments = ", ".join(f"{key} = ?" for key in clean)
                parameters: list[object] = [*clean.values()]
                if table != "profile_skills":
                    assignments += ", updated_at = ?"
                    parameters.append(now)
                parameters.extend((row_id, owner_email))
                connection.execute(
                    f"UPDATE {table} SET {assignments} WHERE id = ? AND owner_email = ?",
                    tuple(parameters),
                )
                return row_id
            generated = str(uuid.uuid4())
            columns = ["id", "owner_email", "created_at"]
            parameters = [generated, owner_email, now]
            if table != "profile_skills":
                columns.append("updated_at")
                parameters.append(now)
            for key, value in clean.items():
                columns.append(key)
                parameters.append(value)
            placeholders = ", ".join("?" for _ in columns)
            connection.execute(
                f"INSERT INTO {table}({', '.join(columns)}) VALUES ({placeholders})",
                tuple(parameters),
            )
            return generated

    def delete_profile_row(self, owner_email: str, table: str, row_id: str) -> None:
        if table not in {"profile_education", "profile_experience", "profile_skills", "profile_projects", "profile_certifications"}:
            raise ValueError("Unknown profile table.")
        with self.transaction() as connection:
            result = connection.execute(
                f"DELETE FROM {table} WHERE id = ? AND owner_email = ?", (row_id, owner_email)
            )
            if result.rowcount != 1:
                raise LookupError("Profile record not found.")

    def get_profile_preferences(self, owner_email: str) -> DatabaseRow | None:
        with self.session() as connection:
            return connection.execute(
                "SELECT * FROM profile_preferences WHERE owner_email = ?", (owner_email,)
            ).fetchone()

    def save_profile_preferences(self, owner_email: str, fields: dict[str, object]) -> None:
        allowed = {
            "preferred_job_titles", "target_industries", "preferred_locations", "work_preference",
            "minimum_salary", "preferred_employment_type", "notice_period", "experience_level", "availability",
        }
        clean = {key: str(fields.get(key, "")).strip() for key in allowed}
        now = utc_now()
        with self.transaction() as connection:
            existing = connection.execute(
                "SELECT 1 FROM profile_preferences WHERE owner_email = ?", (owner_email,)
            ).fetchone()
            if existing is None:
                columns = ["owner_email", "updated_at", *clean]
                placeholders = ", ".join("?" for _ in columns)
                connection.execute(
                    f"INSERT INTO profile_preferences({', '.join(columns)}) VALUES ({placeholders})",
                    tuple([owner_email, now, *clean.values()]),
                )
            else:
                assignments = ", ".join(f"{key} = ?" for key in clean)
                connection.execute(
                    f"UPDATE profile_preferences SET {assignments}, updated_at = ? WHERE owner_email = ?",
                    tuple([*clean.values(), now, owner_email]),
                )

    def add_resume(
        self,
        owner_email: str,
        *,
        display_name: str,
        original_filename: str,
        stored_filename: str,
        mime_type: str,
        file_size: int,
        is_primary: bool = False,
    ) -> str:
        resume_id = str(uuid.uuid4())
        now = utc_now()
        with self.transaction() as connection:
            if is_primary:
                connection.execute(
                    "UPDATE user_resumes SET is_primary = 0 WHERE owner_email = ?", (owner_email,)
                )
            connection.execute(
                """
                INSERT INTO user_resumes(
                    id, owner_email, display_name, original_filename, stored_filename,
                    mime_type, file_size, is_primary, uploaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resume_id, owner_email, display_name, original_filename, stored_filename,
                    mime_type, int(file_size), int(is_primary), now,
                ),
            )
        return resume_id

    def list_resumes(self, owner_email: str) -> list[DatabaseRow]:
        with self.session() as connection:
            return list(connection.execute(
                "SELECT * FROM user_resumes WHERE owner_email = ? ORDER BY is_primary DESC, uploaded_at DESC",
                (owner_email,),
            ))

    def get_resume(self, owner_email: str, resume_id: str) -> DatabaseRow | None:
        with self.session() as connection:
            return connection.execute(
                "SELECT * FROM user_resumes WHERE owner_email = ? AND id = ?",
                (owner_email, resume_id),
            ).fetchone()

    def set_primary_resume(self, owner_email: str, resume_id: str) -> None:
        with self.transaction() as connection:
            result = connection.execute(
                "SELECT 1 FROM user_resumes WHERE owner_email = ? AND id = ?", (owner_email, resume_id)
            ).fetchone()
            if result is None:
                raise LookupError("Resume not found.")
            connection.execute(
                "UPDATE user_resumes SET is_primary = 0 WHERE owner_email = ?", (owner_email,)
            )
            connection.execute(
                "UPDATE user_resumes SET is_primary = 1 WHERE owner_email = ? AND id = ?",
                (owner_email, resume_id),
            )

    def delete_resume(self, owner_email: str, resume_id: str) -> str | None:
        with self.transaction() as connection:
            row = connection.execute(
                "SELECT stored_filename FROM user_resumes WHERE owner_email = ? AND id = ?",
                (owner_email, resume_id),
            ).fetchone()
            if row is None:
                raise LookupError("Resume not found.")
            connection.execute(
                "DELETE FROM user_resumes WHERE owner_email = ? AND id = ?", (owner_email, resume_id)
            )
            return str(row["stored_filename"])

    def consume_oauth_state(self, state: str) -> bool:
        if not state:
            return False
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        now = utc_now()
        with self.transaction() as connection:
            result = connection.execute(
                "DELETE FROM oauth_states WHERE state_hash = ? AND expires_at > ?",
                (state_hash, now),
            )
            if result.rowcount == 1:
                return True
            connection.execute("DELETE FROM oauth_states WHERE state_hash = ?", (state_hash,))
            return False

    def save_account(self, email: str, encrypted_credentials: str) -> None:
        now = utc_now()
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO connected_accounts(
                    email, encrypted_credentials, is_connected, connected_at, updated_at
                )
                VALUES (?, ?, 1, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    encrypted_credentials = excluded.encrypted_credentials,
                    is_connected = 1,
                    updated_at = excluded.updated_at
                """,
                (email, encrypted_credentials, now, now),
            )

    def update_credentials(self, email: str, encrypted_credentials: str) -> None:
        with self.transaction() as connection:
            result = connection.execute(
                """
                UPDATE connected_accounts SET encrypted_credentials = ?, updated_at = ?
                WHERE email = ? AND is_connected = 1
                """,
                (encrypted_credentials, utc_now(), email),
            )
            if result.rowcount != 1:
                raise LookupError("The connected account no longer exists.")

    def get_account(self, email: str) -> DatabaseRow | None:
        with self.session() as connection:
            return connection.execute(
                """
                SELECT email, encrypted_credentials, connected_at
                FROM connected_accounts WHERE email = ? AND is_connected = 1
                """,
                (email,),
            ).fetchone()

    def list_accounts(self) -> list[DatabaseRow]:
        with self.session() as connection:
            return list(
                connection.execute(
                    """
                    SELECT email, connected_at FROM connected_accounts
                    WHERE is_connected = 1 ORDER BY email
                    """
                )
            )

    def account_is_connected(self, email: str) -> bool:
        with self.session() as connection:
            return connection.execute(
                "SELECT 1 FROM connected_accounts WHERE email = ? AND is_connected = 1",
                (email,),
            ).fetchone() is not None

    def disconnect_account(self, email: str) -> None:
        with self.transaction() as connection:
            result = connection.execute(
                """
                UPDATE connected_accounts
                SET encrypted_credentials = '', is_connected = 0, updated_at = ?
                WHERE email = ? AND is_connected = 1
                """,
                (utc_now(), email),
            )
            if result.rowcount != 1:
                raise LookupError("The connected account no longer exists.")

    def save_contacts(self, owner_email: str, emails: list[str]) -> None:
        with self.transaction() as connection:
            connection.executemany(
                """
                INSERT INTO contacts(owner_email, email, created_at) VALUES (?, ?, ?)
                ON CONFLICT DO NOTHING
                """,
                [(owner_email, email, utc_now()) for email in emails],
            )

    def list_contacts(self, owner_email: str) -> list[str]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT email FROM contacts WHERE owner_email = ? ORDER BY email", (owner_email,)
            )
            return [row["email"] for row in rows]

    def delete_contact(self, owner_email: str, email: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM contacts WHERE owner_email = ? AND email = ?", (owner_email, email))

    def delete_contacts(self, owner_email: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM contacts WHERE owner_email = ?", (owner_email,))

    def save_template(
        self,
        owner_email: str,
        name: str,
        subject: str,
        body: str,
        *,
        resume_id: str | None = None,
        resume_used: str = "",
        delay_seconds: float | None = None,
    ) -> str:
        import uuid

        template_id = str(uuid.uuid4())
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO templates(
                    id, owner_email, name, subject, body, resume_id, resume_used, delay_seconds, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    template_id, owner_email, name, subject, body, resume_id, resume_used,
                    delay_seconds, utc_now(),
                ),
            )
        return template_id

    def list_templates(self, owner_email: str) -> list[DatabaseRow]:
        with self.session() as connection:
            return list(
                connection.execute(
                    """
                    SELECT id, name, subject, body, resume_id, resume_used, delay_seconds
                    FROM templates WHERE owner_email = ? ORDER BY name
                    """,
                    (owner_email,),
                )
            )

    def get_campaign(self, owner_email: str, campaign_id: str) -> DatabaseRow | None:
        with self.session() as connection:
            return connection.execute(
                "SELECT * FROM campaigns WHERE id = ? AND owner_email = ?", (campaign_id, owner_email)
            ).fetchone()

    def list_campaigns(self, owner_email: str, limit: int | None = None) -> list[DatabaseRow]:
        with self.session() as connection:
            query = "SELECT * FROM campaigns WHERE owner_email = ? ORDER BY created_at DESC"
            if limit is not None:
                query += " LIMIT ?"
                return list(connection.execute(query, (owner_email, limit)))
            return list(connection.execute(query, (owner_email,)))

    def busy_campaigns(self, owner_email: str) -> list[DatabaseRow]:
        with self.session() as connection:
            return list(
                connection.execute(
                    """
                    SELECT c.id, c.name, c.status
                    FROM campaigns c
                    WHERE c.owner_email = ? AND (
                        c.status IN ('queued', 'processing', 'paused')
                        OR EXISTS (
                            SELECT 1 FROM campaign_recipients r
                            WHERE r.campaign_id = c.id AND r.status = 'sending'
                        )
                    )
                    """,
                    (owner_email,),
                )
            )

    def list_recipients(self, owner_email: str, campaign_id: str) -> list[DatabaseRow]:
        with self.session() as connection:
            return list(
                connection.execute(
                    """
                    SELECT r.* FROM campaign_recipients r
                    JOIN campaigns c ON c.id = r.campaign_id
                    WHERE c.id = ? AND c.owner_email = ? ORDER BY r.id
                    """,
                    (campaign_id, owner_email),
                )
            )

    def campaign_summary(self, owner_email: str, campaign_id: str) -> dict[str, int]:
        with self.session() as connection:
            row = connection.execute(
                """
                SELECT r.status, COUNT(*) AS count
                FROM campaign_recipients r
                JOIN campaigns c ON c.id = r.campaign_id
                WHERE c.id = ? AND c.owner_email = ?
                GROUP BY r.status
                """,
                (campaign_id, owner_email),
            )
            return {item["status"]: item["count"] for item in row}

    def delete_campaign(self, owner_email: str, campaign_id: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM campaigns WHERE id = ? AND owner_email = ?", (campaign_id, owner_email))

    def delete_all_user_data(self, owner_email: str) -> None:
        with self.transaction() as connection:
            for table in (
                "profile_education", "profile_experience", "profile_skills",
                "profile_projects", "profile_certifications", "profile_preferences",
                "user_resumes", "user_profiles",
            ):
                connection.execute(f"DELETE FROM {table} WHERE owner_email = ?", (owner_email,))
            connection.execute(
                """
                DELETE FROM application_follow_ups
                WHERE application_id IN (SELECT id FROM applications WHERE owner_email = ?)
                """,
                (owner_email,),
            )
            connection.execute(
                "DELETE FROM application_events WHERE application_id IN (SELECT id FROM applications WHERE owner_email = ?)",
                (owner_email,),
            )
            connection.execute("DELETE FROM applications WHERE owner_email = ?", (owner_email,))
            connection.execute("DELETE FROM campaigns WHERE owner_email = ?", (owner_email,))
            connection.execute("DELETE FROM contacts WHERE owner_email = ?", (owner_email,))
            connection.execute("DELETE FROM templates WHERE owner_email = ?", (owner_email,))

    def campaign_recipients_for_export(self, owner_email: str, campaign_id: str) -> list[dict[str, object]]:
        return [dict(row) for row in self.list_recipients(owner_email, campaign_id)]

    def application_histories(
        self,
        owner_email: str,
        normalized_emails: Iterable[str],
        connection: DatabaseConnection | None = None,
    ) -> dict[str, list[DatabaseRow]]:
        emails = tuple(dict.fromkeys(email.strip().lower() for email in normalized_emails if email.strip()))
        histories: dict[str, list[DatabaseRow]] = {email: [] for email in emails}
        if not emails:
            return histories

        context = connection or self.connect()
        owns_connection = connection is None
        try:
            for offset in range(0, len(emails), 200):
                batch = emails[offset : offset + 200]
                placeholders = ", ".join("?" for _ in batch)
                query = f"""
                    SELECT
                        a.id,
                        a.owner_email,
                        a.campaign_id,
                        a.recipient_id,
                        a.company_name,
                        a.job_position,
                        a.job_location,
                        a.recruiter_name,
                        a.recruiter_email,
                        a.application_date,
                        a.application_method,
                        a.email_subject,
                        a.resume_used,
                        a.job_link,
                        a.job_description,
                        a.resume_id,
                        a.cover_letter,
                        a.email_content,
                        a.personal_notes,
                        a.preparation_status,
                        a.status,
                        a.email_status,
                        a.created_at,
                        a.updated_at,
                        c.name AS campaign_name,
                        c.status AS campaign_status,
                        ar.status AS recipient_status,
                        LOWER(COALESCE(
                            NULLIF(a.recruiter_email, ''),
                            (SELECT MIN(rm.normalized_email)
                             FROM campaign_recipients rm WHERE rm.application_id = a.id)
                        )) AS matched_email
                    FROM applications a
                    LEFT JOIN campaigns c ON c.id = a.campaign_id
                    LEFT JOIN campaign_recipients ar ON ar.id = a.recipient_id
                    WHERE a.owner_email = ? AND (
                        LOWER(a.recruiter_email) IN ({placeholders}) OR EXISTS (
                            SELECT 1 FROM campaign_recipients r
                            WHERE r.application_id = a.id AND LOWER(r.normalized_email) IN ({placeholders})
                        )
                    )
                    UNION ALL
                    SELECT
                        'legacy-' || CAST(r.id AS TEXT) AS id,
                        c.owner_email,
                        c.id AS campaign_id,
                        r.id AS recipient_id,
                        '' AS company_name,
                        '' AS job_position,
                        '' AS job_location,
                        '' AS recruiter_name,
                        r.normalized_email AS recruiter_email,
                        substr(c.created_at, 1, 10) AS application_date,
                        'Email' AS application_method,
                        c.subject AS email_subject,
                        '' AS resume_used,
                        '' AS job_link,
                        '' AS job_description,
                        NULL AS resume_id,
                        '' AS cover_letter,
                        '' AS email_content,
                        '' AS personal_notes,
                        'Not started' AS preparation_status,
                        CASE WHEN r.status = 'sent' THEN 'Submitted' ELSE 'Draft' END AS status,
                        CASE
                            WHEN r.status = 'sent' THEN 'SUBMITTED'
                            WHEN r.status = 'unknown' THEN 'UNCERTAIN'
                            WHEN r.status = 'failed' THEN 'FAILED'
                            ELSE 'PENDING'
                        END AS email_status,
                        c.created_at,
                        c.created_at AS updated_at,
                        c.name AS campaign_name,
                        c.status AS campaign_status,
                        r.status AS recipient_status,
                        LOWER(r.normalized_email) AS matched_email
                    FROM campaign_recipients r
                    JOIN campaigns c ON c.id = r.campaign_id
                    WHERE c.owner_email = ? AND r.application_id IS NULL
                        AND LOWER(r.normalized_email) IN ({placeholders})
                    ORDER BY application_date DESC, created_at DESC
                """
                parameters = (owner_email, *batch, *batch, owner_email, *batch)
                for row in context.execute(query, parameters):
                    histories.setdefault(row["matched_email"], []).append(row)
            return histories
        finally:
            if owns_connection:
                context.close()

    def application_history(
        self,
        owner_email: str,
        normalized_email: str,
        connection: DatabaseConnection | None = None,
    ) -> list[DatabaseRow]:
        return self.application_histories(owner_email, [normalized_email], connection).get(
            normalized_email.strip().lower(), []
        )

    def create_application(
        self,
        owner_email: str,
        campaign_id: str | None,
        recipient_id: int | None,
        *,
        company_name: str = "",
        job_position: str = "",
        job_location: str = "",
        recruiter_name: str = "",
        recruiter_email: str = "",
        application_date: str | None = None,
        application_method: str = "Email",
        email_subject: str = "",
        resume_used: str = "",
        job_link: str = "",
        job_description: str = "",
        resume_id: str | None = None,
        cover_letter: str = "",
        email_content: str = "",
        personal_notes: str = "",
        preparation_status: str = "Not started",
        status: str = "Draft",
        email_status: str = "PENDING",
        connection: DatabaseConnection | None = None,
    ) -> str:
        application_id = str(uuid.uuid4())
        now = utc_now()
        date_value = application_date or now[:10]
        context = connection or self.connect()
        owns_connection = connection is None
        try:
            context.execute(
                """
                INSERT INTO applications(
                    id, owner_email, campaign_id, recipient_id, company_name, job_position,
                    job_location, recruiter_name, recruiter_email, application_date,
                    application_method, email_subject, resume_used, job_link, job_description,
                    resume_id, cover_letter, email_content, personal_notes, preparation_status,
                    status, email_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    application_id, owner_email, campaign_id, recipient_id, company_name, job_position,
                    job_location, recruiter_name, recruiter_email, date_value, application_method,
                    email_subject, resume_used, job_link, job_description, resume_id, cover_letter,
                    email_content, personal_notes, preparation_status, status, email_status, now, now,
                ),
            )
            context.execute(
                """
                INSERT INTO application_events(application_id, event_type, status, note, occurred_at)
                VALUES (?, 'created', ?, '', ?)
                """,
                (application_id, status, now),
            )
            if owns_connection:
                context.commit()
        finally:
            if owns_connection:
                context.close()
        return application_id

    def list_applications(self, owner_email: str, limit: int | None = None) -> list[DatabaseRow]:
        with self.session() as connection:
            query = "SELECT * FROM applications WHERE owner_email = ? ORDER BY application_date DESC, created_at DESC"
            params: tuple[object, ...] = (owner_email,)
            if limit is not None:
                query += " LIMIT ?"
                params += (limit,)
            return list(connection.execute(query, params))

    def get_application(self, owner_email: str, application_id: str) -> DatabaseRow | None:
        with self.session() as connection:
            return connection.execute(
                "SELECT * FROM applications WHERE owner_email = ? AND id = ?",
                (owner_email, application_id),
            ).fetchone()

    def find_application_by_opportunity(
        self,
        owner_email: str,
        *,
        company_name: str,
        job_position: str,
        job_link: str = "",
    ) -> DatabaseRow | None:
        company = company_name.strip()
        position = job_position.strip()
        link = job_link.strip()
        with self.session() as connection:
            if link:
                row = connection.execute(
                    """
                    SELECT * FROM applications
                    WHERE owner_email = ? AND LOWER(TRIM(job_link)) = LOWER(TRIM(?))
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (owner_email, link),
                ).fetchone()
                if row is not None:
                    return row
            if company and position:
                return connection.execute(
                    """
                    SELECT * FROM applications
                    WHERE owner_email = ?
                      AND LOWER(TRIM(company_name)) = LOWER(TRIM(?))
                      AND LOWER(TRIM(job_position)) = LOWER(TRIM(?))
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (owner_email, company, position),
                ).fetchone()
            return None

    def update_application_preparation(
        self,
        owner_email: str,
        application_id: str,
        *,
        job_description: str,
        resume_id: str | None,
        resume_used: str,
        cover_letter: str,
        email_subject: str,
        email_content: str,
        personal_notes: str = "",
        preparation_status: str = "Prepared",
        recruiter_name: str = "",
        recruiter_email: str = "",
        job_link: str = "",
    ) -> None:
        now = utc_now()
        with self.transaction() as connection:
            result = connection.execute(
                """
                UPDATE applications SET
                    job_description = ?,
                    resume_id = ?,
                    resume_used = ?,
                    cover_letter = ?,
                    email_subject = ?,
                    email_content = ?,
                    personal_notes = ?,
                    preparation_status = ?,
                    recruiter_name = CASE WHEN ? <> '' THEN ? ELSE recruiter_name END,
                    recruiter_email = CASE WHEN ? <> '' THEN ? ELSE recruiter_email END,
                    job_link = CASE WHEN ? <> '' THEN ? ELSE job_link END,
                    status = CASE WHEN status IN ('Draft', 'Interested', 'Saved') THEN 'Preparing' ELSE status END,
                    updated_at = ?
                WHERE owner_email = ? AND id = ?
                """,
                (
                    job_description, resume_id, resume_used, cover_letter, email_subject,
                    email_content, personal_notes, preparation_status,
                    recruiter_name, recruiter_name, recruiter_email, recruiter_email,
                    job_link, job_link, now, owner_email, application_id,
                ),
            )
            if result.rowcount != 1:
                raise LookupError("Application not found.")
            connection.execute(
                """
                INSERT INTO application_events(application_id, event_type, status, note, occurred_at)
                VALUES (?, 'preparation_saved', 'Preparing', '', ?)
                """,
                (application_id, now),
            )

    def application_events(self, owner_email: str, application_id: str) -> list[DatabaseRow]:
        with self.session() as connection:
            return list(
                connection.execute(
                    """
                    SELECT e.* FROM application_events e
                    JOIN applications a ON a.id = e.application_id
                    WHERE a.owner_email = ? AND a.id = ?
                    ORDER BY e.occurred_at, e.id
                    """,
                    (owner_email, application_id),
                )
            )

    def update_application_status(
        self, owner_email: str, application_id: str, status: str, note: str = ""
    ) -> None:
        now = utc_now()
        with self.transaction() as connection:
            result = connection.execute(
                """
                UPDATE applications SET status = ?, updated_at = ?
                WHERE owner_email = ? AND id = ?
                """,
                (status, now, owner_email, application_id),
            )
            if result.rowcount != 1:
                raise LookupError("Application not found.")
            connection.execute(
                """
                INSERT INTO application_events(application_id, event_type, status, note, occurred_at)
                VALUES (?, 'status_changed', ?, ?, ?)
                """,
                (application_id, status, note, now),
            )

    def update_application_email_status(
        self, owner_email: str, application_id: str, email_status: str, note: str = ""
    ) -> None:
        now = utc_now()
        with self.transaction() as connection:
            result = connection.execute(
                """
                UPDATE applications SET email_status = ?, updated_at = ?
                WHERE owner_email = ? AND id = ?
                """,
                (email_status, now, owner_email, application_id),
            )
            if result.rowcount != 1:
                raise LookupError("Application not found.")
            connection.execute(
                """
                INSERT INTO application_events(application_id, event_type, status, note, occurred_at)
                VALUES (?, 'email_status_changed', ?, ?, ?)
                """,
                (application_id, email_status, note, now),
            )

    def add_application_event(
        self, owner_email: str, application_id: str, event_type: str, status: str, note: str = ""
    ) -> None:
        now = utc_now()
        with self.transaction() as connection:
            if self.get_application(owner_email, application_id) is None:
                raise LookupError("Application not found.")
            connection.execute(
                """
                INSERT INTO application_events(application_id, event_type, status, note, occurred_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (application_id, event_type, status, note, now),
            )

    def list_follow_ups(self, owner_email: str, include_completed: bool = False) -> list[DatabaseRow]:
        with self.session() as connection:
            query = """
                SELECT f.*, a.company_name, a.job_position, a.recruiter_name, a.recruiter_email
                FROM application_follow_ups f
                JOIN applications a ON a.id = f.application_id
                WHERE a.owner_email = ?
            """
            params: list[object] = [owner_email]
            if not include_completed:
                query += " AND f.completed_at IS NULL"
            query += " ORDER BY f.due_at, f.id"
            return list(connection.execute(query, params))

    def add_follow_up(self, owner_email: str, application_id: str, due_at: str, note: str = "") -> int:
        now = utc_now()
        with self.transaction() as connection:
            if connection.execute(
                "SELECT 1 FROM applications WHERE id = ? AND owner_email = ?",
                (application_id, owner_email),
            ).fetchone() is None:
                raise LookupError("Application not found.")
            result = connection.execute(
                """
                INSERT INTO application_follow_ups(application_id, due_at, note, created_at)
                VALUES (?, ?, ?, ?)
                RETURNING id
                """,
                (application_id, due_at, note, now),
            )
            return int(result.fetchone()["id"])

    def complete_follow_up(self, owner_email: str, follow_up_id: int, response: str = "") -> None:
        with self.transaction() as connection:
            result = connection.execute(
                """
                UPDATE application_follow_ups SET completed_at = ?, response = ?
                WHERE id = ? AND completed_at IS NULL
                    AND application_id IN (SELECT id FROM applications WHERE owner_email = ?)
                """,
                (utc_now(), response, follow_up_id, owner_email),
            )
            if result.rowcount != 1:
                raise LookupError("Follow-up not found or already completed.")

    def block_previously_contacted(self, owner_email: str) -> bool:
        with self.session() as connection:
            row = connection.execute(
                "SELECT block_previously_contacted FROM workspace_settings WHERE owner_email = ?",
                (owner_email,),
            ).fetchone()
            return bool(row and row["block_previously_contacted"])

    def set_block_previously_contacted(self, owner_email: str, enabled: bool) -> None:
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO workspace_settings(owner_email, block_previously_contacted)
                VALUES (?, ?)
                ON CONFLICT(owner_email) DO UPDATE SET block_previously_contacted = excluded.block_previously_contacted
                """,
                (owner_email, int(enabled)),
            )
