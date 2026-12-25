import pytest
from psycopg.conninfo import conninfo_to_dict

from database.db import Database, DatabaseConnection


def test_postgres_placeholder_conversion_skips_quoted_question_marks():
    connection = DatabaseConnection(None, postgres=True)

    query = connection._postgres_placeholders(
        "SELECT * FROM sample WHERE owner = ? AND note = 'keep ? literal' "
        "AND email = ? AND error_message LIKE 'Invalid%'"
    )

    assert query == (
        "SELECT * FROM sample WHERE owner = %s AND note = 'keep ? literal' "
        "AND email = %s AND error_message LIKE 'Invalid%%'"
    )


def test_postgres_urls_require_encrypted_connections():
    dsn = Database._secure_postgres_url("postgresql+psycopg://db.example/mailpilot")
    assert conninfo_to_dict(dsn)["sslmode"] == "require"
    local_dsn = Database._secure_postgres_url("postgresql://localhost/mailpilot")
    assert conninfo_to_dict(local_dsn)["sslmode"] == "disable"
    assert "sslmode=verify-full" in Database._secure_postgres_url(
        "postgresql://db.example/mailpilot?sslmode=verify-full"
    )
    with pytest.raises(ValueError, match="must use SSL"):
        Database._secure_postgres_url("postgresql://db.example/mailpilot?sslmode=disable")
