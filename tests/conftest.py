"""Test fixtures: every test gets a fresh temporary database."""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """A client backed by a throwaway SQLite file, never the working database."""
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    with TestClient(app) as c:
        yield c


def register(client, username: str, password: str = "pass1234"):
    """Register and log in a user through the real web form."""
    response = client.post(
        "/register",
        data={"username": username, "password": password},
        follow_redirects=False,
    )
    assert response.status_code == 303
    return response
