# The Student Edit · First-Year Student Pulse · JAIN (Deemed-to-be University)

The "Moving Ahead" first-year survey: a landing page, a ten-section survey and an admin
portal, built with **FastAPI + MongoDB**. Its backend follows the Board of Studies portal:
bcrypt admin accounts, session sign-in, an audit log, Excel exports, autosave and a deploy
folder for a Linux server with nginx, systemd and certbot.

| Page | What it is |
|---|---|
| `/` | Landing page |
| `/survey` | The survey: ten sections, one question at a time on phones |
| `/admin/adminjainooa` | Admin portal (sign-in needed; change with `ADMIN_PATH`) |
| `/healthz` | `{"ok": true}` when the app can reach MongoDB |

## What is captured

**Every submission** (`responses` collection)

- the student's name and programme as separate, searchable fields
- every answer, with its question code (`B1.1`), full question text, type and group
- start time, submit time and total minutes, plus seconds spent in each section
- device (mobile / tablet / desktop), browser, time zone, language, screen size
- a keyed hash of the IP address, so repeat submissions can be spotted without storing the address
- the optional counsellor-contact request (C10), with follow-up status and note
- academic year and survey ID (from `.env`)

**Progress while students answer** (`drafts`): saved to the server a few seconds after each
change, on every section change and when the tab is closed. The admin portal shows who started
and where they stopped. Contact details are only sent with the final submission, never in drafts.
A survey sent twice (double tap, retry) is stored once.

**Admin side**: `users` (bcrypt hashes), `audit` (sign-ins, failed sign-ins, viewing a
response, exports, deletions, status changes, user changes), `questions` (every question code
and its text, so exports have one column per question in survey order).

Times are stored in UTC and shown in IST.

## Admin portal

- **Dashboard**: responses, today, started, finish rate, median minutes, new counsellor
  requests; responses per day; how many surveys reached each section; scale averages per
  block; top programmes; devices
- **Responses**: search by name or programme, filter by date, open any response in full,
  delete (admins only)
- **Question explorer**: counts and percentages for any question, mean for scales, and the
  written answers for open questions
- **Counsellor requests**: the students who left contact details, with status
  (new / contacted / closed) and a follow-up note
- **Unfinished**: surveys started but not submitted, with the furthest section
- **Exports**: Excel (sheets: Responses, Counsellor requests, Unfinished surveys, Questions)
  and CSV, both respecting the current search and dates
- **Users**: add admins or viewers, reset passwords (a temporary password is shown once and
  must be changed at first sign-in), remove users
- **Audit log** and **My account** (change password)

Sign-in locks for 15 minutes after 6 wrong passwords. Viewers can read and export; only admins
can delete responses and manage users.

## Run it on your computer

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

In `.env`: set `MONGO_URI` (or `mongomock://` to try it without MongoDB), a `SECRET_KEY`,
`ADMIN_PASSWORD`, and `SESSION_COOKIE_SECURE=false` (no HTTPS locally). Then:

```powershell
.venv\Scripts\python -m uvicorn app.main:app --port 8111
```

Open http://localhost:8111 and http://localhost:8111/admin/adminjainooa (user `admin`, the password from `.env`).

Tests (in-memory database): `.venv\Scripts\python -m pytest -q`

## Host it on Hostinger (VPS) behind Cloudflare

1. **Cloudflare DNS**: add an `A` record for your subdomain (for example `studentedit`) pointing to
   the VPS IP. SSL/TLS mode: **Full (strict)**.
2. **MongoDB**: use MongoDB Atlas (allow the VPS IP under Network Access) or MongoDB on the VPS.
3. **On the VPS** (SSH in from Hostinger's hPanel, as root):

   ```bash
   git clone https://github.com/ooa-jain/The-Student-Edit.git /var/www/the-student-edit
   cd /var/www/the-student-edit
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # copy this into SECRET_KEY
   nano .env        # MONGO_URI, SECRET_KEY, ADMIN_USERNAME=admin, ADMIN_PASSWORD
   DOMAIN=studentedit.yourdomain.com EMAIL=you@example.com bash deploy/deploy.sh
   ```

   `deploy.sh` installs what is missing (python3-venv, nginx, certbot), creates the venv, starts
   the `the-student-edit` service on 127.0.0.1:8111, sets up nginx with Cloudflare's real visitor
   IPs, and gets a Let's Encrypt certificate. If certbot fails, set the DNS record to "DNS only"
   (grey cloud) in Cloudflare, run the script again, then turn the orange cloud back on.
4. Open `https://your-domain/admin/adminjainooa`, sign in, and choose a new password.
5. Backups: `deploy/backup.sh` (mongodump, keeps 14 days); the cron line is inside the file.

**Update after a new push**: `cd /var/www/the-student-edit && bash deploy/deploy.sh`
Logs: `/var/log/the-student-edit/` and `journalctl -u the-student-edit`.

## API

| Method | Path | Who |
|---|---|---|
| POST | `/api/responses` | survey page |
| POST | `/api/drafts` | survey page (autosave) |
| GET | `/api/stats` | public: response count |
| POST | `/api/admin/login`, `/logout`, `/password` | admin |
| GET | `/api/admin/me`, `/dashboard`, `/responses`, `/responses/{id}`, `/questions`, `/questions/{code}`, `/support`, `/drafts`, `/users`, `/audit`, `/export.xlsx`, `/export.csv` | signed in |
| PATCH | `/api/admin/support/{id}` | signed in |
| DELETE | `/api/admin/responses/{id}`, `/users/{name}`; POST `/users`, `/users/{name}/reset` | admin role |

Changes from the admin portal must carry the `X-Requested-With: pulse-admin` header, which a
form on another site cannot send.

## Privacy

The survey holds names and, for some students, phone numbers or emails with a request for a
counsellor. Keep the site on HTTPS, keep `.env` private (`chmod 600`), give the admin portal
only to the people who need it, and review the Counsellor requests tab regularly.
