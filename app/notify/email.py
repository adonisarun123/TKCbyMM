"""Email alerts over SMTP."""
import smtplib
import ssl
from email.message import EmailMessage

from ..config import settings


class EmailError(RuntimeError):
    pass


def send_email(to: list[str], subject: str, html: str, text: str) -> None:
    if not settings.smtp_configured:
        raise EmailError("SMTP is not configured. Set SMTP_HOST and SMTP_FROM in .env.")
    if not to:
        raise EmailError("No recipients.")

    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")

    context = ssl.create_default_context()
    try:
        if settings.smtp_security == "ssl":
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=30, context=context)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30)
        with server:
            if settings.smtp_security == "starttls":
                server.starttls(context=context)
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailError(f"Could not send email via {settings.smtp_host}:{settings.smtp_port}: {exc}") from exc
