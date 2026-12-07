"""The process's mail wiring: the shared record store, the Graph sender and the trusted contacts.

``get_mail_runtime()`` is None until the sender is configured (tenant, client, secret and mailbox), so the agent says
email is not set up instead of drafting something it can never send.

Trusted contacts live in ``email_contacts.yaml`` and can be edited from the UI; ``load_contacts`` /
``save_contacts`` keep the file and the live runtime in sync without a process restart."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path

from seleric_swarm.config.settings import get_settings
from seleric_swarm.mail.graph import GraphTransport
from seleric_swarm.mail.recipients import ContactBook
from seleric_swarm.mail.send import InMemoryStore, MailService, RecordStore, RedisStore
from seleric_swarm.paths import repo_root

_log = logging.getLogger("seleric.mail")


@dataclass
class MailRuntime:
    service: MailService
    sender: str
    contacts: ContactBook


_runtime: MailRuntime | None = None
_disabled = False
_installed = False  # set_mail_runtime's runtime keeps its own contacts; one built from settings rereads the file


def set_mail_runtime(runtime: MailRuntime | None) -> None:
    """Install a runtime (tests, app start-up), or None to go back to building one from the settings."""
    global _runtime, _disabled, _installed
    _runtime, _disabled, _installed = runtime, False, runtime is not None


def disable_mail() -> None:
    """No mail at all, whatever the settings say (tests must never build a real sender from a developer's .env)."""
    global _runtime, _disabled, _installed
    _runtime, _disabled, _installed = None, True, False


def contacts_path() -> Path:
    path = Path(get_settings().email_contacts_path)
    return path if path.is_absolute() else repo_root() / path


def allowed_domains() -> tuple[str, ...]:
    return tuple(d.strip().lower().lstrip("@") for d in get_settings().email_allowed_domains.split(",") if d.strip())


def load_contacts() -> ContactBook:
    """The trusted book from disk (or empty), with the process's allowed domains applied."""
    path = contacts_path()
    book = ContactBook.load(path) if path.is_file() else ContactBook()
    return replace(book, allowed_domains=allowed_domains())


def save_contacts(book: ContactBook) -> ContactBook:
    """Write the book to disk and refresh the live runtime so the next send / schedule check sees it."""
    global _runtime
    path = contacts_path()
    book.save(path)
    refreshed = replace(book, allowed_domains=allowed_domains())
    if _runtime is not None:
        _runtime = replace(_runtime, contacts=refreshed)
    _log.info("email_contacts_saved path=%s contacts=%d", path, len(refreshed.contacts))
    return refreshed


def _store(redis_url: str) -> RecordStore:
    if not redis_url.strip():
        return InMemoryStore()  # one process only: fine locally, not across the api and recovery containers
    import redis

    return RedisStore(redis.Redis.from_url(redis_url))


def get_mail_runtime() -> MailRuntime | None:
    global _runtime
    if _disabled:
        return None
    # Contacts can change from the Schedules UI; always reread so the API and bots-cron
    # pick up adds without a process restart. The Graph client and store stay cached.
    if _runtime is not None:
        return _runtime if _installed else replace(_runtime, contacts=load_contacts())
    s = get_settings()
    if not all((s.azure_tenant_id, s.azure_client_id, s.azure_client_secret, s.email_sender)):
        return None
    contacts = load_contacts()
    _runtime = MailRuntime(MailService(GraphTransport(s.azure_tenant_id, s.azure_client_id, s.azure_client_secret),
                                       _store(s.redis_url)), s.email_sender, contacts)
    return _runtime
