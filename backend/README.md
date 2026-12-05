# MTU Study Hub: backend

Python (FastAPI + SQLAlchemy) API for the Study Hub site. It replaces the browser `localStorage` in
`discussion.js` and the hard-coded lists in `data.js` / `resources.js`. Field names in the responses match
the ones the frontend already uses (`cat`, `title`, `body`, `author`, `time`, `helpful`, `eventDate`, `replies`,
`level`, `college`, `department`, `program`, `code`, `session`, `semester`, `url`).

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # then set ADMIN_KEY (see the file)

# load .env, then serve the API AND the website together on http://localhost:8000
# (this folder sits inside the website folder, so the site is one level up: "..")
export $(grep -v '^#' .env | xargs)
FRONTEND_DIR=.. uvicorn app.main:app --reload
```

Open http://localhost:8000 in your browser. That is the whole project running: the pages and the API on one address.

- Interactive docs: http://localhost:8000/docs
- Tests: `pytest`
- Tables are created and sample content is seeded on first start. Delete `studyhub.db` to reset.

## API

| Method & path | What it does |
|---|---|
| `GET /api/catalog` | levels, semesters, colleges > departments > programs (for the dropdowns) |
| `GET /api/past-questions` | approved papers. Filters: `level, college, department, program, q, limit, offset` |
| `POST /api/past-questions` | student upload (multipart form + `file`, PDF only). Saved as **pending** |
| `GET /api/past-questions/{id}/file` | the PDF (approved papers only) |
| `GET /api/discussion/categories` | categories with post counts |
| `GET /api/posts` | filters: `cat, q, sort=new\|helpful\|replies, limit, offset`. Includes replies |
| `POST /api/posts` | `{cat, title, body, author?, eventDate?}` |
| `GET /api/posts/{id}` | one post |
| `POST /api/posts/{id}/replies` | `{body, author?}` |
| `PUT / DELETE /api/posts/{id}/helpful` | mark / unmark helpful. Needs `X-Client-Id` header |
| `GET /api/resources/courses?college=` | online courses (`college` also returns the "All" ones) |
| `GET /api/resources/textbooks`, `/topics`, `/sites?topic=` | the other lists on courses.html and learn.html |

Admin (header `X-Admin-Key: <ADMIN_KEY>`): `GET /api/admin/past-questions?status=pending|approved|all`,
`POST /api/admin/past-questions` (add a paper by link), `POST /api/admin/past-questions/{id}/approve`,
`DELETE /api/admin/past-questions/{id}`, `DELETE /api/admin/posts/{id}`, `DELETE /api/admin/replies/{id}`.

List endpoints return `{items, total, limit, offset}`. Errors are `{"detail": ...}` with a proper status code
(422 bad input, 404, 413 file too big, 415 not a PDF, 429 rate limited).


### Student accounts

Accounts live on the server. Logging in sets an **HttpOnly** cookie (`hub_session`) that page JavaScript cannot read; the database stores only its SHA-256. Passwords are hashed with PBKDF2-SHA256 (390,000 rounds, random salt). Requests from another port (Live Server) work because CORS allows credentials for the origins in `CORS_ORIGINS`.

| Method & path | What it does |
|---|---|
| GET /api/auth/status | `{user}` or `{user: null}`. Always 200 |
| POST /api/auth/signup | `{email, matric, displayName, password}`. Email must end in `ALLOWED_EMAIL_DOMAINS`. Email, matric and display name are unique |
| POST /api/auth/login | `{identifier, password}`, identifier = email or matric. Same message for unknown user and wrong password; locked for `LOGIN_LOCK_SECONDS` after `MAX_FAILED_LOGINS` wrong tries |
| POST /api/auth/logout | ends this session |
| GET /api/me | your profile (401 if not logged in) |
| PUT /api/me/name | `{displayName}` |
| POST /api/me/password | `{current, new}`. Logs out your other devices |
| POST /api/me/delete | `{password}`. Deletes the account and saved items; posts stay |
| GET /api/me/saved?kind= | your saved items (`all`, `pq`, `course`, `book`, `site`, `post`) |
| PUT /api/me/saved | `{kind, id, title, subtitle?, url?}`. Saving twice keeps one |
| DELETE /api/me/saved?kind=&id= | remove one (id in the query because course/site ids are web addresses) |

Posting while logged in always uses your display name. Visitors who are not logged in can still post, but not under a name that belongs to a registered student. The write rate limit counts **per account** for logged-in students (campus Wi-Fi shares one IP) and per IP for everyone else.

## How the frontend is connected

The pages talk to this API through `api.js` (one small file every page loads first):

| Page | Script | Uses |
|---|---|---|
| discussion.html | discussion.js | `/api/discussion/categories`, `/api/posts`, replies, helpful |
| past-questions.html | past-questions.js | `/api/catalog`, `/api/past-questions` (list and upload) |
| courses.html, learn.html | resources.js | `/api/resources/*` |

- Served from this backend (`FRONTEND_DIR=..`, then open http://localhost:8000): nothing to configure.
- Pages opened on another localhost port (VS Code Live Server on :5500): `api.js` assumes the API is on port 8000 of the
  same machine. That origin is already in the default `CORS_ORIGINS`.
- Site hosted elsewhere (GitHub Pages, Netlify): set `API_URL` at the top of `api.js` to the API address and add the site's
  address to `CORS_ORIGINS`.
- Double-clicking the `.html` files does not work (browsers block it), and the page says so.

The lists that used to be in `data.js` and `resources.js` now live in `app/seed_data/*.json`. Edit those to change colleges,
departments, programs, courses or sites, then restart the server.
Keep using `textContent` (never `innerHTML`) for everything the API returns: the API stores text exactly as typed.

## Security notes

- **Uploads:** PDF only, checked by file content (`%PDF-`), not file name. Size-capped (`MAX_UPLOAD_MB`), stored
  under a random name, served with `nosniff` and a sandboxing CSP. Student uploads stay hidden until an admin approves them.
- **Links:** admin-added `url` values must be `http(s)://`. The frontend does `a.href = url`, so a `javascript:` link would otherwise run code.
- **Admin:** one shared key, compared in constant time; if `ADMIN_KEY` is empty, admin routes return 503 (no default key).
- **Abuse:** per-IP write rate limit (in memory, so per process: use a proxy/Redis limit if you run several workers).
  Behind a reverse proxy run `uvicorn --proxy-headers --forwarded-allow-ips=<proxy ip>` so the real client IP is seen.
  Also set a body-size limit at the proxy (e.g. nginx `client_max_body_size 12m`).
- **CORS:** only the origins in `CORS_ORIGINS` may call the API from a browser.
- **Static site:** `FRONTEND_DIR` only serves top-level pages, styles, scripts and images, never sub-folders or dotfiles,
  so `backend/.env`, the database and uploads cannot be downloaded even though `backend/` sits inside the site folder.

## Known limits (good next steps)

- Nobody checks yet that a student really owns the email they sign up with. Next step: send a confirmation email.
- "Helpful" is deduplicated by a random browser id, which is fine against casual double-clicking but not against a
  determined person. Next step: count Helpful per account.
- Login lockout and rate limits are kept in memory, so they reset when the server restarts and only work with one server process.
- Posts can only be removed by an admin. SQLite is fine for a student project; switch `DATABASE_URL` to Postgres for real traffic.
