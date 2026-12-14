from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

os.environ.setdefault("KEYCLOAK_URL", "http://localhost/auth")
os.environ.setdefault("KEYCLOAK_REALM", "am-realm")
os.environ.setdefault("KEYCLOAK_ADMIN_USER", "admin")
os.environ.setdefault("KEYCLOAK_ADMIN_PASSWORD", "secret")
os.environ.setdefault("OIDC_TOKEN_URL", "http://localhost/auth/realms/am-realm/protocol/openid-connect/token")
os.environ.setdefault("OIDC_ISSUER", "http://localhost/auth/realms/am-realm")
os.environ.setdefault("OIDC_JWKS_URL", "http://localhost/auth/realms/am-realm/protocol/openid-connect/certs")
os.environ.setdefault("AM_IDENTITY_CLIENT_SECRET", "test-secret")
os.environ.setdefault("GOOGLE_CLIENT_ID", "test-google-client")
os.environ.setdefault("ALLOWED_GOOGLE_REDIRECT_URIS", "http://localhost/callback")
os.environ.setdefault("AUTH_UI_BASE_URL", "http://localhost:9000")
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("KAFKA_ENABLED", "false")

from conftest_mcp import sign_in_as  # noqa: E402,F401
