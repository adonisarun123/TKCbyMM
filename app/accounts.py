"""Connected Search Console accounts: saving, refreshing property lists, and choosing one per domain."""
import logging

from sqlalchemy import select, update

from . import crypto
from .config import settings
from .models import Domain, GoogleAccount, utcnow
from .sources import google_auth, gsc

log = logging.getLogger(__name__)


def all_accounts(session) -> list[GoogleAccount]:
    return list(session.scalars(select(GoogleAccount).order_by(GoogleAccount.name, GoogleAccount.id)))


def refresh_properties(session, account: GoogleAccount) -> None:
    """Re-read the list of properties the account can see. Errors are kept on the account, not raised."""
    try:
        account.properties = gsc.list_properties(account)
        account.last_error = ""
    except gsc.GSCError as exc:
        account.last_error = str(exc)
    account.properties_checked_at = utcnow()
    session.commit()


def save_account(session, kind: str, name: str, email: str, secret: dict) -> GoogleAccount:
    """Add an account, or update the stored credentials when the same login is connected again."""
    account = session.scalars(
        select(GoogleAccount).where(GoogleAccount.kind == kind, GoogleAccount.email == email)
    ).first()
    if account is None:
        account = GoogleAccount(kind=kind, email=email, name=name or email, properties=[])
        session.add(account)
    elif name:
        account.name = name
    account.secret = crypto.encrypt(secret)
    account.last_error = ""
    session.commit()
    refresh_properties(session, account)
    return account


def delete_account(session, account: GoogleAccount) -> None:
    google_auth.revoke(account)
    session.execute(update(Domain).where(Domain.gsc_account_id == account.id).values(gsc_account_id=None))
    session.delete(account)
    session.commit()


def resolve_account(session, domain: Domain) -> GoogleAccount:
    """The account a domain's run should use: the one picked for it, or the first that can read its property."""
    if domain.gsc_account_id:
        account = session.get(GoogleAccount, domain.gsc_account_id)
        if account:
            return account
    accounts = all_accounts(session)
    if not accounts:
        raise gsc.GSCError("No Search Console account is connected. Add one on the Search Console accounts page.")
    for account in accounts:
        if account.can_read(domain.gsc_property):
            return account
    # The saved property lists may be out of date (access added since), so check again before giving up.
    for account in accounts:
        refresh_properties(session, account)
        if account.can_read(domain.gsc_property):
            return account
    emails = ", ".join(a.email for a in accounts)
    raise gsc.GSCError(
        f"None of the connected accounts ({emails}) can read '{domain.gsc_property}'. "
        "Check the property name, or give one of these accounts access to it."
    )


def import_env_service_account(session) -> None:
    """Keep GOOGLE_APPLICATION_CREDENTIALS working: add that key file as an account the first time."""
    path = settings.credentials_path
    if not path or not path.exists():
        return
    try:
        info = google_auth.parse_service_account_key(path.read_bytes())
    except (OSError, google_auth.AuthError) as exc:
        log.warning("Ignoring GOOGLE_APPLICATION_CREDENTIALS (%s): %s", path, exc)
        return
    exists = session.scalars(select(GoogleAccount).where(
        GoogleAccount.kind == "service_account", GoogleAccount.email == info["client_email"]
    )).first()
    if not exists:
        save_account(session, "service_account", "Service account from .env", info["client_email"], info)
