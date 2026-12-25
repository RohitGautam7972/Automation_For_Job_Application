from __future__ import annotations

import sqlite3
import sys
import argparse
import os
from pathlib import Path

from config.settings import Settings
from database.db import Database


_TABLES = (
    "connected_accounts",
    "oauth_states",
    "contacts",
    "campaigns",
    "campaign_recipients",
    "sending_logs",
    "templates",
    "applications",
    "application_events",
    "application_follow_ups",
    "workspace_settings",
    "user_profiles",
    "profile_education",
    "profile_experience",
    "profile_skills",
    "profile_projects",
    "profile_certifications",
    "profile_preferences",
    "user_resumes",
)
_SEQUENCE_TABLES = (
    "campaign_recipients",
    "sending_logs",
    "application_events",
    "application_follow_ups",
)


def migrate_sqlite_to_postgres(source_path: Path, target_url: str) -> dict[str, int]:
    if not source_path.is_file():
        raise FileNotFoundError(f"SQLite source database does not exist: {source_path}")
    if not target_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        raise ValueError("MAILPILOT_DATABASE_URL must be a PostgreSQL connection URL.")

    source = Database(source_path)
    target = Database(target_url)
    with target.session() as connection:
        populated = []
        for table in _TABLES:
            count = connection.execute(f'SELECT COUNT(*) AS count FROM "{table}"').fetchone()["count"]
            if count:
                populated.append(table)
        if populated:
            raise ValueError(
                "The PostgreSQL target is not empty. Migration stopped without changing its records."
            )

    counts: dict[str, int] = {}
    with source.session() as source_connection, target.transaction() as target_connection:
        source_connection.execute("BEGIN")
        for table in _TABLES:
            cursor = source_connection.execute(f'SELECT * FROM "{table}"')
            columns = [description[0] for description in cursor.description]
            quoted_columns = ", ".join(f'"{column}"' for column in columns)
            placeholders = ", ".join("?" for _ in columns)
            target_connection.executemany(
                f'INSERT INTO "{table}" ({quoted_columns}) VALUES ({placeholders})',
                (tuple(row) for row in cursor),
            )
            counts[table] = source_connection.execute(
                f'SELECT COUNT(*) AS count FROM "{table}"'
            ).fetchone()["count"]

        for table in _SEQUENCE_TABLES:
            target_connection.execute(
                f"""
                SELECT setval(
                    pg_get_serial_sequence(?, 'id'),
                    COALESCE(MAX(id), 1),
                    COUNT(*) > 0
                )
                FROM "{table}"
                """,
                (table,),
            )

        for table, expected_count in counts.items():
            actual_count = target_connection.execute(
                f'SELECT COUNT(*) AS count FROM "{table}"'
            ).fetchone()["count"]
            if actual_count != expected_count:
                raise RuntimeError(f"Record-count verification failed for table {table}.")

    return counts


def provision_postgres_schema(target_url: str) -> None:
    if not target_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        raise ValueError("MAILPILOT_DATABASE_URL must be a PostgreSQL connection URL.")

    # Constructing Database with initialize=True is the explicit, schema-owner operation.
    # Runtime connections intentionally use initialize=False and a least-privilege role.
    Database(target_url)


def _post_migration_verification(target_url: str) -> dict[str, int]:
    target = Database(target_url, initialize=False)
    counts: dict[str, int] = {}
    with target.session() as connection:
        for table in _TABLES:
            count = connection.execute(
                f'SELECT COUNT(*) AS count FROM "{table}"'
            ).fetchone()["count"]
            counts[table] = int(count)
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Provision or migrate the MailPilot database."
    )
    parser.add_argument(
        "--provision",
        action="store_true",
        help="Create or safely update PostgreSQL tables using a schema-owner database URL.",
    )
    args = parser.parse_args()
    settings = Settings.from_env()
    if not settings.database_url:
        print("Set MAILPILOT_DATABASE_URL to the PostgreSQL target before migrating.", file=sys.stderr)
        return 2
    try:
        import psycopg
    except ImportError:
        print("PostgreSQL support requires psycopg. Install the project requirements.", file=sys.stderr)
        return 2
    if args.provision:
        schema_url = os.getenv("MAILPILOT_SCHEMA_DATABASE_URL", "").strip() or settings.database_url
        try:
            provision_postgres_schema(schema_url)
            counts = _post_migration_verification(schema_url)
        except psycopg.errors.InsufficientPrivilege:
            print(
                "PostgreSQL schema provisioning was denied. Set MAILPILOT_SCHEMA_DATABASE_URL "
                "to a database-owner URL and retry.",
                file=sys.stderr,
            )
            return 1
        except psycopg.Error as error:
            print(
                "PostgreSQL schema provisioning failed "
                f"(SQLSTATE {error.sqlstate or 'unknown'}). Check connectivity and schema permissions.",
                file=sys.stderr,
            )
            return 1
        except (OSError, RuntimeError, ValueError) as error:
            print(f"PostgreSQL schema provisioning failed: {error}", file=sys.stderr)
            return 1
        print("PostgreSQL MailPilot schema is ready.")
        for table in _TABLES:
            print(f"  {table}: {counts[table]} rows")
        return 0
    try:
        counts = migrate_sqlite_to_postgres(settings.database_path, settings.database_url)
    except psycopg.Error:
        print(
            "PostgreSQL migration failed. Verify target connectivity, permissions, and that the target is empty.",
            file=sys.stderr,
        )
        return 1
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        print(f"Migration failed: {error}", file=sys.stderr)
        return 1
    print("SQLite records migrated and verified:")
    for table, count in counts.items():
        print(f"  {table}: {count}")
    print("Keep the SQLite source unchanged until the PostgreSQL deployment is verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
