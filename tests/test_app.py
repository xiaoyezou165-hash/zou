"""Automated tests for the task tracker (pytest >= 8 cases)."""

from fastapi.testclient import TestClient

from app import auth, db
from app.main import app
from .conftest import register


# --- authentication / accounts ------------------------------------------------


def test_register_and_login(client):
    register(client, "alice")
    assert client.get("/projects").status_code == 200
    assert client.post("/logout", follow_redirects=False).status_code == 303
    # after logout the page redirects to login
    assert client.get("/projects", follow_redirects=False).status_code == 303
    response = client.post(
        "/login",
        data={"username": "alice", "password": "pass1234"},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_duplicate_registration_is_rejected(client):
    register(client, "bob")
    client.post("/logout", follow_redirects=False)
    response = client.post(
        "/register",
        data={"username": "bob", "password": "pass1234"},
    )
    assert response.status_code == 200
    assert "already taken" in response.text


def test_password_is_stored_as_hash(client):
    register(client, "carol", password="s3cret-value")
    with db.connect() as conn:
        stored = conn.execute(
            "SELECT password_hash FROM users WHERE username = ?", ("carol",)
        ).fetchone()[0]
    assert "s3cret-value" not in stored
    assert auth.verify_password("s3cret-value", stored)
    assert not auth.verify_password("wrong", stored)


def test_demo_data_seeded_on_empty_db(client):
    # the seeded demo account owns sample projects/tasks
    assert client.post(
        "/login",
        data={"username": "demo", "password": "demo1234"},
        follow_redirects=False,
    ).status_code == 303
    response = client.get("/api/projects")
    assert response.status_code == 200
    assert len(response.json()) >= 1


# --- access control -----------------------------------------------------------


def test_anonymous_page_redirects_to_login(client):
    response = client.get("/projects", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_anonymous_api_returns_401(client):
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/tasks").status_code == 401


def test_another_users_record_is_inaccessible(client):
    register(client, "owner", password="pass1234")
    created = client.post(
        "/api/projects", json={"title": "Private", "description": "secret"}
    )
    assert created.status_code == 201
    project_id = created.json()["id"]

    # second independent client (own session) with a different account
    with TestClient(app) as other:
        register(other, "intruder", password="pass1234")
        assert other.get(f"/api/projects/{project_id}").status_code == 404
        assert other.post(
            "/api/tasks", json={"title": "Steal", "project_id": project_id}
        ).status_code == 404


# --- project CRUD and status codes -------------------------------------------


def test_create_get_update_delete_project(client):
    register(client, "dave")
    created = client.post(
        "/api/projects", json={"title": "First", "description": "desc"}
    )
    assert created.status_code == 201
    pid = created.json()["id"]
    assert created.json()["owner_id"] > 0

    assert client.get(f"/api/projects/{pid}").status_code == 200

    updated = client.put(f"/api/projects/{pid}", json={"title": "Renamed"})
    assert updated.status_code == 200
    assert updated.json()["title"] == "Renamed"

    deleted = client.delete(f"/api/projects/{pid}")
    assert deleted.status_code == 204
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_missing_record_returns_404(client):
    register(client, "erin")
    assert client.get("/api/projects/999999").status_code == 404
    assert client.get("/api/tasks/999999").status_code == 404


def test_invalid_payload_returns_422(client):
    register(client, "frank")
    # missing required field 'title'
    assert client.post("/api/projects", json={"description": "no title"}).status_code == 422
    assert client.post(
        "/api/tasks", json={"title": "x", "project_id": 123456}
    ).status_code == 404


# --- tasks and relations ------------------------------------------------------


def test_task_crud_with_filters(client):
    register(client, "grace")
    pid = client.post("/api/projects", json={"title": "Work"}).json()["id"]
    task = client.post(
        "/api/tasks",
        json={"title": "Task A", "status": "todo", "priority": 2, "project_id": pid},
    )
    assert task.status_code == 201
    tid = task.json()["id"]

    client.post(
        "/api/tasks",
        json={"title": "Task B", "status": "done", "project_id": pid},
    )
    assert len(client.get("/api/tasks").json()) == 2
    assert len(client.get("/api/tasks", params={"status": "done"}).json()) == 1
    assert len(client.get("/api/tasks", params={"project_id": pid}).json()) == 2

    patched = client.patch(f"/api/tasks/{tid}", json={"status": "done"})
    assert patched.status_code == 200
    assert patched.json()["status"] == "done"

    assert client.delete(f"/api/tasks/{tid}").status_code == 204
    assert client.get(f"/api/tasks/{tid}").status_code == 404


def test_deleting_project_removes_its_tasks(client):
    register(client, "heidi")
    pid = client.post("/api/projects", json={"title": "Parent"}).json()["id"]
    client.post("/api/tasks", json={"title": "Child", "project_id": pid})
    with db.connect() as conn:
        before = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE project_id = ?", (pid,)
        ).fetchone()[0]
    assert before == 1

    assert client.delete(f"/api/projects/{pid}").status_code == 204
    with db.connect() as conn:
        after = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE project_id = ?", (pid,)
        ).fetchone()[0]
    assert after == 0


def test_project_page_shows_status_counts_and_keeps_filter(client):
    """The detail page shows per-status totals; filtering still limits the table."""
    register(client, "iver")
    pid = client.post("/api/projects", json={"title": "Overview"}).json()["id"]
    for title, task_status in [
        ("Todo task", "todo"),
        ("Doing task", "in progress"),
        ("Done task", "done"),
        ("Done task two", "done"),
    ]:
        assert client.post(
            "/api/tasks",
            json={"title": title, "status": task_status, "project_id": pid},
        ).status_code == 201

    page = client.get(f"/projects/{pid}")
    assert page.status_code == 200
    assert "Status overview:" in page.text
    for label in ["todo: 1", "in progress: 1", "done: 2"]:
        assert label in page.text

    filtered = client.get(f"/projects/{pid}", params={"status_filter": "done"})
    assert filtered.status_code == 200
    assert "Done task two" in filtered.text
    assert "Todo task" not in filtered.text
    # Totals still describe the whole project, not just the filtered rows.
    assert "todo: 1" in filtered.text
    assert "done: 2" in filtered.text


# --- boundary cases ----------------------------------------------------------


def test_wrong_password_login_shows_error_and_no_session(client):
    """A bad password renders an error and must not create an authenticated session."""
    register(client, "login_fail_user")
    client.post("/logout", follow_redirects=False)
    response = client.post(
        "/login",
        data={"username": "login_fail_user", "password": "definitely-wrong"},
        follow_redirects=False,
    )
    assert response.status_code == 200
    assert "Wrong name or password" in response.text

    # Still anonymous: the protected page redirects and the API returns 401.
    page = client.get("/projects", follow_redirects=False)
    assert page.status_code == 303
    assert page.headers["location"] == "/login"
    assert client.get("/api/projects").status_code == 401


def test_create_task_with_invalid_status_returns_422(client):
    """An unknown status is rejected by the API and nothing is persisted."""
    register(client, "status_user")
    pid = client.post("/api/projects", json={"title": "Status checks"}).json()["id"]
    response = client.post(
        "/api/tasks",
        json={"title": "Bad status", "status": "not-a-status", "project_id": pid},
    )
    assert response.status_code == 422
    assert client.get("/api/tasks").json() == []


def test_another_user_cannot_read_or_delete_task(client):
    """Task ownership is enforced: another account gets 404 on read and delete."""
    register(client, "task_owner")
    pid = client.post("/api/projects", json={"title": "Owned"}).json()["id"]
    tid = client.post(
        "/api/tasks", json={"title": "Private task", "project_id": pid}
    ).json()["id"]

    with TestClient(app) as other:
        register(other, "task_intruder")
        assert other.get(f"/api/tasks/{tid}").status_code == 404
        assert other.delete(f"/api/tasks/{tid}").status_code == 404
        assert other.get(f"/api/projects/{pid}").status_code == 404

    # The owner can still see the task, so the intruder did not delete it.
    owner_view = client.get(f"/api/tasks/{tid}")
    assert owner_view.status_code == 200
    assert owner_view.json()["title"] == "Private task"
