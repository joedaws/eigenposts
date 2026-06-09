"""
Pluggable secrets providers for eigenposts.

Configure via environment variable:
    EIGENPOSTS_SECRETS_PROVIDER=env      # (default) read from environment variables
    EIGENPOSTS_SECRETS_PROVIDER=gopass   # read from gopass password store

For gopass, set the mount prefix:
    EIGENPOSTS_GOPASS_PREFIX=eigenposts  # (default)
    Secret paths become: eigenposts/<key_lowercase>
    e.g. ANTHROPIC_API_KEY -> gopass show eigenposts/anthropic_api_key

To add a new provider, subclass SecretsProvider and register it in _PROVIDERS.
"""

import abc
import os
import subprocess


class SecretsProvider(abc.ABC):
    @abc.abstractmethod
    def get(self, key: str) -> str:
        """Return the secret value for key. Raise KeyError if not found."""
        ...

    def get_all(self, *keys: str) -> dict[str, str]:
        return {k: self.get(k) for k in keys}


class EnvProvider(SecretsProvider):
    """Reads secrets directly from environment variables."""

    def get(self, key: str) -> str:
        value = os.environ.get(key)
        if value is None:
            raise KeyError(
                f"Environment variable {key!r} is not set. "
                "Check your .env file or shell environment."
            )
        return value


class GopassProvider(SecretsProvider):
    """Reads secrets from a gopass password store.

    Keys are lowercased and used as paths under a configurable prefix.
    Example: ANTHROPIC_API_KEY -> gopass show --password eigenposts/anthropic_api_key
    """

    def __init__(self, prefix: str = "eigenposts"):
        self.prefix = prefix.rstrip("/")
        self._check_gopass_available()

    def _check_gopass_available(self) -> None:
        result = subprocess.run(
            ["gopass", "version"],
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError(
                "gopass is not available or returned an error. "
                "Install it with: https://github.com/gopasspw/gopass"
            )

    def get(self, key: str) -> str:
        path = f"{self.prefix}/{key.lower()}"
        result = subprocess.run(
            ["gopass", "show", "--password", path],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise KeyError(
                f"gopass secret not found at {path!r}.\n"
                f"Create it with: gopass insert {path}\n"
                f"gopass error: {result.stderr.strip()}"
            )
        return result.stdout.strip()


_PROVIDERS: dict[str, type[SecretsProvider]] = {
    "env": EnvProvider,
    "gopass": GopassProvider,
}


def get_provider() -> SecretsProvider:
    """Return the configured secrets provider based on EIGENPOSTS_SECRETS_PROVIDER."""
    name = os.environ.get("EIGENPOSTS_SECRETS_PROVIDER", "env").lower()

    if name not in _PROVIDERS:
        supported = ", ".join(_PROVIDERS)
        raise ValueError(
            f"Unknown secrets provider {name!r}. Supported providers: {supported}"
        )

    cls = _PROVIDERS[name]

    if name == "gopass":
        prefix = os.environ.get("EIGENPOSTS_GOPASS_PREFIX", "eigenposts")
        return cls(prefix=prefix)

    return cls()
