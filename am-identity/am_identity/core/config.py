from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class IdentitySettings(BaseSettings):
    app_name: str = Field(default="am-identity", alias="APP_NAME")
    app_env: str = Field(default="dev", alias="APP_ENV")
    app_port: int = Field(default=8080, alias="APP_PORT")

    keycloak_url: str = Field(..., alias="KEYCLOAK_URL")
    keycloak_realm: str = Field(..., alias="KEYCLOAK_REALM")
    keycloak_admin_user: str = Field(..., alias="KEYCLOAK_ADMIN_USER")
    keycloak_admin_password: str = Field(..., alias="KEYCLOAK_ADMIN_PASSWORD")

    oidc_token_url: str = Field(..., alias="OIDC_TOKEN_URL")
    oidc_issuer: str = Field(..., alias="OIDC_ISSUER")
    oidc_jwks_url: str = Field(..., alias="OIDC_JWKS_URL")

    identity_client_id: str = Field(
        default="am-identity-service", alias="AM_IDENTITY_CLIENT_ID"
    )
    identity_client_secret: str = Field(..., alias="AM_IDENTITY_CLIENT_SECRET")
    web_client_id: str = Field(default="am-web-client", alias="AM_WEB_CLIENT_ID")
    android_client_id: str = Field(
        default="am-android-client", alias="AM_ANDROID_CLIENT_ID"
    )
    ios_client_id: str = Field(default="am-ios-client", alias="AM_IOS_CLIENT_ID")
    google_idp_alias: str = Field(default="google", alias="GOOGLE_IDP_ALIAS")
    google_client_id: str = Field(..., alias="GOOGLE_CLIENT_ID")
    apple_client_id: str = Field(
        default="com.asrax.aminvestment", alias="APPLE_CLIENT_ID"
    )
    google_state_ttl_seconds: int = Field(default=300, alias="GOOGLE_STATE_TTL_SECONDS")
    # Host allowlist — set per env in Vault (ALLOWED_GOOGLE_REDIRECT_URIS). No code defaults.
    allowed_google_redirect_uris: str = Field(..., alias="ALLOWED_GOOGLE_REDIRECT_URIS")
    allowed_redirect_uris: str = Field(default="", alias="ALLOWED_REDIRECT_URIS")
    allowed_idp_providers: str = Field(
        default="google", alias="ALLOWED_IDP_PROVIDERS"
    )
    handoff_ttl_seconds: int = Field(default=60, alias="HANDOFF_TTL_SECONDS")

    service_token_ttl: int = Field(default=300, alias="SERVICE_TOKEN_TTL")

    verify_ssl: bool = Field(default=True, alias="IDENTITY_VERIFY_SSL")

    # Branded auth mail / UI links — set per env in Vault (AUTH_UI_BASE_URL). No code default.
    auth_ui_base_url: str = Field(..., alias="AUTH_UI_BASE_URL")
    auth_email_token_secret: str = Field(default="", alias="AUTH_EMAIL_TOKEN_SECRET")
    auth_email_token_ttl_seconds: int = Field(
        default=43200, alias="AUTH_EMAIL_TOKEN_TTL_SECONDS"
    )
    # Prefer SMTP_*; KEYCLOAK_SMTP_* accepted via env aliases in vault sync.
    smtp_host: str = Field(default="", alias="SMTP_HOST")
    smtp_port: int = Field(default=465, alias="SMTP_PORT")
    smtp_user: str = Field(default="", alias="SMTP_USER")
    smtp_password: str = Field(default="", alias="SMTP_PASSWORD")
    smtp_from: str = Field(default="", alias="SMTP_FROM")
    smtp_from_display_name: str = Field(
        default="Asrax Accounts", alias="SMTP_FROM_DISPLAY_NAME"
    )
    smtp_ssl: bool = Field(default=True, alias="SMTP_SSL")
    smtp_starttls: bool = Field(default=False, alias="SMTP_STARTTLS")

    kafka_enabled: bool = Field(default=False, alias="KAFKA_ENABLED")
    kafka_bootstrap_servers: str = Field(
        default="kafka.infra.svc.cluster.local:9092", alias="KAFKA_BOOTSTRAP_SERVERS"
    )
    kafka_security_protocol: str = Field(
        default="SASL_PLAINTEXT", alias="KAFKA_SECURITY_PROTOCOL"
    )
    kafka_sasl_mechanism: str = Field(
        default="SCRAM-SHA-256", alias="KAFKA_SASL_MECHANISM"
    )
    kafka_username: str = Field(default="", alias="KAFKA_USERNAME")
    kafka_password: str = Field(default="", alias="KAFKA_PASSWORD")

    # AI-tool (MCP) sign-in. Required outside dev/test; without them only the OAuth
    # endpoints answer 503. The database is the existing shared one, own schema.
    identity_database_url: str = Field(default="", alias="IDENTITY_DATABASE_URL")
    mcp_token_encryption_key: str = Field(default="", alias="MCP_TOKEN_ENCRYPTION_KEY")
    mcp_token_pepper: str = Field(default="", alias="MCP_TOKEN_PEPPER")
    mcp_allowed_resources: str = Field(default="", alias="MCP_ALLOWED_RESOURCES")
    redis_url: str = Field(default="", alias="REDIS_URL")
    mcp_client_id: str = Field(default="am-mcp", alias="MCP_CLIENT_ID")
    mcp_client_secret: str = Field(default="", alias="MCP_CLIENT_SECRET")

    # Marketing acquisition → n8n → Google Sheets (empty until wired in Vault).
    acquisition_webhook_url: str = Field(default="", alias="ACQUISITION_WEBHOOK_URL")

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )

    def resolved_smtp(self) -> dict[str, object]:
        """Merge SMTP_* with KEYCLOAK_SMTP_* fallbacks from the environment."""
        import os

        def pick(primary: str, fallback: str, default: str = "") -> str:
            return (os.getenv(primary) or os.getenv(fallback) or default).strip()

        host = pick("SMTP_HOST", "KEYCLOAK_SMTP_HOST", self.smtp_host)
        user = pick("SMTP_USER", "KEYCLOAK_SMTP_USER", self.smtp_user)
        password = pick("SMTP_PASSWORD", "KEYCLOAK_SMTP_PASSWORD", self.smtp_password)
        from_addr = pick("SMTP_FROM", "KEYCLOAK_SMTP_FROM", self.smtp_from or user)
        display = pick(
            "SMTP_FROM_DISPLAY_NAME",
            "KEYCLOAK_SMTP_FROM_DISPLAY_NAME",
            self.smtp_from_display_name,
        )
        port_raw = pick("SMTP_PORT", "KEYCLOAK_SMTP_PORT", str(self.smtp_port))
        ssl_raw = pick(
            "SMTP_SSL", "KEYCLOAK_SMTP_SSL", "true" if self.smtp_ssl else "false"
        )
        starttls_raw = pick(
            "SMTP_STARTTLS",
            "KEYCLOAK_SMTP_STARTTLS",
            "true" if self.smtp_starttls else "false",
        )
        return {
            "host": host,
            "port": int(port_raw or 465),
            "user": user,
            "password": password,
            "from_addr": from_addr,
            "from_display_name": display or "Asrax Accounts",
            "ssl": ssl_raw.lower() in ("1", "true", "yes"),
            "starttls": starttls_raw.lower() in ("1", "true", "yes"),
        }


@lru_cache(maxsize=1)
def get_settings() -> IdentitySettings:
    return IdentitySettings()
