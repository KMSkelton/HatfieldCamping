# Fern Tangle Fold: campground reservations

A small, production-deployed web app for reserving numbered tent sites at a private campground that opens a few weekends each summer. Guests need no account. They pick dates, tap a site on an illustrated map, and confirm with a 6-digit code sent to their email. The owner runs availability from a private calendar.

**Live:** https://camp.kmskelton.com

**Stack:** Python 3.13, FastAPI, Jinja2 + HTMX, PostgreSQL 17 (Docker), psycopg 3, Gunicorn/Uvicorn, Caddy, systemd, Resend (email), uv.

<!-- Add screenshots here once you have them, for example:
![Date picker and site map](docs/screenshots/map.png)
![Owner calendar](docs/screenshots/admin.png)
-->

---

## The problem

The owner wanted to share a property with friends the way a state park does: numbered sites, a calendar of dates that can be booked, and no scrambling in a group chat where messages get missed. The constraints that shaped every decision:

| Constraint | What it meant |
|---|---|
| Free to use | No payments, so no PCI scope, no payment provider, and a much smaller attack surface |
| Friends shouldn't have to log in | No accounts, passwords, or sign-up flow |
| Strangers and bots must not be able to take sites | Something has to prove a real inbox is behind each reservation |
| Owner controls which dates are open | A private admin calendar, not a code change per season |
| Looks like a state-park reservation system | Pick dates, see a map, tap a numbered site |
| Runs on infrastructure already paid for | Reuse an existing Hetzner server and its Postgres, with no new platform |

## How it works

**Guest flow**
1. Tap a first and last night on the calendar (up to 4 nights).
2. The map shows which sites are free for **every** night of that range. Taken sites can't be tapped.
3. Tap a free site, then enter name, email, and party size.
4. A 6-digit code is emailed. Entering it confirms the reservation. The site is held for 10 minutes while the guest finds the email.
5. The confirmation email includes the site, dates and number of campers, driving directions, and a one-click cancel link.

**Owner flow** (`/admin`)
- Log in with an emailed one-time code. Only one address is accepted.
- Tap days to open or close nights, or open every Friday and Saturday in a month in one click.
- See and cancel reservations, and open or close individual sites. The RV pad starts closed because parking isn't confirmed.

---

## Key decisions and why

| Decision | Why | What I considered instead |
|---|---|---|
| **Email one-time code instead of accounts or a CAPTCHA** | A real inbox is a cheap, strong proof of a human. Friends type six digits, with no password to forget. | CAPTCHAs add friction and fail on privacy-focused browsers. Accounts mean password resets and storing credentials, which is far more than a few weekends need. |
| **Pick dates first, then see the free sites** | The first design was site first, then dates, which can send a guest down a path where their chosen site has no matching nights. Date-first makes that dead end impossible. | Site-first with per-site calendars |
| **Double-booking prevented by the database, not application code** | `UNIQUE (site_id, night)` means two simultaneous requests for the same night cannot both succeed, however the app code races. | A check-then-insert in Python, which has a race window |
| **Reservations are stored per night** | A "weekend" is just a few nights, and one row per site-night makes the uniqueness rule trivial and availability queries simple. It also handles one-night and four-night stays with no special cases. | A start/end date range per reservation, which needs overlap logic |
| **Unconfirmed holds expire after 10 minutes** | A pending reservation blocks its nights so two people can't race, but a guest who abandons the flow doesn't lock a site forever. | Holding until manually cleared |
| **Server-rendered HTML with HTMX, not a single-page app** | The UI is a handful of interactive fragments (calendar, map, form). HTMX gives partial page updates with no build step, no JSON API, and no client-side state to keep in sync. | React or Vue with a separate API, which would be much more machinery for the same result |
| **Plain SQL through psycopg, no ORM** | Six tables, a few queries, and the interesting logic lives in constraints. Raw SQL keeps the behaviour visible. | SQLAlchemy |
| **Rate limits stored in Postgres, not in memory** | Gunicorn runs two worker processes, so in-memory counters would each see half the traffic. A shared table gives one correct count. | An in-process dictionary, or adding Redis |
| **One server, one database server, separate database per app** | Hetzner already hosts another project. The campground gets its own database and its own database user, so a bug in one app can't reach the other's data. | A new server or managed database for a few weekends of traffic |
| **Caddy as the reverse proxy** | Automatic HTTPS certificates and a three-line config per site. | Nginx with a separate certificate tool |
| **Secrets only in a git-ignored `.env`, loaded by systemd** | The same pattern as the owner's other deployed project. No credentials in the repository or the image. | Committing config, or a secrets service for a single server |
| **The owner's address is shown only in the confirmation email** | The property's location isn't published on a public page. It goes to someone who has proven they own the inbox. | Putting the address on the site |

---

## Architecture

```
 Guest / owner browser
          │  HTTPS
          ▼
 ┌────────────────────┐
 │ Caddy              │  automatic TLS, reverse proxy
 └─────────┬──────────┘
           │  127.0.0.1:8002
           ▼
 ┌────────────────────┐        ┌───────────────────────┐
 │ Gunicorn (2 workers│ SQL    │ PostgreSQL 17         │
 │ + Uvicorn)         ├───────►│ (Docker, own database │
 │ FastAPI + Jinja2   │        │  and own DB user)     │
 │ + HTMX fragments   │        └───────────────────────┘
 └─────────┬──────────┘
           │  HTTPS API
           ▼
 ┌────────────────────┐
 │ Resend             │  code and confirmation emails
 └────────────────────┘
```

systemd keeps the app running and restarts it on failure. The app only listens on localhost, and Postgres is only reachable from the server itself.

## Data model

| Table | Purpose |
|---|---|
| `sites` | The numbered sites and the RV pad: label, type, map position as a percentage of the image, capacity, open/closed |
| `open_nights` | Nights the owner has opened for booking |
| `reservations` | One row per booking: guest, email, party size, status (`pending`, `confirmed`, `cancelled`), hashed code, expiry, attempt count |
| `reservation_nights` | One row per site per night, with `UNIQUE (site_id, night)`, which is the double-booking guarantee |
| `admin_codes` | The owner's login code (hashed, with expiry and attempt count) |
| `rate_events` | Timestamped events used for rate limiting |

Map pins are stored as percentages of the map image, so they stay on the right tent at any screen size and can be adjusted with a one-line SQL update.

A "night" is the date you sleep over. A Friday-and-Saturday weekend is two nights, and the UI and emails show arrival and departure dates ("Fri Jul 9 to Sun Jul 11") so guests aren't left doing that arithmetic.

---

## Security and abuse prevention

The main risk is automated reservations that tie up sites. The defenses are layered, so no single one has to be perfect:

| Layer | Detail |
|---|---|
| Email proof | Every reservation needs a code delivered to the address given. Codes are 6 digits from `secrets.randbelow`, valid 10 minutes |
| Codes stored hashed | HMAC-SHA256 keyed with the app secret and the reservation ID, compared in constant time. A database leak doesn't reveal usable codes |
| Wrong-guess limit | Five wrong codes release the hold |
| Rate limits (per hour) | Reservations: 6 per IP, 3 per email. Code entry: 30 per IP. Cancellations: 30 per IP. Owner login: 5 per IP and 10 overall. Owner code entry: 20 per IP |
| Honeypot field | A hidden form field that humans never fill in |
| Minimum-time check | A signed, timestamped form token. A submission less than 3 seconds after the form loaded is rejected, and tokens expire after two hours |
| Booking caps | At most 4 nights per stay and 2 sites per email per night |
| Optional camp password | A shared word set in the environment. If set, guests must type it to reserve, which keeps strangers out entirely |
| Owner login | Only one email address is accepted, and the response is identical whether or not the address matched, so the owner's email can't be probed |
| Owner session | 8 hours, `Secure` and `SameSite=Lax` cookie, and a per-session CSRF token required on every state-changing request |
| Cancel links | A random token that is stored only as a hash. It appears once, on the confirmation page and in the email |
| Client IP | The real client address is the last entry Caddy appends to `X-Forwarded-For`, because earlier entries can be spoofed |

Startup also takes a Postgres advisory lock, because both workers run schema setup at the same moment.

---

## Deployment and operations

- **Deploy:** push to GitHub, then `bash deploy/deploy.sh` on the server. The script fetches the code, resets to the target, runs `uv sync`, restarts the service, and then checks that the site answers HTTP 200. On failure it prints the recent log and the exact command to roll back. It never touches `.env`.
- **Rollback:** `bash deploy/deploy.sh <commit>` redeploys any earlier commit.
- **Configuration:** all through environment variables (see `.env.example`). Required values fail fast at startup with a clear message.
- **Recovery:** two runbooks are written for someone who remembers nothing:
  - `docs/RECOVERY.md`: the server still exists but something broke
  - `docs/REBUILD-FROM-ZERO.md`: everything is gone except this folder. It rebuilds the server, database, DNS, email, and app from scratch, and covers updating afterwards.

---

## Run it locally

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), and Docker for a throwaway Postgres.

```bash
# 1. Start a disposable Postgres
docker run -d --name camp-dev-db -e POSTGRES_USER=campground \
  -e POSTGRES_PASSWORD=dev -e POSTGRES_DB=campground -p 127.0.0.1:5432:5432 postgres:17

# 2. Configure
cp .env.example .env
#   set DB_HOST=127.0.0.1, DB_NAME=campground, DB_USER=campground, DB_PASSWORD=dev,
#   SESSION_SECRET_KEY=<any long random string>, OWNER_EMAIL=you@example.com, DEV=1
#   Leave RESEND_API_KEY empty: with DEV=1, emails are printed to the log instead of sent.

# 3. Run
uv sync
uv run uvicorn app.main:app --reload --port 8002
```

Open http://localhost:8002. Tables and the nine sites are created on first start. For the owner login, request a code at `/admin` and read it from the terminal output.

## Project layout

```
app/
  main.py          routes, reservation and verification logic, rate limiting, owner admin
  config.py        reads and validates environment settings
  db.py            connection helper, schema setup, starting sites
  mailer.py        code, confirmation, and cancellation emails
  templates/       Jinja2 pages and HTMX fragments
  static/          map image and stylesheet
schema.sql         database tables and constraints
deploy/            systemd unit, Caddy snippet, deploy script
docs/              recovery runbooks
.env.example       every setting, documented
```

---

## Testing, limitations, and next steps

Stated plainly:

- **No automated test suite yet.** The pure logic (date-range selection, night counting, the consecutive-night rules) was checked in isolation with scripted cases during development, and the whole flow was exercised by hand on the live server. These checks were not kept as a repeatable suite.
- **Single server, no redundancy.** That's a deliberate fit for a site used a few weekends a year, with a documented rebuild path, but it is not highly available.
- **Backups are manual.** A `pg_dump` command is documented, but there is no scheduled job or off-site copy yet.
- **Rate-limit rows are pruned lazily.** Old events are deleted whenever a new check runs, which is fine at this volume.
- **Guests can't request a fresh code.** If a code expires, they start the reservation again.

If this grew, the next steps would be: an automated test suite (pytest against a throwaway Postgres, with the double-booking race as a first test), scheduled off-site backups, a "resend my code" button, and a CI step that runs the tests before deploy.