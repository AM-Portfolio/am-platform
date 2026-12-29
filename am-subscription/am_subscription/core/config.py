from functools import lru_cache
from pathlib import Path

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

PLATFORM_ROOT = Path(__file__).resolve().parents[3]


class SubscriptionSettings(BaseSettings):
    app_name: str = Field(default="am-subscription", alias="APP_NAME")
    app_env: str = Field(default="dev", alias="APP_ENV")
    app_port: int = Field(default=8080, alias="APP_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    postgres_host: str = Field(default="localhost", alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")
    # Local dev override when POSTGRES_HOST is a cluster DNS name (see am-infra tcp gateway)
    subscription_postgres_host: str | None = Field(
        default=None, alias="AM_SUBSCRIPTION_POSTGRES_HOST"
    )
    subscription_postgres_port: int | None = Field(
        default=None, alias="AM_SUBSCRIPTION_POSTGRES_PORT"
    )
    db_name: str = Field(default="subscription", alias="AM_SUBSCRIPTION_DB_NAME")
    db_user: str = Field(
        default="am_subscription_user", alias="AM_SUBSCRIPTION_DB_USER"
    )
    db_password: str = Field(default="", alias="AM_SUBSCRIPTION_DB_PASSWORD")
    # VPS TCP gateway (postgres.asrax.in:8891) is plain TCP; asyncpg otherwise tries SSL and fails.
    postgres_ssl: bool = Field(default=False, alias="AM_SUBSCRIPTION_POSTGRES_SSL")

    # SQLAlchemy pool sizing. Defaults equal SQLAlchemy's own (5 + 10 overflow, no recycle),
    # so behaviour is unchanged unless an environment sets these explicitly. Lower them on
    # environments that share a Postgres server with a tight max_connections.
    db_pool_size: int = Field(default=5, ge=1, le=50, alias="AM_SUBSCRIPTION_DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, ge=0, le=50, alias="AM_SUBSCRIPTION_DB_MAX_OVERFLOW")
    db_pool_timeout: float = Field(default=30.0, gt=0, alias="AM_SUBSCRIPTION_DB_POOL_TIMEOUT")
    db_pool_recycle: int = Field(default=-1, alias="AM_SUBSCRIPTION_DB_POOL_RECYCLE")

    lago_api_url: str = Field(default="https://lago.munish.org", alias="LAGO_API_URL")
    lago_api_key: str = Field(default="", alias="LAGO_ORG_API_KEY")
    lago_webhook_secret: str = Field(default="", alias="LAGO_WEBHOOK_SECRET")

    default_plan_code: str = Field(default="am_free", alias="DEFAULT_PLAN_CODE")
    plans_config_path: str = Field(
        default=str(PLATFORM_ROOT / "automation" / "helm" / "lago-plans.json"),
        alias="PLANS_CONFIG_PATH",
    )

    kafka_enabled: bool = Field(default=False, alias="KAFKA_ENABLED")
    kafka_bootstrap_servers: str = Field(
        default="localhost:9092", alias="KAFKA_BOOTSTRAP_SERVERS"
    )
    kafka_security_protocol: str = Field(
        default="SASL_PLAINTEXT", alias="KAFKA_SECURITY_PROTOCOL"
    )
    kafka_sasl_mechanism: str = Field(
        default="SCRAM-SHA-256", alias="KAFKA_SASL_MECHANISM"
    )
    kafka_username: str = Field(default="", alias="KAFKA_USERNAME")
    kafka_password: str = Field(default="", alias="KAFKA_PASSWORD")
    kafka_topics: str = Field(
        default="am.identity.events.v1",
        alias="KAFKA_TOPICS",
    )

    referral_share_base_url: str = Field(
        default="https://asrax.in/download",
        alias="REFERRAL_SHARE_BASE_URL",
    )
    referral_lifetime_cap: int = Field(default=12, alias="REFERRAL_LIFETIME_CAP")
    referral_daily_cap: int = Field(default=3, alias="REFERRAL_DAILY_CAP")

    trial_grant_delay_hours: float = Field(
        default=24.0, alias="TRIAL_GRANT_DELAY_HOURS"
    )
    referral_reward_delay_hours: float = Field(
        default=24.0, alias="REFERRAL_REWARD_DELAY_HOURS"
    )
    grant_poller_enabled: bool = Field(default=True, alias="GRANT_POLLER_ENABLED")
    grant_poller_interval_seconds: int = Field(
        default=45, alias="GRANT_POLLER_INTERVAL_SECONDS"
    )

    model_config = SettingsConfigDict(
        env_file=(str(PLATFORM_ROOT / ".env"), str(PLATFORM_ROOT / ".secrets.env")),
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def effective_postgres_host(self) -> str:
        if self.subscription_postgres_host:
            return self.subscription_postgres_host
        return self.postgres_host

    @property
    def effective_postgres_port(self) -> int:
        if self.subscription_postgres_port is not None:
            return self.subscription_postgres_port
        return self.postgres_port

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.db_user}:{self.db_password}"
            f"@{self.effective_postgres_host}:{self.effective_postgres_port}/{self.db_name}"
        )

    @property
    def engine_pool_kwargs(self) -> dict[str, float | int]:
        return {
            "pool_size": self.db_pool_size,
            "max_overflow": self.db_max_overflow,
            "pool_timeout": self.db_pool_timeout,
            "pool_recycle": self.db_pool_recycle,
        }

    @property
    def engine_connect_args(self) -> dict[str, bool]:
        return {"ssl": self.postgres_ssl}


@lru_cache(maxsize=1)
def get_settings() -> SubscriptionSettings:
    return SubscriptionSettings()
