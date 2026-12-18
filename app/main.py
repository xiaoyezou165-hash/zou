"""FastAPI application: web pages (Jinja2) and JSON API."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import auth, db
from .models import (
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    TaskCreate,
    TaskOut,
    TaskUpdate,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Task Tracker", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=auth.secret_key())

BASE_DIR = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------


class LoginRequired(Exception):
    """Raised by page dependencies to redirect anonymous users to /login."""


@app.exception_handler(LoginRequired)
async def login_required_handler(request: Request, exc: LoginRequired):
    return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)


def current_user(request: Request, conn=Depends(db.get_db)):
    """Return the logged-in user row or None."""
    user_id = request.session.get("user_id")
    if user_id is None:
        return None
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def web_user(request: Request, conn=Depends(db.get_db)):
    """Dependency for pages: redirect to login when anonymous."""
    user = current_user(request, conn)
    if user is None:
        raise LoginRequired()
    return user


def api_user(request: Request, conn=Depends(db.get_db)):
    """Dependency for the API: 401 when anonymous."""
    user = current_user(request, conn)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def get_project_or_404(conn, project_id: int, owner_id: int):
    row = conn.execute(
        "SELECT * FROM projects WHERE id = ? AND owner_id = ?", (project_id, owner_id)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return row


def get_task_or_404(conn, task_id: int, owner_id: int):
    row = conn.execute(
        "SELECT * FROM tasks WHERE id = ? AND owner_id = ?", (task_id, owner_id)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return row


def task_form_error(title: str, task_status: str) -> Optional[str]:
    """Return a validation error code for an invalid task form, else None."""
    if not title.strip():
        return "empty_title"
    if task_status not in db.STATUSES:
        return "invalid_status"
    return None


def render(request: Request, name: str, context: dict | None = None, user=None):
    ctx = {"request": request, "user": user}
    if context:
        ctx.update(context)
    return templates.TemplateResponse(request=request, name=name, context=ctx)


# ---------------------------------------------------------------------------
# Web routes
# ---------------------------------------------------------------------------


@app.get("/")
def index(request: Request, conn=Depends(db.get_db)):
    user = current_user(request, conn)
    target = "/projects" if user is not None else "/login"
    return RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)


@app.get("/register")
def register_form(request: Request):
    return render(request, "register.html", {"error": None})


@app.post("/register")
def register(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    conn=Depends(db.get_db),
):
    username = username.strip()
    if not username or not password:
        return render(request, "register.html", {"error": "Fill in all fields"})
    exists = conn.execute(
        "SELECT 1 FROM users WHERE username = ?", (username,)
    ).fetchone()
    if exists:
        return render(request, "register.html", {"error": "Username is already taken"})
    cur = conn.execute(
        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
        (username, auth.hash_password(password)),
    )
    conn.commit()
    request.session["user_id"] = cur.lastrowid
    return RedirectResponse("/projects", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/login")
def login_form(request: Request):
    return render(request, "login.html", {"error": None})


@app.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    conn=Depends(db.get_db),
):
    row = conn.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row is None or not auth.verify_password(password, row["password_hash"]):
        return render(request, "login.html", {"error": "Wrong name or password"})
    request.session["user_id"] = row["id"]
    return RedirectResponse("/projects", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/projects")
def projects_page(
    request: Request,
    q: Optional[str] = Query(None),
    conn=Depends(db.get_db),
    user=Depends(web_user),
):
    params = [user["id"]]
    sql = "SELECT * FROM projects WHERE owner_id = ?"
    if q:
        sql += " AND (title LIKE ? OR description LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    sql += " ORDER BY id DESC"
    rows = conn.execute(sql, params).fetchall()
    return render(request, "projects.html", {"projects": rows, "q": q or ""}, user)


@app.get("/projects/new")
def new_project_form(request: Request, user=Depends(web_user)):
    return render(request, "project_form.html", {"project": None}, user)


@app.post("/projects/new")
def create_project_web(
    request: Request,
    title: str = Form(...),
    description: str = Form(""),
    conn=Depends(db.get_db),
    user=Depends(web_user),
):
    conn.execute(
        "INSERT INTO projects (title, description, owner_id) VALUES (?, ?, ?)",
        (title, description, user["id"]),
    )
    conn.commit()
    return RedirectResponse("/projects", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/projects/{project_id}")
def project_detail(
    request: Request,
    project_id: int,
    status_filter: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    conn=Depends(db.get_db),
    user=Depends(web_user),
):
    project = get_project_or_404(conn, project_id, user["id"])
    params = [project_id, user["id"]]
    sql = "SELECT * FROM tasks WHERE project_id = ? AND owner_id = ?"
    if status_filter:
        sql += " AND status = ?"
        params.append(status_filter)
    sql += " ORDER BY id DESC"
    tasks = conn.execute(sql, params).fetchall()

    # Counts cover every task in the project, independent of the active filter,
    # so the overview stays stable while the table below is filtered.
    status_counts = {s: 0 for s in db.STATUSES}
    for row in conn.execute(
        """SELECT status, COUNT(*) AS n FROM tasks
           WHERE project_id = ? AND owner_id = ? GROUP BY status""",
        (project_id, user["id"]),
    ):
        if row["status"] in status_counts:
            status_counts[row["status"]] = row["n"]

    return render(
        request,
        "project_detail.html",
        {"project": project, "tasks": tasks, "statuses": db.STATUSES,
         "status_counts": status_counts,
         "status_filter": status_filter or "", "error": error},
        user,
    )


@app.post("/projects/{project_id}/tasks/new")
def create_task_web(
    project_id: int,
    title: str = Form(""),
    description: str = Form(""),
    task_status: str = Form("todo", alias="status"),
    deadline: Optional[str] = Form(None),
    priority: int = Form(1),
    conn=Depends(db.get_db),
    user=Depends(web_user),
):
    get_project_or_404(conn, project_id, user["id"])
    error = task_form_error(title, task_status)
    if error:
        return RedirectResponse(
            f"/projects/{project_id}?error={error}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    conn.execute(
        """INSERT INTO tasks (project_id, owner_id, title, description,
                              status, deadline, priority)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (project_id, user["id"], title.strip(), description, task_status, deadline or None, priority),
    )
    conn.commit()
    return RedirectResponse(f"/projects/{project_id}", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/projects/{project_id}/edit")
def edit_project_web(
    project_id: int,
    title: str = Form(...),
    description: str = Form(""),
    conn=Depends(db.get_db),
    user=Depends(web_user),
):
    get_project_or_404(conn, project_id, user["id"])
    conn.execute(
        "UPDATE projects SET title = ?, description = ? WHERE id = ?",
        (title, description, project_id),
    )
    conn.commit()
    return RedirectResponse("/projects", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/projects/{project_id}/delete")
def delete_project_web(
    project_id: int,
    conn=Depends(db.get_db),
    user=Depends(web_user),
):
    get_project_or_404(conn, project_id, user["id"])
    conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    conn.commit()
    return RedirectResponse("/projects", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/tasks/{task_id}/edit")
def edit_task_web(
    task_id: int,
    title: str = Form(""),
    description: str = Form(""),
    task_status: str = Form("todo", alias="status"),
    deadline: Optional[str] = Form(None),
    priority: int = Form(1),
    conn=Depends(db.get_db),
    user=Depends(web_user),
):
    task = get_task_or_404(conn, task_id, user["id"])
    error = task_form_error(title, task_status)
    if error:
        return RedirectResponse(
            f"/projects/{task['project_id']}?error={error}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    conn.execute(
        """UPDATE tasks SET title = ?, description = ?, status = ?,
                            deadline = ?, priority = ? WHERE id = ?""",
        (title.strip(), description, task_status, deadline or None, priority, task["id"]),
    )
    conn.commit()
    return RedirectResponse(f"/projects/{task['project_id']}", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/tasks/{task_id}/delete")
def delete_task_web(
    task_id: int,
    conn=Depends(db.get_db),
    user=Depends(web_user),
):
    task = get_task_or_404(conn, task_id, user["id"])
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    return RedirectResponse(f"/projects/{task['project_id']}", status_code=status.HTTP_303_SEE_OTHER)


# ---------------------------------------------------------------------------
# JSON API  (session-authenticated; 401 when anonymous)
# ---------------------------------------------------------------------------


@app.get("/api/projects", response_model=list[ProjectOut])
def api_list_projects(conn=Depends(db.get_db), user=Depends(api_user)):
    rows = conn.execute(
        "SELECT * FROM projects WHERE owner_id = ? ORDER BY id DESC", (user["id"],)
    ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/projects", response_model=ProjectOut, status_code=201)
def api_create_project(payload: ProjectCreate, conn=Depends(db.get_db), user=Depends(api_user)):
    cur = conn.execute(
        "INSERT INTO projects (title, description, owner_id) VALUES (?, ?, ?)",
        (payload.title, payload.description, user["id"]),
    )
    conn.commit()
    return dict(get_project_or_404(conn, cur.lastrowid, user["id"]))


@app.get("/api/projects/{project_id}", response_model=ProjectOut)
def api_get_project(project_id: int, conn=Depends(db.get_db), user=Depends(api_user)):
    return dict(get_project_or_404(conn, project_id, user["id"]))


@app.put("/api/projects/{project_id}", response_model=ProjectOut)
def api_update_project(project_id: int, payload: ProjectUpdate, conn=Depends(db.get_db), user=Depends(api_user)):
    project = get_project_or_404(conn, project_id, user["id"])
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=422, detail="No fields to update")
    fields = ", ".join(f"{key} = ?" for key in data)
    conn.execute(f"UPDATE projects SET {fields} WHERE id = ?", (*data.values(), project["id"]))
    conn.commit()
    return dict(get_project_or_404(conn, project_id, user["id"]))


@app.delete("/api/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_project(project_id: int, conn=Depends(db.get_db), user=Depends(api_user)):
    get_project_or_404(conn, project_id, user["id"])
    conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    conn.commit()
    return None


@app.get("/api/tasks", response_model=list[TaskOut])
def api_list_tasks(
    project_id: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    conn=Depends(db.get_db),
    user=Depends(api_user),
):
    params = [user["id"]]
    sql = "SELECT * FROM tasks WHERE owner_id = ?"
    if project_id is not None:
        sql += " AND project_id = ?"
        params.append(project_id)
    if status_filter is not None:
        sql += " AND status = ?"
        params.append(status_filter)
    sql += " ORDER BY id DESC"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


@app.post("/api/tasks", response_model=TaskOut, status_code=201)
def api_create_task(payload: TaskCreate, conn=Depends(db.get_db), user=Depends(api_user)):
    get_project_or_404(conn, payload.project_id, user["id"])
    if payload.status not in db.STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status")
    cur = conn.execute(
        """INSERT INTO tasks (project_id, owner_id, title, description,
                              status, deadline, priority)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (payload.project_id, user["id"], payload.title, payload.description,
         payload.status, payload.deadline.isoformat() if payload.deadline else None,
         payload.priority),
    )
    conn.commit()
    return dict(get_task_or_404(conn, cur.lastrowid, user["id"]))


@app.get("/api/tasks/{task_id}", response_model=TaskOut)
def api_get_task(task_id: int, conn=Depends(db.get_db), user=Depends(api_user)):
    return dict(get_task_or_404(conn, task_id, user["id"]))


@app.put("/api/tasks/{task_id}", response_model=TaskOut)
@app.patch("/api/tasks/{task_id}", response_model=TaskOut)
def api_update_task(task_id: int, payload: TaskUpdate, conn=Depends(db.get_db), user=Depends(api_user)):
    get_task_or_404(conn, task_id, user["id"])
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=422, detail="No fields to update")
    if "status" in data and data["status"] not in db.STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status")
    if "deadline" in data and data["deadline"] is not None:
        data["deadline"] = data["deadline"].isoformat()
    fields = ", ".join(f"{key} = ?" for key in data)
    conn.execute(f"UPDATE tasks SET {fields} WHERE id = ?", (*data.values(), task_id))
    conn.commit()
    return dict(get_task_or_404(conn, task_id, user["id"]))


@app.delete("/api/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_task(task_id: int, conn=Depends(db.get_db), user=Depends(api_user)):
    get_task_or_404(conn, task_id, user["id"])
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    return None
