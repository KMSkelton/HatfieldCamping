# Bigfoot Basecamp reservations

Free campsite reservations for a few weekends each summer. FastAPI + HTMX + PostgreSQL, same shape as Platter Planner.

- Guests pick dates first: tap the first and last night on the calendar (up to `MAX_NIGHTS`), and the map shows which sites are free for every night of that range. They tap a free site, enter their details, then the 6-digit code emailed to them. No accounts. Changing the dates resets the form, so a guest can never submit a site that doesn't match their dates.
- Owner (`/admin`): email-code login for one address. Tap days on a calendar to open or close nights, cancel reservations, open or close individual sites.
- Double-booking is impossible: `UNIQUE (site_id, night)` in Postgres.
- Bot defenses: email-code confirmation, per-IP and per-email rate limits (stored in Postgres, shared across workers), hidden honeypot field, a minimum-time check on the form, a 10-minute hold that expires, codes locked after 5 wrong tries, a cap on sites per email, and an optional shared camp password.

## One-time setup on the Hetzner server

1. **DNS.** Add an `A` record for `camp.kmskelton.com` pointing at the server's IP (wherever kmskelton.com's DNS is managed).
2. **Email (Resend).** In Resend, add the domain `kmskelton.com`, add the DNS records it shows (SPF/DKIM), and create an API key. Platter Planner's key is tied to its own domain, so a second domain may need a plan check.
3. **Database.** Create the role and database, then set the password interactively (nothing is stored in a file or shell history):
   ```
   sudo -u postgres psql -f deploy/setup.sql
   sudo -u postgres psql -c "\password campground"
   ```
   Put that same password in `.env` as `DB_PASSWORD`. Like Platter Planner, secrets live only in the server's `.env`, which is git-ignored. Tables and the nine sites are created automatically on first start.
4. **Code.** Copy this folder to `/home/developer/hatfieldcamping`, then:
   ```
   cd /home/developer/hatfieldcamping
   cp .env.example .env     # fill in real values, chmod 600 .env
   uv sync
   ```
5. **Service.** `sudo cp deploy/hatfieldcamping.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now hatfieldcamping`
6. **Caddy.** Add `deploy/Caddyfile.snippet` to your Caddyfile and `sudo systemctl reload caddy`.
7. **Check.** `journalctl -u hatfieldcamping -f` while you open `https://camp.kmskelton.com/admin`.

## Using it

- Go to `/admin`, enter `OWNER_EMAIL`, enter the code from your inbox.
- Use "Open every Friday and Saturday night" for a month, then tap individual days to adjust.
- The RV pad starts **closed**. Open it from the Sites box when you confirm parking.
- Dates are the night you sleep over. A Fri+Sat weekend is two nights: Fri and Sat.

## Adjusting sites

Pins are stored as percentages of the map image in the `sites` table.

```sql
UPDATE sites SET x_pct = 48.5, y_pct = 63.0 WHERE label = '2';   -- nudge a pin
UPDATE sites SET max_people = 4 WHERE label = '5';               -- change capacity
```

To change the map, replace `app/static/map.jpg` (keep the same aspect ratio or re-measure the pins).

## Notes

- The page loads HTMX from unpkg and fonts from Google. To avoid third-party loads, download `htmx.min.js` into `app/static/` and change the `<script>` in `base.html`.
- Test locally with `DEV=1` in `.env`: with no `RESEND_API_KEY`, emails are printed to the log instead of sent.
