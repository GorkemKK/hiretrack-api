import ipaddress
import json
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_FORBIDDEN_SECRET_SUBSTRINGS = (
    "change-me",
    "changeme",
    "dev-only",
    "replace-me",
    "your-secret",
    "placeholder",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ENV: Literal["dev", "test", "prod"] = "dev"
    DATABASE_URL: str = Field(min_length=1)
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30, ge=5, le=1440)
    ALGORITHM: Literal["HS256", "HS384", "HS512"] = "HS256"
    ALLOWED_HOSTS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "api", "testserver"]
    )
    TRUSTED_PROXY_IPS: Annotated[list[str], NoDecode] = Field(default_factory=list)
    DEFAULT_TIMEZONE: str = "UTC"
    STALE_FOLLOWUP_DAYS: int = Field(default=14, ge=1, le=365)
    RATE_LIMIT_ENABLED: bool = True
    MAX_REQUEST_BODY_BYTES: int = Field(default=1_048_576, ge=1024)
    LOG_LEVEL: str = "INFO"

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("DATABASE_URL must not be empty or whitespace")
        return value

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("SECRET_KEY must not have leading or trailing whitespace")
        if len(value.encode("utf-8")) < 32:
            raise ValueError("SECRET_KEY must be at least 32 UTF-8 bytes long")
        if len(set(value)) < 8:
            raise ValueError("SECRET_KEY must contain at least 8 distinct characters")
        lowered = value.lower()
        for forbidden in _FORBIDDEN_SECRET_SUBSTRINGS:
            if forbidden in lowered:
                raise ValueError(f"SECRET_KEY must not contain placeholder text '{forbidden}'")
        return value

    @field_validator("ALLOWED_HOSTS", mode="before")
    @classmethod
    def parse_allowed_hosts(cls, value: object) -> list[str]:
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                raise ValueError("ALLOWED_HOSTS must not be empty")
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    raise ValueError("ALLOWED_HOSTS JSON value must be a list of hostnames")
                raw_hosts = parsed
            else:
                raw_hosts = raw.split(",")
        elif isinstance(value, (list, tuple)):
            raw_hosts = list(value)
        else:
            raise ValueError("ALLOWED_HOSTS must be a comma-separated string or list of hostnames")

        hosts: list[str] = []
        for item in raw_hosts:
            if not isinstance(item, str):
                raise ValueError("ALLOWED_HOSTS entries must be strings")
            entry = item.strip()
            if not entry:
                raise ValueError("ALLOWED_HOSTS must not contain empty entries")
            if "*" in entry:
                raise ValueError("ALLOWED_HOSTS must not contain wildcard '*'")
            if "://" in entry:
                raise ValueError("ALLOWED_HOSTS entries must not include URL schemes")
            if "/" in entry:
                raise ValueError("ALLOWED_HOSTS entries must not include paths")
            if ":" in entry:
                raise ValueError("ALLOWED_HOSTS entries must not include ports")
            if any(ch.isspace() for ch in entry):
                raise ValueError("ALLOWED_HOSTS entries must not contain whitespace")
            if entry.endswith("."):
                raise ValueError("ALLOWED_HOSTS entries must not end with a trailing dot")
            hosts.append(entry)

        if not hosts:
            raise ValueError("ALLOWED_HOSTS must contain at least one host")
        return hosts

    @field_validator("TRUSTED_PROXY_IPS", mode="before")
    @classmethod
    def parse_trusted_proxy_ips(cls, value: object) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    raise ValueError(
                        "TRUSTED_PROXY_IPS JSON value must be a list of IP addresses or CIDRs"
                    )
                raw_entries = parsed
            else:
                raw_entries = raw.split(",")
        elif isinstance(value, (list, tuple)):
            raw_entries = list(value)
        else:
            raise ValueError(
                "TRUSTED_PROXY_IPS must be a comma-separated string or list of IP addresses/CIDRs"
            )

        networks: list[str] = []
        for item in raw_entries:
            if not isinstance(item, str):
                raise ValueError("TRUSTED_PROXY_IPS entries must be strings")
            entry = item.strip()
            if not entry:
                raise ValueError("TRUSTED_PROXY_IPS must not contain empty entries")
            try:
                network = ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(
                    f"TRUSTED_PROXY_IPS contains invalid IP/CIDR entry '{entry}'"
                ) from exc
            if network.prefixlen == 0:
                raise ValueError(f"TRUSTED_PROXY_IPS must not allow wildcard network '{network}'")
            networks.append(str(network))
        return networks

    @field_validator("DEFAULT_TIMEZONE")
    @classmethod
    def validate_default_timezone(cls, value: str) -> str:
        tz_name = value.strip()
        if not tz_name:
            raise ValueError("DEFAULT_TIMEZONE must not be empty")
        try:
            ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Invalid IANA timezone: '{value}'") from exc
        return tz_name


settings = Settings()
