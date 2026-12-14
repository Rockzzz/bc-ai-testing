"""Windows Credential Manager integration via the keyring package."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError

from bc_ai_testing.config.settings import Settings, get_settings


class CredentialStore:
    """Store and retrieve secrets using the OS credential store.

    On Windows this maps to Credential Manager through the ``keyring`` backend.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._service = self._settings.bc_credential_service

    def set_secret(self, name: str, value: str) -> None:
        if not name.strip():
            raise ValueError("secret name must be non-empty")
        if not value:
            raise ValueError("secret value must be non-empty")
        try:
            keyring.set_password(self._service, name, value)
        except KeyringError as exc:
            raise RuntimeError(f"Failed to store secret '{name}': {exc}") from exc

    def get_secret(self, name: str) -> str | None:
        try:
            return keyring.get_password(self._service, name)
        except KeyringError as exc:
            raise RuntimeError(f"Failed to read secret '{name}': {exc}") from exc

    def delete_secret(self, name: str) -> None:
        try:
            keyring.delete_password(self._service, name)
        except keyring.errors.PasswordDeleteError:
            return
        except KeyringError as exc:
            raise RuntimeError(f"Failed to delete secret '{name}': {exc}") from exc

    def require_secret(self, name: str) -> str:
        value = self.get_secret(name)
        if not value:
            raise LookupError(
                f"Secret '{name}' not found in credential store "
                f"(service='{self._service}'). "
                f"Set it with: bc-ai-testing secrets set {name}"
            )
        return value
