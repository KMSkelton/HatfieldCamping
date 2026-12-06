import html
import logging

import resend

from . import config as cfg

log = logging.getLogger("camp.mail")


def _send(to: str, subject: str, body_html: str, body_text: str):
    if not cfg.RESEND_API_KEY:
        log.warning("EMAIL (no RESEND_API_KEY, not sent) to=%s subject=%s\n%s", to, subject, body_text)
        return
    resend.api_key = cfg.RESEND_API_KEY
    resend.Emails.send({"from": cfg.MAIL_FROM, "to": [to], "subject": subject,
                        "html": body_html, "text": body_text})


def _wrap(inner: str) -> str:
    return (
        '<div style="font-family:Georgia,serif;max-width:480px;margin:auto;padding:24px;'
        'background:#F4E9C8;border:3px solid #3B2A1A;color:#3B2A1A">'
        '<h2 style="margin:0 0 12px">Bigfoot Basecamp</h2>' + inner + "</div>"
    )


def send_code(to: str, code: str, minutes: int = 10):
    _send(to, f"Your Bigfoot Basecamp code: {code}",
          _wrap(f'<p>Enter this code to confirm your campsite:</p>'
                f'<p style="font-size:34px;letter-spacing:6px;font-weight:bold">{code}</p>'
                f"<p>It works for {minutes} minutes. If you didn't ask for it, ignore this email.</p>"),
          f"Your Bigfoot Basecamp code is {code}. It works for {minutes} minutes.")


def send_admin_code(to: str, code: str):
    _send(to, f"Basecamp owner login code: {code}",
          _wrap(f'<p>Owner login code:</p><p style="font-size:34px;letter-spacing:6px;'
                f'font-weight:bold">{code}</p><p>Works for 10 minutes.</p>'),
          f"Owner login code: {code} (works for 10 minutes)")


def send_confirmation(to: str, name: str, site: str, nights_text: str, cancel_url: str):
    n, s, t = html.escape(name), html.escape(site), html.escape(nights_text)
    _send(to, f"You're booked: site {site}",
          _wrap(f"<p>Hi {n}, you're all set.</p><p><b>Site {s}</b><br>{t}</p>"
                f'<p>Plans changed? <a href="{cancel_url}">Cancel this reservation</a> '
                f"so someone else can have the spot.</p>"),
          f"Hi {name}, you're booked.\nSite {site}\n{nights_text}\n\nCancel: {cancel_url}")


def send_cancelled(to: str, name: str, site: str, nights_text: str, by_owner: bool):
    who = "The host cancelled" if by_owner else "You cancelled"
    _send(to, f"Cancelled: site {site}",
          _wrap(f"<p>Hi {html.escape(name)}. {who} your reservation for "
                f"<b>site {html.escape(site)}</b> ({html.escape(nights_text)}).</p>"),
          f"Hi {name}. {who} your reservation for site {site} ({nights_text}).")
