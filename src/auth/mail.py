# src/auth/mail.py: transactional email through Brevo's HTTP API (free: 300/day).
# HTTP, not SMTP: Render's free instances block outbound SMTP ports.
import requests

from config.logger import setup_logger
from config.settings import settings

logger = setup_logger(__name__)


def send_reset_link(to: str, link: str, new: bool = False) -> None:
    """new = the account has no password yet: the same link confirms the email address."""
    if not settings.brevo_api_key or not settings.mail_from:
        if settings.production:
            logger.error("password reset requested but BREVO_API_KEY / MAIL_FROM are not set")
        else:
            logger.info(f"[dev] password reset link for {to}: {link}")  # dev only: never log a live reset link
        return
    subject = "Confirm your email for FinSight" if new else "Reset your FinSight password"
    text = (f"Welcome to FinSight.\n\n"
            f"Confirm your email and set your password here (valid for 30 minutes, works once):\n{link}\n\n"
            f"If you didn't sign up, ignore this email.") if new else (
            f"Someone asked to reset the password for your FinSight account.\n\n"
            f"Reset it here (valid for 30 minutes, works once):\n{link}\n\n"
            f"If this wasn't you, ignore this email; your password stays the same.")
    r = requests.post(
        "https://api.brevo.com/v3/smtp/email",
        headers={"api-key": settings.brevo_api_key, "accept": "application/json"},
        json={"sender": {"email": settings.mail_from, "name": "FinSight"}, "to": [{"email": to}],
              "subject": subject, "textContent": text},
        timeout=10,
    )
    if r.status_code >= 300:
        logger.error(f"reset email failed: HTTP {r.status_code}")
