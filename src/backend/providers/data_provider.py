"""Common interface and configuration for data providers."""

import os
import re
import tomllib
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

PROVIDERS_CONFIG_PATH = Path(__file__).resolve().parents[3] / "providers.toml"


class ProviderConfigurationError(ValueError):
    """A provider's configuration is missing or invalid."""


@dataclass(frozen=True)
class ProviderSettings:
    name: str
    options: Mapping[str, object] = field(default_factory=dict, repr=False)
    api_token: str | None = field(default=None, repr=False)


def load_provider_settings(
    name: str, *, config_path: Path = PROVIDERS_CONFIG_PATH
) -> ProviderSettings:
    """Load one provider's options and resolve its token from the environment."""
    try:
        with config_path.open("rb") as config_file:
            config = tomllib.load(config_file)
    except (OSError, ValueError) as error:
        raise ProviderConfigurationError(
            f"Could not load provider configuration from {config_path}."
        ) from error

    providers = config.get("providers")
    if not isinstance(providers, dict):
        raise ProviderConfigurationError("Configuration requires a [providers] table.")

    provider = providers.get(name)
    if not isinstance(provider, dict):
        raise ProviderConfigurationError(f"Expected a configuration table for {name!r}.")

    options = provider.get("options", {})
    if not isinstance(options, dict):
        raise ProviderConfigurationError(f"Options for {name!r} must be a table.")

    token_env = provider.get("token_env")
    api_token = None
    if token_env is not None:
        if not isinstance(token_env, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*", token_env
        ):
            raise ProviderConfigurationError(
                f"token_env for {name!r} must be an environment variable name."
            )
        api_token = os.environ.get(token_env)
        if api_token is None or not api_token.strip():
            raise ProviderConfigurationError(
                f"Set {token_env} to use provider {name!r}."
            )

    return ProviderSettings(name=name, options=options, api_token=api_token)


class DataProvider[RequestT, ResultT](ABC):
    """Synchronous data access contract for concrete provider adapters."""

    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings

    @abstractmethod
    def fetch(self, request: RequestT) -> ResultT:
        """Fetch data for the supplied request."""
        raise NotImplementedError
