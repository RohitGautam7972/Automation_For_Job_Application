from __future__ import annotations

import pytest

from database.db import Database


@pytest.fixture
def database(tmp_path):
    database = Database(tmp_path / "mailpilot.sqlite3")
    database.save_account("sender@example.com", "encrypted-placeholder")
    return database
