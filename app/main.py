import calendar
import hashlib
import hmac
import logging
import re
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeTimedSerializer
from psycopg.errors import UniqueViolation
from starlette.middleware.sessions import SessionMiddleware

from . import config as cfg
from . import db, mailer

BASE = Path(__file__).resolve().parent
log = logging.getLogger("camp")
templates = Jinja2Templates(directory=str(BASE / "templates"))
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HOLD_MINUTES = 10

# A night counts as taken if the reservation is confirmed, or pending with an unexpired code.
LIVE = "(r.status = 'confirmed' OR (r.status = 'pending' AND r.code_expires > now()))"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=cfg.SESSION_SECRET, https_only=not cfg.DEV,
                   same_site="lax", max_age=8 * 3600)
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
form_signer = URLSafeTimedSerializer(cfg.SESSION_SECRET, salt="reserve-form")


# ───────────────────────── helpers ─────────────────────────

def render(request: Request, name: str, ctx: dict | None = None, **extra):
    return templates.TemplateResponse(request, name, {**(ctx or {}), **extra})


def today() -> date:
    return datetime.now(cfg.TZ).date()


def parse_date(s: str | None):
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def consecutive(days: list[date]) -> bool:
    days = sorted(days)
    return all((b - a).days == 1 for a, b in zip(days, days[1:]))


def client_ip(request: Request) -> str:
    # Caddy appends the real client address last; earlier entries could be spoofed.
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def rate_ok(c, key: str, limit: int, window_s: int) -> bool:
    c.execute("DELETE FROM rate_events WHERE at < now() - interval '1 day'")
    n = c.execute("SELECT count(*) AS n FROM rate_events WHERE key = %s "
                  "AND at > now() - make_interval(secs => %s)", (key, window_s)).fetchone()["n"]
    if n >= limit:
        return False
    c.execute("INSERT INTO rate_events (key) VALUES (%s)", (key,))
    return True


def new_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def hash_code(ctx: str, code: str) -> str:
    return hmac.new(cfg.SESSION_SECRET.encode(), f"{ctx}:{code}".encode(), hashlib.sha256).hexdigest()


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def nights_between(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def nights_text(nights: list[date]) -> str:
    """'Fri Jul 9 to Sun Jul 11 (2 nights)': arrival date, departure morning, night count."""
    if not nights:
        return ""
    fmt = lambda d: d.strftime("%a %b %-d")
    n = len(nights)
    return f"{fmt(nights[0])} to {fmt(nights[-1] + timedelta(days=1))} ({n} night{'s' if n != 1 else ''})"


def open_nights(c) -> list[date]:
    return [r["night"] for r in c.execute(
        "SELECT night FROM open_nights WHERE night >= %s ORDER BY night", (today(),))]


def taken_map(c) -> dict[date, set[int]]:
    out: dict[date, set[int]] = {}
    for r in c.execute(f"SELECT rn.night, rn.site_id FROM reservation_nights rn "
                       f"JOIN reservations r ON r.id = rn.reservation_id WHERE {LIVE}"):
        out.setdefault(r["night"], set()).add(r["site_id"])
    return out


def build_months(months: list[tuple[int, int]], only_weeks_with: set | None = None) -> list[dict]:
    """Calendar grids. With only_weeks_with (the guest page), a month shows only the weeks that
    contain an open night: one holiday weekend is one row, a fully open July is the whole month."""
    sunday_first_calendar = calendar.Calendar(firstweekday=6)
    month_grids = []
    for year, month_number in months:
        weeks_of_the_month = [
            [day if day.month == month_number else None for day in week]
            for week in sunday_first_calendar.monthdatescalendar(year, month_number)
        ]
        if only_weeks_with is not None:
            weeks_of_the_month = [
                week for week in weeks_of_the_month
                if any(day in only_weeks_with for day in week if day)
            ]
        month_grids.append({
            "key": f"{year}-{month_number:02d}",
            "label": date(year, month_number, 1).strftime("%B %Y"),
            "weeks": weeks_of_the_month,
        })
    return month_grids


# ───────────────────────── guest pages ─────────────────────────

def resolve_selection(open_set: set, start_s, end_s, click_s=None):
    """Work out the guest's chosen nights from the URL state plus the day they just tapped.

    start only      -> a one-night stay (tapping a later night extends it)
    start and end   -> a complete range (tapping any night starts over)
    """
    start, end, click = parse_date(start_s), parse_date(end_s), parse_date(click_s)
    note = None
    if start not in open_set:
        start = end = None
    if end is not None and (start is None or end <= start
                            or (end - start).days + 1 > cfg.MAX_NIGHTS
                            or not all(d in open_set for d in nights_between(start, end))):
        end = None
    if click is not None:
        if click not in open_set:
            note = "That night isn't open."
        elif start and end is None and click > start:
            rng = nights_between(start, click)
            if len(rng) > cfg.MAX_NIGHTS:
                start, end = click, None
                note = f"Stays can be up to {cfg.MAX_NIGHTS} nights. Starting over from that night."
            elif not all(d in open_set for d in rng):
                start, end = click, None
                note = "Some nights in between aren't open. Starting over from that night."
            else:
                end = click
        else:
            start, end = click, None
    return start, end, note


def stage_ctx(c, start_s, end_s, click_s, site_id: int | None) -> dict:
    nights = open_nights(c)
    open_set = set(nights)
    start, end, note = resolve_selection(open_set, start_s, end_s, click_s)
    last = end or start
    sel = nights_between(start, last) if start else []
    sites = c.execute("SELECT * FROM sites ORDER BY sort, id").fetchall()
    taken = taken_map(c)
    state = {}
    for s in sites:
        if not s["active"]:
            state[s["id"]] = "closed"
        elif not sel:
            state[s["id"]] = "idle"
        else:
            state[s["id"]] = "taken" if any(s["id"] in taken.get(n, set()) for n in sel) else "free"
    active_ids = {s["id"] for s in sites if s["active"]}
    months = sorted({(d.year, d.month) for d in nights})[:4]
    qs = "&".join(p for p in (f"start={start.isoformat()}" if start else "",
                              f"end={end.isoformat()}" if end else "") if p)
    return dict(nights=nights, open_set=open_set, start=start, end=end, last=last, sel=sel, note=note,
                stay=nights_text(sel), qs=qs, sites=sites, state=state, site_id=site_id,
                free_sites=sum(1 for v in state.values() if v == "free"),
                free={n: len(active_ids - taken.get(n, set())) for n in nights},
                months=build_months(months, open_set), max_nights=cfg.MAX_NIGHTS)


def panel_ctx(c, site_id: int, start: date | None, end: date | None, form: dict | None = None,
              error: str | None = None) -> dict:
    site = c.execute("SELECT * FROM sites WHERE id = %s", (site_id,)).fetchone()
    if not site:
        raise HTTPException(404)
    sel = nights_between(start, end or start) if start else []
    taken = taken_map(c)
    site_free = bool(sel) and site["active"] and not any(site_id in taken.get(n, set()) for n in sel)
    return dict(site=site, sel=sel, stay=nights_text(sel), site_free=site_free,
                start_iso=start.isoformat() if start else "", end_iso=end.isoformat() if end else "",
                form=form or {}, error=error, token=form_signer.dumps("f"),
                needs_phrase=bool(cfg.ACCESS_PHRASE))


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    with db.conn() as c:
        ctx = stage_ctx(c, None, None, None, None)
    return render(request, "index.html", ctx, map_oob=False, panel_oob=False)


@app.get("/faq", response_class=HTMLResponse)
def faq(request: Request):
    """Static page of campground expectations (bathrooms, water, fires, and so on). No database needed."""
    return render(request, "faq.html")


@app.get("/stage", response_class=HTMLResponse)
def stage(request: Request, click: str | None = None, start: str | None = None, end: str | None = None):
    """A date was tapped: redraw calendar + map, and reset the reservation panel."""
    with db.conn() as c:
        ctx = stage_ctx(c, start, end, click, None)
    return render(request, "partials/stage_response.html", ctx, map_oob=False, panel_oob=True)


@app.get("/site/{site_id}", response_class=HTMLResponse)
def site_panel(request: Request, site_id: int, start: str | None = None, end: str | None = None):
    with db.conn() as c:
        ctx = stage_ctx(c, start, end, None, site_id)
        ctx.update(panel_ctx(c, site_id, ctx["start"], ctx["end"]))
    return render(request, "partials/site_response.html", ctx, map_oob=True)


@app.post("/reserve", response_class=HTMLResponse)
def reserve(request: Request, site_id: int = Form(...), token: str = Form(""), website: str = Form(""),
            name: str = Form(""), email: str = Form(""), party_size: int = Form(1),
            phrase: str = Form(""), start: str = Form(""), end: str = Form("")):
    form = dict(name=name.strip(), email=email.strip(), party_size=party_size)
    email_l = form["email"].lower()
    ip = client_ip(request)
    d_start, d_end = parse_date(start), parse_date(end)

    with db.conn() as c:
        def fail(msg: str):
            return render(request, "partials/panel.html", panel_ctx(c, site_id, d_start, d_end, form, msg))

        if website:  # honeypot field: humans never see it
            return fail("Something went wrong. Please try again.")
        try:
            _, ts = form_signer.loads(token, max_age=7200, return_timestamp=True)
            human = (datetime.now(timezone.utc) - ts).total_seconds() >= 3
        except BadSignature:
            return fail("This form timed out. Tap the site again to get a fresh one.")
        if not human:
            return fail("That was quick. Take a breath and try again.")
        if not (rate_ok(c, f"res:ip:{ip}", 6, 3600) and rate_ok(c, f"res:em:{email_l}", 3, 3600)):
            return fail("Too many tries from here. Please wait a while and try again.")
        if cfg.ACCESS_PHRASE and not hmac.compare_digest(
                phrase.strip().lower().encode(), cfg.ACCESS_PHRASE.lower().encode()):
            return fail("That camp password isn't right. Ask the host for it.")

        site = c.execute("SELECT * FROM sites WHERE id = %s", (site_id,)).fetchone()
        if not site or not site["active"]:
            return fail("That site isn't open for reservations right now.")
        if not EMAIL_RE.match(email_l) or len(email_l) > 254:
            return fail("Enter a valid email address. That's where your code goes.")
        if not 1 <= len(form["name"]) <= 80:
            return fail("Add your name so the host knows who's coming.")
        if not 1 <= party_size <= site["max_people"]:
            return fail(f"Site {site['label']} fits 1 to {site['max_people']} people.")
        if d_start is None:
            return fail("Pick your dates on the calendar first.")
        ds = nights_between(d_start, d_end or d_start)
        if not ds:
            return fail("Those dates don't look right. Pick them again on the calendar.")
        if len(ds) > cfg.MAX_NIGHTS:
            return fail(f"You can book up to {cfg.MAX_NIGHTS} nights at a time.")
        if not set(ds) <= set(open_nights(c)):
            return fail("One of those nights isn't open. Pick your dates again.")

        c.execute("DELETE FROM reservations WHERE status = 'pending' AND code_expires < now()")
        for d in ds:
            n = c.execute(f"SELECT count(*) AS n FROM reservation_nights rn JOIN reservations r "
                          f"ON r.id = rn.reservation_id WHERE r.email = %s AND rn.night = %s AND {LIVE}",
                          (email_l, d)).fetchone()["n"]
            if n >= cfg.MAX_SITES_PER_EMAIL:
                return fail(f"One email can hold up to {cfg.MAX_SITES_PER_EMAIL} sites on the same night.")

        rid, code = uuid.uuid4(), new_code()
        try:
            with c.transaction():
                c.execute("INSERT INTO reservations (id, site_id, name, email, party_size, code_hash, code_expires) "
                          "VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s))",
                          (rid, site_id, form["name"], email_l, party_size, hash_code(str(rid), code), HOLD_MINUTES))
                for d in ds:
                    c.execute("INSERT INTO reservation_nights (reservation_id, site_id, night) VALUES (%s, %s, %s)",
                              (rid, site_id, d))
        except UniqueViolation:
            return fail("Someone just grabbed that site for those dates. Pick your dates again to see what's left.")

        try:
            mailer.send_code(email_l, code, HOLD_MINUTES, f"{cfg.BASE_URL}/verify/{rid}")
        except Exception:
            log.exception("could not send code email")
            c.execute("DELETE FROM reservations WHERE id = %s", (rid,))
            return fail("We couldn't send your code. Check the email address and try again.")

    resp = Response(status_code=200)
    resp.headers["HX-Redirect"] = f"/verify/{rid}"
    return resp


def load_res(c, rid):
    r = c.execute("SELECT r.*, s.label FROM reservations r JOIN sites s ON s.id = r.site_id "
                  "WHERE r.id = %s", (rid,)).fetchone()
    if r:
        r["nights"] = [x["night"] for x in c.execute(
            "SELECT night FROM reservation_nights WHERE reservation_id = %s ORDER BY night", (rid,))]
    return r


def pending_live(r) -> bool:
    return bool(r and r["status"] == "pending" and r["code_expires"] > datetime.now(timezone.utc))


@app.get("/verify/{rid}", response_class=HTMLResponse)
def verify_page(request: Request, rid: uuid.UUID):
    with db.conn() as c:
        r = load_res(c, rid)
    if not pending_live(r):
        return render(request, "verify.html", state="gone")
    return render(request, "verify.html", state="ask", r=r, nights_text=nights_text(r["nights"]),
                  minutes=HOLD_MINUTES)


@app.post("/verify/{rid}", response_class=HTMLResponse)
def verify_post(request: Request, rid: uuid.UUID, code: str = Form("")):
    with db.conn() as c:
        if not rate_ok(c, f"ver:ip:{client_ip(request)}", 30, 3600):
            return render(request, "verify.html", state="gone", limited=True)
        r = load_res(c, rid)
        if not pending_live(r):
            return render(request, "verify.html", state="gone")
        ntext = nights_text(r["nights"])

        if r["attempts"] < 5 and hmac.compare_digest(r["code_hash"], hash_code(str(rid), code.strip())):
            token = secrets.token_urlsafe(24)
            c.execute("UPDATE reservations SET status = 'confirmed', confirmed_at = now(), "
                      "code_hash = NULL, cancel_hash = %s WHERE id = %s", (sha(token), rid))
            cancel_url = f"{cfg.BASE_URL}/cancel/{token}"
            try:
                mailer.send_confirmation(r["email"], r["name"], r["label"], ntext, cancel_url, party_size=r["party_size"])
            except Exception:
                log.exception("could not send confirmation email")
            return render(request, "done.html", r=r, nights_text=ntext, cancel_url=cancel_url)

        c.execute("UPDATE reservations SET attempts = attempts + 1 WHERE id = %s", (rid,))
        left = 4 - r["attempts"]
        if left <= 0:
            c.execute("DELETE FROM reservations WHERE id = %s", (rid,))  # frees the site
            return render(request, "verify.html", state="locked")
        return render(request, "verify.html", state="ask", r=r, nights_text=ntext, minutes=HOLD_MINUTES,
                      error=f"That code doesn't match. {left} {'try' if left == 1 else 'tries'} left.")


def by_cancel_token(c, token: str):
    r = c.execute("SELECT r.*, s.label FROM reservations r JOIN sites s ON s.id = r.site_id "
                  "WHERE r.cancel_hash = %s AND r.status = 'confirmed'", (sha(token),)).fetchone()
    if r:
        r["nights"] = [x["night"] for x in c.execute(
            "SELECT night FROM reservation_nights WHERE reservation_id = %s ORDER BY night", (r["id"],))]
    return r


@app.get("/cancel/{token}", response_class=HTMLResponse)
def cancel_page(request: Request, token: str):
    with db.conn() as c:
        r = by_cancel_token(c, token)
    if not r:
        return render(request, "cancel.html", state="gone")
    return render(request, "cancel.html", state="ask", r=r, nights_text=nights_text(r["nights"]))


@app.post("/cancel/{token}", response_class=HTMLResponse)
def cancel_post(request: Request, token: str):
    with db.conn() as c:
        if not rate_ok(c, f"can:ip:{client_ip(request)}", 30, 3600):
            raise HTTPException(429)
        r = by_cancel_token(c, token)
        if not r:
            return render(request, "cancel.html", state="gone")
        cancel_reservation(c, r["id"])
    try:
        mailer.send_cancelled(r["email"], r["name"], r["label"], nights_text(r["nights"]), by_owner=False)
    except Exception:
        log.exception("could not send cancel email")
    return render(request, "cancel.html", state="done")


def cancel_reservation(c, rid):
    c.execute("UPDATE reservations SET status = 'cancelled' WHERE id = %s", (rid,))
    c.execute("DELETE FROM reservation_nights WHERE reservation_id = %s", (rid,))


# ───────────────────────── owner admin ─────────────────────────

def is_admin(request: Request) -> bool:
    return request.session.get("admin_until", 0) > time.time()


def admin_get(request: Request):
    if not is_admin(request):
        raise HTTPException(401)


def admin_post(request: Request, x_csrf: str = Header(default="")):
    admin_get(request)
    if not hmac.compare_digest(x_csrf.encode(), request.session.get("csrf", "").encode()):
        raise HTTPException(403)


def admin_cal_ctx(c, month: str | None, note: str | None = None) -> dict:
    t = today()
    try:
        y, m = (int(p) for p in (month or "").split("-"))
        date(y, m, 1)
    except ValueError:
        y, m = t.year, t.month
    open_set = {r["night"] for r in c.execute("SELECT night FROM open_nights")}
    booked = {n: len(s) for n, s in taken_map(c).items()}
    py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
    ny, nm = (y, m + 1) if m < 12 else (y + 1, 1)
    return dict(cal=build_months([(y, m)])[0], open_set=open_set, booked=booked, note=note,
                month=f"{y}-{m:02d}", prev=f"{py}-{pm:02d}", next=f"{ny}-{nm:02d}", today=t)


def admin_res_ctx(c) -> dict:
    rows = c.execute(
        f"""SELECT r.id, r.name, r.email, r.party_size, r.status, s.label,
                   min(rn.night) AS first_night, max(rn.night) AS last_night, count(*) AS n
            FROM reservations r JOIN sites s ON s.id = r.site_id
            JOIN reservation_nights rn ON rn.reservation_id = r.id
            WHERE {LIVE} GROUP BY r.id, s.label, s.sort
            HAVING max(rn.night) >= %s ORDER BY min(rn.night), s.sort""", (today(),)).fetchall()
    return dict(reservations=rows)


def admin_sites_ctx(c) -> dict:
    return dict(sites=c.execute("SELECT * FROM sites ORDER BY sort, id").fetchall())


@app.get("/admin", response_class=HTMLResponse)
def admin_home(request: Request):
    if not is_admin(request):
        return render(request, "admin_login.html", stage="email")
    request.session.setdefault("csrf", secrets.token_urlsafe(24))
    with db.conn() as c:
        ctx = {**admin_cal_ctx(c, None), **admin_res_ctx(c), **admin_sites_ctx(c)}
    return render(request, "admin.html", ctx, csrf=request.session["csrf"], oob=False)


@app.post("/admin/login", response_class=HTMLResponse)
def admin_login(request: Request, email: str = Form("")):
    ip = client_ip(request)
    with db.conn() as c:
        if not (rate_ok(c, f"adm:ip:{ip}", 5, 3600) and rate_ok(c, "adm:all", 10, 3600)):
            return render(request, "admin_login.html", stage="email", error="Too many tries. Wait a while.")
        if email.strip().lower() == cfg.OWNER_EMAIL:
            code = new_code()
            c.execute("""INSERT INTO admin_codes (email, code_hash, expires_at, attempts)
                         VALUES (%s, %s, now() + interval '10 minutes', 0)
                         ON CONFLICT (email) DO UPDATE SET code_hash = EXCLUDED.code_hash,
                         expires_at = EXCLUDED.expires_at, attempts = 0""",
                      (cfg.OWNER_EMAIL, hash_code("admin", code)))
            try:
                mailer.send_admin_code(cfg.OWNER_EMAIL, code)
            except Exception:
                log.exception("could not send admin code")
    # Same answer whether or not the address matched, so nobody can probe for the owner's email.
    return render(request, "admin_login.html", stage="code")


@app.post("/admin/verify", response_class=HTMLResponse)
def admin_verify(request: Request, code: str = Form("")):
    with db.conn() as c:
        if not rate_ok(c, f"admv:ip:{client_ip(request)}", 20, 3600):
            return render(request, "admin_login.html", stage="email", error="Too many tries. Wait a while.")
        row = c.execute("SELECT * FROM admin_codes WHERE email = %s", (cfg.OWNER_EMAIL,)).fetchone()
        good = bool(row and row["attempts"] < 5 and row["expires_at"] > datetime.now(timezone.utc)
                    and hmac.compare_digest(row["code_hash"], hash_code("admin", code.strip())))
        if good:
            c.execute("DELETE FROM admin_codes WHERE email = %s", (cfg.OWNER_EMAIL,))
            request.session.clear()
            request.session["admin_until"] = time.time() + 8 * 3600
            request.session["csrf"] = secrets.token_urlsafe(24)
            return RedirectResponse("/admin", status_code=303)
        if row:
            c.execute("UPDATE admin_codes SET attempts = attempts + 1 WHERE email = %s", (cfg.OWNER_EMAIL,))
    return render(request, "admin_login.html", stage="code", error="That code didn't work. Request a new one.")


@app.post("/admin/logout")
def admin_logout(request: Request, _=Depends(admin_post)):
    request.session.clear()
    resp = Response(status_code=200)
    resp.headers["HX-Redirect"] = "/admin"
    return resp


@app.get("/admin/cal", response_class=HTMLResponse)
def admin_cal(request: Request, month: str | None = None, _=Depends(admin_get)):
    with db.conn() as c:
        ctx = admin_cal_ctx(c, month)
    return render(request, "partials/admin_cal.html", ctx, oob=False)


@app.post("/admin/night", response_class=HTMLResponse)
def admin_night(request: Request, night: str = Form(...), month: str = Form(""), _=Depends(admin_post)):
    d, note = parse_date(night), None
    with db.conn() as c:
        if d and d >= today():
            if c.execute("SELECT 1 FROM open_nights WHERE night = %s", (d,)).fetchone():
                booked = len(taken_map(c).get(d, set()))
                if booked:
                    note = f"{d.strftime('%b %-d')} has {booked} reservation(s). Cancel them below before closing it."
                else:
                    c.execute("DELETE FROM open_nights WHERE night = %s", (d,))
            else:
                c.execute("INSERT INTO open_nights (night) VALUES (%s)", (d,))
        ctx = admin_cal_ctx(c, month, note)
    return render(request, "partials/admin_cal.html", ctx, oob=False)


@app.post("/admin/month-open", response_class=HTMLResponse)
def admin_month_open(request: Request, month: str = Form(...), _=Depends(admin_post)):
    with db.conn() as c:
        ctx = admin_cal_ctx(c, month)
        for week in ctx["cal"]["weeks"]:
            for d in week:
                if d and d >= today() and d.weekday() in (4, 5):  # Friday and Saturday nights
                    c.execute("INSERT INTO open_nights (night) VALUES (%s) ON CONFLICT DO NOTHING", (d,))
        ctx = admin_cal_ctx(c, month)
    return render(request, "partials/admin_cal.html", ctx, oob=False)


@app.post("/admin/site/{site_id}/toggle", response_class=HTMLResponse)
def admin_site_toggle(request: Request, site_id: int, _=Depends(admin_post)):
    with db.conn() as c:
        c.execute("UPDATE sites SET active = NOT active WHERE id = %s", (site_id,))
        ctx = admin_sites_ctx(c)
    return render(request, "partials/admin_sites.html", ctx)


@app.post("/admin/reservation/{rid}/cancel", response_class=HTMLResponse)
def admin_cancel(request: Request, rid: uuid.UUID, month: str = Form(""), _=Depends(admin_post)):
    with db.conn() as c:
        r = load_res(c, rid)
        if r and r["status"] in ("pending", "confirmed"):
            cancel_reservation(c, rid)
            try:
                mailer.send_cancelled(r["email"], r["name"], r["label"], nights_text(r["nights"]), by_owner=True)
            except Exception:
                log.exception("could not send cancel email")
        ctx = {**admin_res_ctx(c), **admin_cal_ctx(c, month or None)}
    return render(request, "partials/admin_res.html", ctx, oob=True)