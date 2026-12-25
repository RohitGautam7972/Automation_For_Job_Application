from __future__ import annotations

from database.db import Database


def test_oauth_state_is_persisted_and_single_use(database):
    state = "random-oauth-state"

    database.save_oauth_state(state)

    assert database.has_pending_oauth_state(state)
    assert database.consume_oauth_state(state)
    assert not database.has_pending_oauth_state(state)
    assert not database.consume_oauth_state(state)


def test_oauth_state_only_stores_a_hash(database):
    state = "another-random-state"
    database.save_oauth_state(state)

    with database.session() as connection:
        row = connection.execute("SELECT state_hash FROM oauth_states").fetchone()

    assert row["state_hash"] != state
    assert not database.consume_oauth_state("incorrect-state")
    assert database.consume_oauth_state(state)


def test_oauth_state_expires(database):
    state = "expired-state"
    database.save_oauth_state(state, lifetime_seconds=-1)

    assert not database.has_pending_oauth_state(state)
    assert not database.consume_oauth_state(state)


def test_oauth_state_survives_database_reopen(tmp_path):
    path = tmp_path / "oauth.sqlite3"
    first_instance = Database(path)
    first_instance.save_oauth_state("state-across-session")

    restarted_database = Database(path)

    assert restarted_database.consume_oauth_state("state-across-session")
