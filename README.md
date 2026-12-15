# Course "Python in Industrial Environment"
## Lab #4

**Author:** Xiaoye Zou
**Instructor:** Kiryl Atrokhau
**Topic:** Task tracker
**Level:** excellent

**Application:** https://py4-xiaoye.onrender.com
**Repository:** https://github.com/xiaoyezou165-hash/zou

## What is implemented

- Users can register, log in and log out; passwords are stored only as salted PBKDF2 hashes
- Each user sees and edits only their own projects and tasks
- Projects (title, description) with related tasks (title, status, deadline, priority)
- One-to-many relation: deleting a project removes all of its tasks (no orphans)
- Web pages built with Jinja2 templates: project list, single project, task list, filters
- Adding, editing and deleting projects and tasks from the pages
- JSON API under `/api` with GET / POST / PUT / PATCH / DELETE and status codes 200 / 201 / 204 / 404 / 422
- API documentation at `/docs`; API uses the same session cookie as the website (401 without login)
- SQLite storage that survives restarts; tables and demo data are created automatically at startup
- Automated tests (pytest >= 8) using a temporary database; run with `pytest`

## Running on your computer

```bash
# 1. Create and activate a virtual environment
python -m venv venv
source venv/bin/activate        # Linux / macOS
venv\Scripts\activate           # Windows

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set environment variables (optional, see .env.example)
cp .env.example .env            # then edit SECRET_KEY

# 4. Start the application
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 in a browser. API docs are at http://127.0.0.1:8000/docs.

## Deployment

- **Hosting:** Render (render.com), free Web Service plan, no card required
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Environment variables:** set `SECRET_KEY` in the Render dashboard; `DATABASE_PATH` is optional
- **Limitations:** on the free plan the service sleeps after ~15 minutes of inactivity (first request after sleep takes about a minute) and the SQLite file is reset on restart. This is expected: tables and demo data are recreated automatically at startup. Do not use real passwords on the published service.
