"""Settings loaded from environment variables (and a local .env file)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _number(name: str, default: float) -> float:
    try:
        return float(_env(name) or default)
    except ValueError:
        return default


class Settings:
    def __init__(self) -> None:
        self.data_dir = BASE_DIR / "data"
        self.data_dir.mkdir(exist_ok=True)
        self.database_url = _env("DATABASE_URL") or f"sqlite:///{(self.data_dir / 'keyword_radar.db').as_posix()}"

        # Encrypts stored Google credentials. Without it, a key is generated in data/secret.key.
        self.secret_key = _env("APP_SECRET_KEY")

        # Optional service account key file; it is imported as a Search Console account at startup.
        self.google_credentials = _env("GOOGLE_APPLICATION_CREDENTIALS")
        # OAuth client for "Connect a Google account" (Google Cloud > APIs & Services > Credentials).
        self.google_oauth_client_id = _env("GOOGLE_OAUTH_CLIENT_ID")
        self.google_oauth_client_secret = _env("GOOGLE_OAUTH_CLIENT_SECRET")

        # Used for links in emails and for the demo site's URLs.
        self.app_base_url = _env("APP_BASE_URL", "http://localhost:8000").rstrip("/")
        self.app_username = _env("APP_USERNAME", "admin")
        self.app_password = _env("APP_PASSWORD")
        self.timezone = _env("TIMEZONE", "UTC")

        self.smtp_host = _env("SMTP_HOST")
        self.smtp_port = int(_number("SMTP_PORT", 587))
        self.smtp_user = _env("SMTP_USER")
        self.smtp_password = _env("SMTP_PASSWORD")
        self.smtp_from = _env("SMTP_FROM") or self.smtp_user
        self.smtp_security = _env("SMTP_SECURITY", "starttls").lower()  # starttls | ssl | none

        self.crawler_user_agent = _env("CRAWLER_USER_AGENT", "KeywordRadarBot/1.0")
        # Optional "Name: value" header sent with every crawl request, so a site's firewall can allowlist
        # the crawler by a secret value instead of by its (easily copied) user agent.
        self.crawler_header = _env("CRAWLER_HEADER")
        self.crawl_delay = _number("CRAWL_DELAY_SECONDS", 0.3)

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def oauth_configured(self) -> bool:
        return bool(self.google_oauth_client_id and self.google_oauth_client_secret)

    @property
    def oauth_redirect_uri(self) -> str:
        return f"{self.app_base_url}/accounts/google/callback"

    @property
    def tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo("UTC")

    @property
    def credentials_path(self) -> Path | None:
        if not self.google_credentials:
            return None
        path = Path(self.google_credentials)
        return path if path.is_absolute() else BASE_DIR / path


settings = Settings()
