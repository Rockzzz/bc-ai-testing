"""Credential store unit tests use a memory backend when available."""

from __future__ import annotations

import keyring
import pytest
from keyring.backend import KeyringBackend

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.secrets.credential_store import CredentialStore


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._store.pop((service, username), None)


@pytest.fixture(autouse=True)
def _memory_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = MemoryKeyring()
    keyring.set_keyring(backend)


def test_set_get_delete_secret() -> None:
    store = CredentialStore(Settings(bc_credential_service="bc-ai-testing-test"))
    store.set_secret("bc-client-secret", "super-secret")
    assert store.get_secret("bc-client-secret") == "super-secret"
    assert store.require_secret("bc-client-secret") == "super-secret"
    store.delete_secret("bc-client-secret")
    assert store.get_secret("bc-client-secret") is None
    with pytest.raises(LookupError):
        store.require_secret("bc-client-secret")
