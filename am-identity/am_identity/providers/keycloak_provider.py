from __future__ import annotations

import ast
import json
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import HTTPException, status
from jwt import InvalidTokenError, PyJWKClient, PyJWKClientConnectionError

from am_identity.core.config import IdentitySettings
from am_identity.core.kafka import (
    ATTR_ACQUISITION_SOURCE,
    ATTR_ACQUISITION_SOURCE_DETAIL,
    ATTR_DEVICE_ID,
    ATTR_EMAIL_VERIFIED_EVENT,
    ATTR_REFERRAL_CODE,
    ATTR_USER_REGISTERED_EVENT,
    normalize_optional_str,
    normalize_referral_code,
    publish_email_verified,
    publish_user_registered,
)
from am_identity.email.smtp_client import SmtpNotConfiguredError, send_auth_email
from am_identity.email.templates import build_reset_password, build_welcome_verify_email
from am_identity.email.tokens import (
    AuthMailTokenError,
    mint_auth_mail_token,
    mint_short_code,
    verify_auth_mail_token,
)
from am_identity.providers.interface import IIdentityProvider
from am_identity.schemas.auth import RegisterRequest

# Required for /userinfo and OIDC profile claims (without openid, userinfo returns 403).
_OIDC_USER_SCOPES = "openid profile email"
logger = logging.getLogger(__name__)
_GOOGLE_ISSUER = "https://accounts.google.com"
_GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
_APPLE_ISSUER = "https://appleid.apple.com"
_APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
_VERIFY_JTI_ATTR = "asraxVerifyJti"
_RESET_JTI_ATTR = "asraxResetJti"
_VERIFY_CODE_ATTR = "asraxVerifyCode"
_RESET_CODE_ATTR = "asraxResetCode"
_VERIFY_TOKEN_ATTR = "asraxVerifyToken"
_RESET_TOKEN_ATTR = "asraxResetToken"
_AUTH_MAIL_PROFILE_ATTRS = (
    _VERIFY_JTI_ATTR,
    _RESET_JTI_ATTR,
    _VERIFY_CODE_ATTR,
    _RESET_CODE_ATTR,
    _VERIFY_TOKEN_ATTR,
    _RESET_TOKEN_ATTR,
    ATTR_REFERRAL_CODE,
    ATTR_DEVICE_ID,
    ATTR_USER_REGISTERED_EVENT,
    ATTR_EMAIL_VERIFIED_EVENT,
)
_JWKS_REQUEST_HEADERS = {
    "User-Agent": "am-identity-service/1.0",
    "Accept": "application/json",
}


def _parse_settings_attribute(attributes: dict[str, Any] | None) -> dict[str, Any]:
    """Read user settings stored in Keycloak multivalued `settings` attribute."""
    if not attributes:
        return {}
    raw = attributes.get("settings")
    if not raw:
        return {}
    value: Any = raw[0] if isinstance(raw, list) and raw else raw
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        pass
    try:
        parsed = ast.literal_eval(value)
        return parsed if isinstance(parsed, dict) else {}
    except (SyntaxError, ValueError):
        return {}


class KeycloakIdentityProvider(IIdentityProvider):
    def __init__(self, settings: IdentitySettings):
        self.settings = settings
        keycloak_base = settings.keycloak_url.rstrip("/")
        self._openid_base = (
            f"{keycloak_base}/realms/{settings.keycloak_realm}/protocol/openid-connect"
        )
        # Master-realm token endpoint (admin-cli); not the am-realm OIDC_TOKEN_URL.
        self._admin_token_url = (
            f"{keycloak_base}/realms/master/protocol/openid-connect/token"
        )
        self._admin_users_url = (
            f"{keycloak_base}/admin/realms/{settings.keycloak_realm}/users"
        )
        self._admin_roles_url = (
            f"{keycloak_base}/admin/realms/{settings.keycloak_realm}/roles"
        )
        self._admin_sessions_url = (
            f"{keycloak_base}/admin/realms/{settings.keycloak_realm}/sessions"
        )
        self._auth_url = f"{self._openid_base}/auth"
        self._session_timeout = 20.0
        self._http_headers = {
            "User-Agent": "am-identity-service/1.0",
            "Accept": "application/json",
        }
        self._google_states: dict[str, dict[str, Any]] = {}
        self._handoff_codes: dict[str, dict[str, Any]] = {}
        self.client = httpx.AsyncClient(
            timeout=self._session_timeout, verify=settings.verify_ssl
        )
        raw_redirects = ",".join(
            p for p in (settings.allowed_google_redirect_uris, settings.allowed_redirect_uris) if p
        )
        self._allowed_redirect_uris = {
            uri.strip()
            for uri in raw_redirects.split(",")
            if uri.strip()
        }
        self._allowed_idp_providers = {
            p.strip().lower()
            for p in settings.allowed_idp_providers.split(",")
            if p.strip()
        }
        self._allowed_idp_providers.add(settings.google_idp_alias.strip().lower())
        if not self._allowed_redirect_uris:
            raise ValueError(
                "ALLOWED_GOOGLE_REDIRECT_URIS is empty — set via Vault for this environment"
            )
        self._settings_profile_ready = False
        self._auth_mail_profile_ready = False
        self._user_profile_url = (
            f"{keycloak_base}/admin/realms/{settings.keycloak_realm}/users/profile"
        )
        self._google_jwk_client = PyJWKClient(
            _GOOGLE_JWKS_URL,
            headers=_JWKS_REQUEST_HEADERS,
            cache_jwk_set=True,
            lifespan=300,
        )
        self._apple_jwk_client = PyJWKClient(
            _APPLE_JWKS_URL,
            headers=_JWKS_REQUEST_HEADERS,
            cache_jwk_set=True,
            lifespan=300,
        )

    def _validate_google_id_token(self, id_token: str) -> dict[str, Any]:
        try:
            signing_key = self._google_jwk_client.get_signing_key_from_jwt(id_token).key
            claims = jwt.decode(
                id_token,
                signing_key,
                algorithms=["RS256"],
                audience=self.settings.google_client_id,
                issuer=_GOOGLE_ISSUER,
            )
        except PyJWKClientConnectionError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Unable to fetch Google JWKS signing keys: {exc}",
            ) from exc
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid Google ID token: {exc}",
            ) from exc

        email = claims.get("email")
        if not email or not claims.get("email_verified", False):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Google account email is missing or not verified",
            )
        return claims

    async def _find_user_by_email(
        self, email: str, admin_token: str
    ) -> dict[str, Any] | None:
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                self._admin_users_url,
                params={"email": email, "exact": "true"},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Failed to search Keycloak users: {response.text}",
            )
        users = response.json()
        return users[0] if users else None

    async def _ensure_google_user(
        self,
        claims: dict[str, Any],
        *,
        referral_code: str | None = None,
        device_id: str | None = None,
    ) -> tuple[str, bool]:
        """Provision/link Google user. Returns (user_id, created_new)."""
        email = str(claims["email"])
        google_sub = str(claims["sub"])
        admin_token = await self._get_admin_access_token()
        existing = await self._find_user_by_email(email, admin_token)
        created_new = existing is None
        code = normalize_referral_code(referral_code)
        device = normalize_optional_str(device_id)
        if existing is None:
            payload: dict[str, Any] = {
                "username": email,
                "email": email,
                "enabled": True,
                "emailVerified": True,
                "firstName": claims.get("given_name") or claims.get("name") or email,
                "lastName": claims.get("family_name") or "",
            }
            attrs: dict[str, list[str]] = {}
            if code:
                attrs[ATTR_REFERRAL_CODE] = [code]
            if device:
                attrs[ATTR_DEVICE_ID] = [device]
            if attrs:
                payload["attributes"] = attrs
            async with httpx.AsyncClient(
                timeout=self._session_timeout, verify=self.settings.verify_ssl
            ) as client:
                response = await client.post(
                    self._admin_users_url,
                    json=payload,
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
            if response.status_code not in (201, 204):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Failed to provision Google user: {response.text}",
                )
            existing = await self._find_user_by_email(email, admin_token)
            if existing is None:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Google user was created but could not be loaded from Keycloak",
                )

        user_id = existing["id"]
        federated_url = (
            f"{self._admin_users_url}/{user_id}/federated-identity/"
            f"{self.settings.google_idp_alias}"
        )
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            link_response = await client.post(
                federated_url,
                json={
                    "identityProvider": self.settings.google_idp_alias,
                    "userId": google_sub,
                    "userName": email,
                },
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        if link_response.status_code >= 400 and link_response.status_code != 409:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to link Google identity: {link_response.text}",
            )
        return user_id, created_new

    async def _store_signup_attribution(
        self,
        user_id: str,
        *,
        referral_code: str | None,
        device_id: str | None,
    ) -> tuple[str | None, str | None]:
        code = normalize_referral_code(referral_code)
        device = normalize_optional_str(device_id)
        updates: dict[str, str | None] = {}
        if code is not None:
            updates[ATTR_REFERRAL_CODE] = code
        if device is not None:
            updates[ATTR_DEVICE_ID] = device
        if updates:
            await self._set_user_attrs(user_id, updates)
        return code, device

    async def _signup_attrs_for_user(
        self, user_id: str
    ) -> tuple[str | None, str | None, str | None]:
        """Return (email, referral_code, device_id) from Keycloak user."""
        admin_token = await self._get_admin_access_token()
        user = await self._get_raw_user(user_id, admin_token)
        email = user.get("email") or user.get("username") or ""
        return (
            str(email) if email else "",
            self._attr_first(user, ATTR_REFERRAL_CODE),
            self._attr_first(user, ATTR_DEVICE_ID),
        )

    async def _emit_user_registered(
        self,
        *,
        user_id: str,
        email: str,
        referral_code: str | None,
        device_id: str | None,
    ) -> bool:
        """Publish user_registered at most once per user. Returns True if published."""
        admin_token = await self._get_admin_access_token()
        user = await self._get_raw_user(user_id, admin_token)
        if self._attr_first(user, ATTR_USER_REGISTERED_EVENT) == "1":
            return False
        try:
            await publish_user_registered(
                user_id=user_id,
                email=email,
                referral_code=referral_code,
                device_id=device_id,
            )
        except Exception:
            logger.exception(
                "failed_to_publish_user_registered user_id=%s", user_id
            )
            return False
        try:
            await self._set_user_attrs(user_id, {ATTR_USER_REGISTERED_EVENT: "1"})
        except Exception:
            logger.exception(
                "failed_to_persist_user_registered_event_flag user_id=%s", user_id
            )
        return True

    async def _emit_email_verified_once(
        self,
        *,
        user_id: str,
        email: str | None = None,
        referral_code: str | None = None,
        device_id: str | None = None,
    ) -> bool:
        """Publish email_verified at most once per user. Returns True if published."""
        admin_token = await self._get_admin_access_token()
        user = await self._get_raw_user(user_id, admin_token)
        if self._attr_first(user, ATTR_EMAIL_VERIFIED_EVENT) == "1":
            return False
        resolved_email = email or user.get("email") or user.get("username") or ""
        code = (
            referral_code
            if referral_code is not None
            else self._attr_first(user, ATTR_REFERRAL_CODE)
        )
        device = (
            device_id
            if device_id is not None
            else self._attr_first(user, ATTR_DEVICE_ID)
        )
        try:
            await publish_email_verified(
                user_id=user_id,
                email=str(resolved_email),
                referral_code=code,
                device_id=device,
            )
        except Exception:
            logger.exception(
                "failed_to_publish_email_verified user_id=%s", user_id
            )
            return False
        try:
            await self._set_user_attrs(user_id, {ATTR_EMAIL_VERIFIED_EVENT: "1"})
        except Exception:
            logger.exception(
                "failed_to_persist_email_verified_event_flag user_id=%s", user_id
            )
        return True

    async def _maybe_capture_broker_google_signup(
        self,
        tokens: dict[str, Any],
        *,
        referral_code: str | None,
        device_id: str | None,
    ) -> None:
        """Best-effort lifecycle events for Keycloak Google broker first login."""
        access_token = tokens.get("access_token")
        if not access_token:
            return
        info = await self.get_current_user_info(access_token)
        user_id = info.get("sub")
        if not user_id:
            return
        email = str(info.get("email") or "")
        code = normalize_referral_code(referral_code)
        device = normalize_optional_str(device_id)
        if code or device:
            await self._store_signup_attribution(
                user_id, referral_code=code, device_id=device
            )
        await self._emit_user_registered(
            user_id=user_id,
            email=email,
            referral_code=code,
            device_id=device,
        )
        email_verified = bool(
            info.get("email_verified") or info.get("emailVerified")
        )
        if email_verified:
            await self._emit_email_verified_once(
                user_id=user_id,
                email=email,
                referral_code=code,
                device_id=device,
            )

    async def _issue_tokens_for_user(self, user_id: str) -> dict[str, Any]:
        return await self._request_token(
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "client_id": self.settings.identity_client_id,
                "client_secret": self.settings.identity_client_secret,
                "requested_subject": user_id,
                "scope": _OIDC_USER_SCOPES,
            }
        )

    async def issue_user_session_tokens(self, user_id: str) -> dict[str, Any]:
        return await self._issue_tokens_for_user(user_id)

    async def _request_token(self, data: dict[str, str]) -> dict[str, Any]:
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.post(self.settings.oidc_token_url, data=data)
        if response.status_code >= 400:
            body = response.text
            if "unauthorized_client" in body and "direct access" in body.lower():
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=(
                        f"Client '{data.get('client_id')}' cannot use password login. "
                        "Enable direct access grants on am-identity-service in Keycloak "
                        "(npm run infra:tf:apply). Keycloak response: "
                        f"{body}"
                    ),
                )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Token request failed: {body}",
            )
        return response.json()

    def _resolve_oauth_client(
        self, *, platform: str | None = None, client_id: str | None = None
    ) -> tuple[str, str | None]:
        resolved = client_id
        if resolved is None and platform == "android":
            resolved = self.settings.android_client_id
        elif resolved is None and platform == "ios":
            resolved = self.settings.ios_client_id
        elif resolved is None and platform == "web":
            resolved = self.settings.web_client_id

        public_clients = {
            self.settings.web_client_id,
            self.settings.android_client_id,
            self.settings.ios_client_id,
        }
        if resolved in public_clients:
            return resolved, None
        return self.settings.identity_client_id, self.settings.identity_client_secret

    def _token_form(
        self,
        *,
        grant_type: str,
        platform: str | None = None,
        client_id: str | None = None,
        refresh_token: str | None = None,
        username: str | None = None,
        password: str | None = None,
    ) -> dict[str, str]:
        oauth_client_id, oauth_secret = self._resolve_oauth_client(
            platform=platform, client_id=client_id
        )
        form: dict[str, str] = {
            "grant_type": grant_type,
            "client_id": oauth_client_id,
            "scope": _OIDC_USER_SCOPES,
        }
        if oauth_secret:
            form["client_secret"] = oauth_secret
        if refresh_token:
            form["refresh_token"] = refresh_token
        if username:
            form["username"] = username
        if password:
            form["password"] = password
        return form

    async def _get_admin_access_token(self) -> str:
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.post(
                self._admin_token_url,
                data={
                    "grant_type": "password",
                    "client_id": "admin-cli",
                    "username": self.settings.keycloak_admin_user,
                    "password": self.settings.keycloak_admin_password,
                },
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Keycloak master admin login failed. "
                    "Check KEYCLOAK_ADMIN_USER and KEYCLOAK_ADMIN_PASSWORD "
                    f"(token URL: {self._admin_token_url}). "
                    f"Keycloak response: {response.text}"
                ),
            )
        return response.json()["access_token"]

    async def create_user(self, payload: RegisterRequest) -> dict[str, Any]:
        admin_token = await self._get_admin_access_token()
        code = normalize_referral_code(payload.referral_code)
        device = normalize_optional_str(payload.device_id)
        req: dict[str, Any] = {
            "username": payload.email,
            "email": payload.email,
            "enabled": True,
            "emailVerified": False,
            "requiredActions": ["VERIFY_EMAIL"],
            "firstName": payload.first_name,
            "lastName": payload.last_name,
            "credentials": [
                {"type": "password", "value": payload.password, "temporary": False}
            ],
        }
        attrs: dict[str, list[str]] = {}
        if payload.phone:
            attrs["phone"] = [payload.phone]
        if code:
            attrs[ATTR_REFERRAL_CODE] = [code]
        if device:
            attrs[ATTR_DEVICE_ID] = [device]
        if attrs:
            req["attributes"] = attrs
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.post(
                self._admin_users_url,
                json=req,
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        if response.status_code not in (201, 204):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Create user failed: {response.text}",
            )
        user_id = None
        location = response.headers.get("Location") or response.headers.get("location")
        if location and "/" in location:
            user_id = location.rstrip("/").split("/")[-1]
        if not user_id:
            found = await self._find_user_by_email(payload.email, admin_token)
            user_id = found.get("id") if found else None
        email_sent = False
        email_error: str | None = None
        if user_id:
            # Ensure profile attrs exist + re-apply if Keycloak dropped unknowns.
            if code or device:
                try:
                    await self._store_signup_attribution(
                        user_id, referral_code=code, device_id=device
                    )
                except Exception:
                    logger.exception(
                        "failed_to_persist_signup_attribution user_id=%s", user_id
                    )
            await self._emit_user_registered(
                user_id=user_id,
                email=str(payload.email),
                referral_code=code,
                device_id=device,
            )
            try:
                await self.send_verify_email(user_id)
                email_sent = True
            except HTTPException as exc:
                # User is created; mail failure should not undo registration —
                # but surface it so UI/ops know SMTP/config failed.
                email_error = str(exc.detail)
                logger.warning(
                    "verify_email_failed_after_create user_id=%s email=%s detail=%s",
                    user_id,
                    payload.email,
                    email_error,
                )
        message = (
            "Account created. Check your email to verify your Asrax account "
            "before signing in."
            if email_sent
            else (
                "Account created, but we could not send the verification email. "
                "Use Resend on the next screen or contact support."
            )
        )
        return {
            "status": "created",
            "email": payload.email,
            "id": user_id,
            "pending": ["verify_email"],
            "email_sent": email_sent,
            "email_error": email_error,
            "message": message,
        }

    async def authenticate(
        self, username: str, password: str, platform: str | None = None
    ) -> dict[str, Any]:
        try:
            return await self._request_token(
                self._token_form(
                    grant_type="password",
                    platform=platform,
                    username=username,
                    password=password,
                )
            )
        except HTTPException as exc:
            detail = str(exc.detail).lower()
            if (
                "not fully set up" in detail
                or "account is not fully" in detail
                or ("verify" in detail and "email" in detail)
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        "Please verify your email before signing in. "
                        "Check your inbox for the Asrax welcome message, "
                        "or use resend verification."
                    ),
                ) from exc
            raise

    async def authenticate_otp(self, username: str, otp: str) -> dict[str, Any]:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="OTP login route is scaffolded but provider flow is not implemented yet.",
        )

    async def refresh_token(
        self, refresh_token: str, client_id: str | None = None
    ) -> dict[str, Any]:
        return await self._request_token(
            self._token_form(
                grant_type="refresh_token",
                client_id=client_id,
                refresh_token=refresh_token,
            )
        )

    async def revoke_token(
        self, refresh_token: str, client_id: str | None = None
    ) -> None:
        oauth_client_id, oauth_secret = self._resolve_oauth_client(client_id=client_id)
        logout_url = f"{self._openid_base}/logout"
        payload: dict[str, str] = {
            "client_id": oauth_client_id,
            "refresh_token": refresh_token,
        }
        if oauth_secret:
            payload["client_secret"] = oauth_secret
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.post(logout_url, data=payload)
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Logout failed: {response.text}",
            )

    async def get_current_user_info(self, access_token: str) -> dict[str, Any]:
        url = f"{self._openid_base}/userinfo"
        headers = {**self._http_headers, "Authorization": f"Bearer {access_token}"}
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(url, headers=headers)
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=(
                    f"User info failed (HTTP {response.status_code}): "
                    f"{response.text or 'empty body'}. "
                    "Log in again so the access token includes the openid scope."
                ),
            )
        user_info = response.json()
        user_info["roles"] = user_info.get("roles", [])
        return user_info

    async def _ensure_settings_profile_attribute(self) -> None:
        """Register `settings` on the realm user profile (Keycloak drops unknown attrs otherwise)."""
        if self._settings_profile_ready:
            return
        admin_token = await self._get_admin_access_token()
        headers = {**self._http_headers, "Authorization": f"Bearer {admin_token}"}
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(self._user_profile_url, headers=headers)
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Failed to load realm user profile: {response.text}",
            )
        profile = response.json()
        names = {attr.get("name") for attr in profile.get("attributes", [])}
        updated = False
        for attr_name, display in [
            ("settings", "User Settings"),
            ("account_status", "Account Status"),
            ("deletion_requested_at", "Deletion Requested At"),
            ("deletion_feedback", "Deletion Feedback"),
            ("acquisition_source", "Acquisition Source"),
            ("acquisition_source_detail", "Acquisition Source Detail"),
        ]:
            if attr_name not in names:
                profile.setdefault("attributes", []).append(
                    {
                        "name": attr_name,
                        "displayName": display,
                        "multivalued": False,
                        "group": "user-metadata",
                        "permissions": {
                            "view": ["admin", "user"],
                            "edit": ["admin", "user"],
                        },
                    }
                )
                updated = True
        if updated:
            async with httpx.AsyncClient(
                timeout=self._session_timeout, verify=self.settings.verify_ssl
            ) as client:
                put_response = await client.put(
                    self._user_profile_url,
                    json=profile,
                    headers=headers,
                )
            if put_response.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=f"Failed to register user profile attributes: {put_response.text}",
                )
        self._settings_profile_ready = True

    async def get_user_settings(self, user_id: str) -> dict[str, Any]:
        await self._ensure_settings_profile_attribute()
        admin_token = await self._get_admin_access_token()
        user_url = f"{self._admin_users_url}/{user_id}"
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                user_url,
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User not found: {user_id}",
            )
        return _parse_settings_attribute(response.json().get("attributes"))

    async def update_user_settings(
        self, user_id: str, settings: dict[str, Any]
    ) -> dict[str, Any]:
        await self._ensure_settings_profile_attribute()
        admin_token = await self._get_admin_access_token()
        user_url = f"{self._admin_users_url}/{user_id}"
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            get_response = await client.get(
                user_url, headers={"Authorization": f"Bearer {admin_token}"}
            )
            if get_response.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"User not found: {user_id}",
                )
            user = get_response.json()
            attrs = user.get("attributes") or {}
            attrs["settings"] = [json.dumps(settings)]
            user["attributes"] = attrs
            put_response = await client.put(
                user_url,
                json=user,
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        if put_response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Update settings failed: {put_response.text}",
            )
        saved = await self.get_user_settings(user_id)
        if not saved and settings:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "Settings were not persisted in Keycloak. "
                    "Ensure realm user profile includes the `settings` attribute "
                    "(npm run infra:tf:apply)."
                ),
            )
        return {"sub": user_id, "settings": saved}

    async def _load_admin_user(self, user_id: str) -> dict[str, Any]:
        admin_token = await self._get_admin_access_token()
        user_url = f"{self._admin_users_url}/{user_id}"
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                user_url,
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User not found: {user_id}",
            )
        return response.json()

    async def set_user_attributes(
        self, user_id: str, attributes: dict[str, Any]
    ) -> None:
        """Merge string attributes onto the Keycloak user (values stored as lists)."""
        await self._ensure_settings_profile_attribute()
        admin_token = await self._get_admin_access_token()
        user_url = f"{self._admin_users_url}/{user_id}"
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            get_response = await client.get(
                user_url, headers={"Authorization": f"Bearer {admin_token}"}
            )
            if get_response.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"User not found: {user_id}",
                )
            user = get_response.json()
            attrs = dict(user.get("attributes") or {})
            for key, value in attributes.items():
                if value is None:
                    attrs.pop(key, None)
                elif isinstance(value, list):
                    attrs[key] = [str(v) for v in value]
                else:
                    attrs[key] = [str(value)]
            user["attributes"] = attrs
            put_response = await client.put(
                user_url,
                json=user,
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        if put_response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Update attributes failed: {put_response.text}",
            )

    async def is_user_deletion_pending(self, user_id: str) -> bool:
        user = await self._load_admin_user(user_id)
        return self._attr_first(user, "account_status") == "pending_deletion"

    async def restore_user_account(self, user_id: str) -> bool:
        if not await self.is_user_deletion_pending(user_id):
            return False
        await self.set_user_attributes(
            user_id,
            {
                "account_status": "active",
                "deletion_requested_at": None,
                "deletion_feedback": None,
            },
        )
        return True

    async def get_acquisition(self, user_id: str) -> dict[str, str | None]:
        await self._ensure_settings_profile_attribute()
        user = await self._load_admin_user(user_id)
        return {
            "acquisition_source": self._attr_first(user, ATTR_ACQUISITION_SOURCE),
            "acquisition_source_detail": self._attr_first(
                user, ATTR_ACQUISITION_SOURCE_DETAIL
            ),
            "referral_code": self._attr_first(user, ATTR_REFERRAL_CODE),
            "email": user.get("email"),
        }

    async def set_acquisition_once(
        self,
        user_id: str,
        *,
        acquisition_source: str,
        acquisition_source_detail: str | None = None,
        platform: str | None = None,
    ) -> dict[str, str | None]:
        """Set acquisition channel once; reject if already set. Fires marketing webhook."""
        await self._ensure_settings_profile_attribute()
        current = await self.get_acquisition(user_id)
        if current.get("acquisition_source"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="acquisition_source is already set",
            )
        attrs: dict[str, Any] = {ATTR_ACQUISITION_SOURCE: acquisition_source}
        if acquisition_source_detail:
            attrs[ATTR_ACQUISITION_SOURCE_DETAIL] = acquisition_source_detail
        else:
            attrs[ATTR_ACQUISITION_SOURCE_DETAIL] = None
        await self.set_user_attributes(user_id, attrs)
        saved = await self.get_acquisition(user_id)
        await self._emit_acquisition_webhook(
            user_id=user_id,
            email=saved.get("email"),
            acquisition_source=acquisition_source,
            acquisition_source_detail=acquisition_source_detail,
            platform=platform,
            referral_code=saved.get("referral_code"),
        )
        return saved

    async def _emit_acquisition_webhook(
        self,
        *,
        user_id: str,
        email: str | None,
        acquisition_source: str,
        acquisition_source_detail: str | None,
        platform: str | None,
        referral_code: str | None,
    ) -> None:
        url = (self.settings.acquisition_webhook_url or "").strip()
        if not url:
            logger.info(
                "acquisition_webhook_skipped user_id=%s (ACQUISITION_WEBHOOK_URL empty)",
                user_id,
            )
            return
        payload = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "user_id": user_id,
            "email": email or "",
            "acquisition_source": acquisition_source,
            "acquisition_source_detail": acquisition_source_detail or "",
            "platform": platform or "",
            "referral_code": referral_code or "",
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._session_timeout, verify=self.settings.verify_ssl
            ) as client:
                response = await client.post(url, json=payload)
            if response.status_code >= 400:
                logger.warning(
                    "acquisition_webhook_failed user_id=%s status=%s body=%s",
                    user_id,
                    response.status_code,
                    response.text[:300],
                )
        except Exception:
            logger.exception("acquisition_webhook_error user_id=%s", user_id)

    async def issue_service_token(self, audience: str | None = None) -> dict[str, Any]:
        data = {
            "grant_type": "client_credentials",
            "client_id": self.settings.identity_client_id,
            "client_secret": self.settings.identity_client_secret,
        }
        if audience:
            data["audience"] = audience
        return await self._request_token(data)

    def _validate_redirect_uri(self, redirect_uri: str) -> None:
        if any(
            redirect_uri == allowed or redirect_uri.startswith(f"{allowed.rstrip('/')}/")
            for allowed in self._allowed_redirect_uris
        ):
            return
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Redirect URI is not allowed: {redirect_uri}",
        )

    def _cleanup_expired_states(self) -> None:
        now = time.time()
        expired_keys = [
            k for k, entry in self._google_states.items() if entry.get("expires_at", 0) <= now
        ]
        for key in expired_keys:
            self._google_states.pop(key, None)

    def _resolve_idp_alias(self, provider_name: str) -> str:
        alias = str(provider_name or "").strip().lower()
        if not alias or alias not in self._allowed_idp_providers:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported identity provider: {provider_name}",
            )
        return alias

    def _cleanup_expired_handoffs(self) -> None:
        now = time.time()
        expired = [k for k, v in self._handoff_codes.items() if v.get("expires_at", 0) <= now]
        for k in expired:
            self._handoff_codes.pop(k, None)

    async def mint_handoff(
        self,
        *,
        access_token: str,
        refresh_token: str | None = None,
        expires_in: int | None = None,
        token_type: str = "Bearer",
    ) -> dict[str, Any]:
        self._cleanup_expired_handoffs()
        ttl = int(self.settings.handoff_ttl_seconds)
        code = secrets.token_urlsafe(32)
        self._handoff_codes[code] = {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "expires_in": expires_in if expires_in is not None else self.settings.service_token_ttl,
            "token_type": token_type,
            "expires_at": time.time() + ttl,
        }
        return {"handoff": code, "expires_in": max(0, ttl)}

    async def exchange_handoff(self, code: str) -> dict[str, Any]:
        entry = self._handoff_codes.pop(str(code or "").strip(), None)
        if entry is None or entry.get("expires_at", 0) <= time.time():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired handoff code",
            )
        out: dict[str, Any] = {
            "access_token": entry["access_token"],
            "token_type": entry.get("token_type") or "Bearer",
            "expires_in": entry.get("expires_in") or self.settings.service_token_ttl,
        }
        if entry.get("refresh_token"):
            out["refresh_token"] = entry["refresh_token"]
        return out

    async def build_idp_auth_url(
        self,
        provider_name: str,
        redirect_uri: str,
        *,
        referral_code: str | None = None,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        alias = self._resolve_idp_alias(provider_name)
        self._validate_redirect_uri(redirect_uri)
        self._cleanup_expired_states()
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        expires_at = time.time() + self.settings.google_state_ttl_seconds
        self._google_states[state] = {
            "nonce": nonce,
            "provider": alias,
            "expires_at": expires_at,
            "referral_code": normalize_referral_code(referral_code),
            "device_id": normalize_optional_str(device_id),
        }
        query = {
            "client_id": self.settings.web_client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "kc_idp_hint": alias,
        }
        return {
            "auth_url": f"{self._auth_url}?{urlencode(query)}",
            "state": state,
            "expires_in": self.settings.google_state_ttl_seconds,
        }

    async def authenticate_idp(
        self,
        provider_name: str,
        code: str,
        state: str,
        redirect_uri: str,
        *,
        referral_code: str | None = None,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        alias = self._resolve_idp_alias(provider_name)
        self._validate_redirect_uri(redirect_uri)
        self._cleanup_expired_states()
        state_entry = self._google_states.pop(state, None)
        if state_entry is None or state_entry.get("provider", alias) != alias:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired auth state",
            )
        stored_code = state_entry.get("referral_code") or normalize_referral_code(
            referral_code
        )
        stored_device = state_entry.get("device_id") or normalize_optional_str(
            device_id
        )
        token_data = {
            "grant_type": "authorization_code",
            "client_id": self.settings.web_client_id,
            "code": code,
            "redirect_uri": redirect_uri,
        }
        tokens = await self._request_token(token_data)
        try:
            await self._maybe_capture_broker_google_signup(
                tokens,
                referral_code=stored_code,
                device_id=stored_device,
            )
        except Exception:
            logger.exception("failed_broker_idp_signup_capture")
        return tokens

    async def build_google_auth_url(
        self,
        redirect_uri: str,
        *,
        referral_code: str | None = None,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        return await self.build_idp_auth_url(
            self.settings.google_idp_alias,
            redirect_uri,
            referral_code=referral_code,
            device_id=device_id,
        )

    async def authenticate_google(
        self,
        code: str,
        state: str,
        redirect_uri: str,
        *,
        referral_code: str | None = None,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        return await self.authenticate_idp(
            self.settings.google_idp_alias,
            code,
            state,
            redirect_uri,
            referral_code=referral_code,
            device_id=device_id,
        )
    async def authenticate_google_token(
        self,
        id_token: str,
        *,
        referral_code: str | None = None,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        # Keycloak 26.3 cannot exchange Google id_tokens directly (Standard TE V2
        # rejects JWT; legacy external exchange fails for Google id_tokens). Validate
        # the Google token here, provision/link the user, then issue realm tokens via
        # direct impersonation (legacy token exchange without subject_token).
        claims = self._validate_google_id_token(id_token)
        code = normalize_referral_code(referral_code)
        device = normalize_optional_str(device_id)
        user_id, created_new = await self._ensure_google_user(
            claims, referral_code=code, device_id=device
        )
        email = str(claims["email"])
        if created_new:
            await self._emit_user_registered(
                user_id=user_id,
                email=email,
                referral_code=code,
                device_id=device,
            )
            # Google id_token path requires verified email at mint time.
            await self._emit_email_verified_once(
                user_id=user_id,
                email=email,
                referral_code=code,
                device_id=device,
            )
        return await self._issue_tokens_for_user(user_id)

    async def authenticate_apple_token(
        self,
        id_token: str,
        *,
        given_name: str | None = None,
        family_name: str | None = None,
    ) -> dict[str, Any]:
        """Validate a native iOS Apple credential and issue Keycloak tokens."""
        try:
            key = self._apple_jwk_client.get_signing_key_from_jwt(id_token).key
            claims = jwt.decode(
                id_token,
                key,
                algorithms=["RS256"],
                audience=self.settings.apple_client_id,
                issuer=_APPLE_ISSUER,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        except PyJWKClientConnectionError as exc:
            logger.warning("apple_jwks_unavailable: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Apple signing keys are unavailable",
            ) from exc
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Apple identity token",
            ) from exc

        subject = str(claims["sub"])
        email = claims.get("email")
        if (
            not subject
            or not isinstance(email, str)
            or not email
            or claims.get("email_verified") not in (True, "true")
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Apple account email is missing or not verified",
            )

        username = f"apple_{subject}"
        admin_token = await self._get_admin_access_token()
        headers = self._admin_headers(admin_token)
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                self._admin_users_url,
                params={"username": username, "exact": "true"},
                headers=headers,
            )
            if response.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Unable to look up Apple account",
                )
            users = response.json()
            user = next((u for u in users if u.get("username") == username), None)
            if user is None:
                # A matching email alone cannot prove ownership of an existing AM account.
                existing = await self._find_user_by_email(email, admin_token)
                if existing is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="An account with this email already exists. Use its existing sign-in method.",
                    )
                created = await client.post(
                    self._admin_users_url,
                    json={
                        "username": username,
                        "email": email,
                        "firstName": (given_name or "").strip() or email,
                        "lastName": (family_name or "").strip(),
                        "emailVerified": True,
                        "enabled": True,
                    },
                    headers=headers,
                )
                if created.status_code != 201:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Unable to create Apple account",
                    )
                response = await client.get(
                    self._admin_users_url,
                    params={"username": username, "exact": "true"},
                    headers=headers,
                )
                if response.status_code >= 400:
                    raise HTTPException(status_code=503, detail="Unable to load Apple account")
                user = next((u for u in response.json() if u.get("username") == username), None)
                if user is None:
                    raise HTTPException(status_code=503, detail="Unable to load Apple account")
                await self._emit_user_registered(
                    user_id=user["id"],
                    email=email,
                    referral_code=None,
                    device_id=None,
                )
                await self._emit_email_verified_once(user_id=user["id"], email=email)

        return await self._issue_tokens_for_user(user["id"])
    # ── Admin / email helpers ───────────────────────────────────────────────

    def _admin_headers(self, admin_token: str) -> dict[str, str]:
        return {**self._http_headers, "Authorization": f"Bearer {admin_token}"}

    def _normalize_user(
        self, user: dict[str, Any], roles: list[str] | None = None
    ) -> dict[str, Any]:
        return {
            "id": user.get("id", ""),
            "email": user.get("email"),
            "username": user.get("username"),
            "first_name": user.get("firstName"),
            "last_name": user.get("lastName"),
            "enabled": bool(user.get("enabled", True)),
            "email_verified": bool(user.get("emailVerified", False)),
            "roles": roles if roles is not None else [],
        }

    async def list_users(
        self,
        *,
        email: str | None = None,
        search: str | None = None,
        first: int = 0,
        max_results: int = 50,
    ) -> list[dict[str, Any]]:
        admin_token = await self._get_admin_access_token()
        params: dict[str, Any] = {"first": first, "max": max_results}
        if email:
            params["email"] = email
            params["exact"] = "true"
        elif search:
            params["search"] = search
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                self._admin_users_url,
                params=params,
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"List users failed: {response.text}",
            )
        users = response.json() or []
        result: list[dict[str, Any]] = []
        for user in users:
            uid = user.get("id")
            roles = await self.get_user_realm_roles(uid) if uid else []
            result.append(self._normalize_user(user, roles))
        return result

    async def get_user(self, user_id: str) -> dict[str, Any]:
        admin_token = await self._get_admin_access_token()
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                f"{self._admin_users_url}/{user_id}",
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User not found: {user_id}",
            )
        user = response.json()
        roles = await self.get_user_realm_roles(user_id)
        return self._normalize_user(user, roles)

    async def create_admin_user(
        self,
        *,
        email: str,
        password: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        enabled: bool = True,
        send_verify_email: bool = True,
        temporary_password: bool = False,
    ) -> dict[str, Any]:
        admin_token = await self._get_admin_access_token()
        req: dict[str, Any] = {
            "username": email,
            "email": email,
            "enabled": enabled,
            "emailVerified": False,
            "firstName": first_name,
            "lastName": last_name,
        }
        actions: list[str] = []
        if send_verify_email:
            actions.append("VERIFY_EMAIL")
        if temporary_password or not password:
            actions.append("UPDATE_PASSWORD")
        if actions:
            req["requiredActions"] = actions
        if password:
            req["credentials"] = [
                {
                    "type": "password",
                    "value": password,
                    "temporary": temporary_password,
                }
            ]
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.post(
                self._admin_users_url,
                json=req,
                headers=self._admin_headers(admin_token),
            )
        if response.status_code not in (201, 204):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Create user failed: {response.text}",
            )
        location = response.headers.get("Location") or response.headers.get("location")
        user_id = location.rstrip("/").split("/")[-1] if location else None
        if not user_id:
            found = await self._find_user_by_email(email, admin_token)
            user_id = found.get("id") if found else None
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="User created but id could not be resolved",
            )
        verify_sent = False
        reset_sent = False
        if send_verify_email:
            try:
                await self.send_verify_email(user_id)
                verify_sent = True
            except HTTPException as exc:
                logger.warning(
                    "admin_create verify_email failed user_id=%s detail=%s",
                    user_id,
                    exc.detail,
                )
        if temporary_password or not password:
            try:
                await self.send_password_reset_email(email)
                reset_sent = True
            except HTTPException as exc:
                logger.warning(
                    "admin_create password_reset_email failed email=%s detail=%s",
                    email,
                    exc.detail,
                )
        user = await self.get_user(user_id)
        user["email_sent"] = {
            "verify_email": verify_sent if send_verify_email else None,
            "password_reset": (
                reset_sent if (temporary_password or not password) else None
            ),
        }
        return user

    async def update_user(
        self,
        user_id: str,
        *,
        enabled: bool | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        admin_token = await self._get_admin_access_token()
        headers = self._admin_headers(admin_token)
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            get_response = await client.get(
                f"{self._admin_users_url}/{user_id}", headers=headers
            )
            if get_response.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"User not found: {user_id}",
                )
            user = get_response.json()
            if enabled is not None:
                user["enabled"] = enabled
            if first_name is not None:
                user["firstName"] = first_name
            if last_name is not None:
                user["lastName"] = last_name
            if attributes is not None:
                merged = user.get("attributes") or {}
                merged.update(attributes)
                user["attributes"] = merged
            put_response = await client.put(
                f"{self._admin_users_url}/{user_id}",
                json=user,
                headers=headers,
            )
        if put_response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Update user failed: {put_response.text}",
            )
        return await self.get_user(user_id)

    async def set_user_enabled(self, user_id: str, enabled: bool) -> dict[str, Any]:
        return await self.update_user(user_id, enabled=enabled)

    async def list_realm_roles(self) -> list[dict[str, Any]]:
        admin_token = await self._get_admin_access_token()
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                self._admin_roles_url,
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"List roles failed: {response.text}",
            )
        return response.json() or []

    async def _resolve_role_reps(self, role_names: list[str]) -> list[dict[str, Any]]:
        admin_token = await self._get_admin_access_token()
        reps: list[dict[str, Any]] = []
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            for name in role_names:
                response = await client.get(
                    f"{self._admin_roles_url}/{name}",
                    headers=self._admin_headers(admin_token),
                )
                if response.status_code >= 400:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Unknown realm role: {name}",
                    )
                reps.append(response.json())
        return reps

    async def get_user_realm_roles(self, user_id: str) -> list[str]:
        admin_token = await self._get_admin_access_token()
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                f"{self._admin_users_url}/{user_id}/role-mappings/realm",
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Get user roles failed: {response.text}",
            )
        return [r.get("name") for r in (response.json() or []) if r.get("name")]

    async def set_user_realm_roles(
        self, user_id: str, role_names: list[str]
    ) -> list[str]:
        current = await self.get_user_realm_roles(user_id)
        # Preserve non-human / system roles we do not manage via this API surface
        preserve = [
            r for r in current if r == "service" or r.startswith("default-roles-")
        ]
        desired = list(dict.fromkeys([*preserve, *role_names]))
        to_add = [r for r in desired if r not in current]
        to_remove = [r for r in current if r not in desired]
        if to_add:
            await self.add_user_realm_roles(user_id, to_add)
        if to_remove:
            for name in to_remove:
                await self.remove_user_realm_role(user_id, name)
        return await self.get_user_realm_roles(user_id)

    async def add_user_realm_roles(
        self, user_id: str, role_names: list[str]
    ) -> list[str]:
        if not role_names:
            return await self.get_user_realm_roles(user_id)
        admin_token = await self._get_admin_access_token()
        reps = await self._resolve_role_reps(role_names)
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.post(
                f"{self._admin_users_url}/{user_id}/role-mappings/realm",
                json=reps,
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Add roles failed: {response.text}",
            )
        return await self.get_user_realm_roles(user_id)

    async def remove_user_realm_role(self, user_id: str, role_name: str) -> list[str]:
        admin_token = await self._get_admin_access_token()
        reps = await self._resolve_role_reps([role_name])
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.request(
                "DELETE",
                f"{self._admin_users_url}/{user_id}/role-mappings/realm",
                json=reps,
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Remove role failed: {response.text}",
            )
        return await self.get_user_realm_roles(user_id)

    async def execute_actions_email(
        self,
        user_id: str,
        actions: list[str],
        *,
        lifespan_seconds: int | None = None,
    ) -> None:
        admin_token = await self._get_admin_access_token()
        params: dict[str, Any] = {}
        if lifespan_seconds is not None:
            params["lifespan"] = lifespan_seconds
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.put(
                f"{self._admin_users_url}/{user_id}/execute-actions-email",
                params=params,
                json=actions,
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Execute actions email failed: {response.text}",
            )

    async def send_verify_email(self, user_id: str) -> None:
        await self._send_branded_auth_mail(user_id=user_id, purpose="verify_email")

    async def send_password_reset_email(self, email: str) -> bool:
        admin_token = await self._get_admin_access_token()
        user = await self._find_user_by_email(email, admin_token)
        if not user or not user.get("id"):
            return False
        await self._send_branded_auth_mail(
            user_id=user["id"], purpose="reset_password", email=email
        )
        return True

    async def confirm_verify_email(
        self, token: str | None = None, code: str | None = None
    ) -> dict[str, Any]:
        resolved = await self._resolve_auth_mail_token(
            purpose="verify_email",
            token=token,
            code=code,
            invalid_detail="Invalid or expired verification token",
        )
        user_id = str(resolved["sub"])
        await self._assert_jti_matches(user_id, _VERIFY_JTI_ATTR, str(resolved["jti"]))
        await self._set_email_verified(user_id, verified=True)
        # Registration already sets a permanent password; clear VERIFY_EMAIL so
        # subsequent email+password login works. Also drop UPDATE_PASSWORD if
        # present so the account is fully set up after mailbox proof.
        await self._clear_required_actions(
            user_id, remove={"VERIFY_EMAIL", "UPDATE_PASSWORD"}
        )
        await self._clear_auth_mail_attrs(user_id, purpose="verify_email")
        email, referral_code, device_id = await self._signup_attrs_for_user(user_id)
        await self._emit_email_verified_once(
            user_id=user_id,
            email=email,
            referral_code=referral_code,
            device_id=device_id,
        )
        # Issue session tokens so the branded verify link can auto-login the UI.
        tokens = await self._issue_tokens_for_user(user_id)
        return {
            "status": "verified",
            "user_id": user_id,
            **tokens,
        }

    async def confirm_password_reset(
        self,
        new_password: str,
        token: str | None = None,
        code: str | None = None,
    ) -> dict[str, Any]:
        resolved = await self._resolve_auth_mail_token(
            purpose="reset_password",
            token=token,
            code=code,
            invalid_detail="Invalid or expired reset token",
        )
        user_id = str(resolved["sub"])
        await self._assert_jti_matches(user_id, _RESET_JTI_ATTR, str(resolved["jti"]))
        await self._set_password(user_id, new_password, temporary=False)
        await self._clear_required_actions(
            user_id, remove={"UPDATE_PASSWORD", "VERIFY_EMAIL"}
        )
        # Password reset via email implies the mailbox is controlled by the user.
        await self._set_email_verified(user_id, verified=True)
        await self._clear_auth_mail_attrs(user_id, purpose="reset_password")
        return {"status": "password_updated", "user_id": user_id}

    async def change_password(
        self, *, username: str, current_password: str, new_password: str
    ) -> dict[str, Any]:
        # Verify current password via ROPC grant, then set new password in Keycloak.
        try:
            await self._request_token(
                {
                    "grant_type": "password",
                    "client_id": self.settings.identity_client_id,
                    "client_secret": self.settings.identity_client_secret,
                    "username": username,
                    "password": current_password,
                    "scope": _OIDC_USER_SCOPES,
                }
            )
        except HTTPException as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect",
            ) from exc
        admin_token = await self._get_admin_access_token()
        user = await self._find_user_by_email(username, admin_token)
        if user is None:
            # username may not be email
            async with httpx.AsyncClient(
                timeout=self._session_timeout, verify=self.settings.verify_ssl
            ) as client:
                response = await client.get(
                    self._admin_users_url,
                    params={"username": username, "exact": "true"},
                    headers=self._admin_headers(admin_token),
                )
            users = response.json() if response.status_code < 400 else []
            user = users[0] if users else None
        if not user or not user.get("id"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )
        user_id = user["id"]
        await self._set_password(user_id, new_password, temporary=False)
        await self._clear_required_actions(user_id, remove={"UPDATE_PASSWORD"})
        return {"status": "password_changed", "user_id": user_id}

    async def _ensure_auth_mail_profile_attributes(self) -> None:
        if self._auth_mail_profile_ready:
            return
        admin_token = await self._get_admin_access_token()
        headers = self._admin_headers(admin_token)
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(self._user_profile_url, headers=headers)
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Failed to load realm user profile: {response.text}",
            )
        profile = response.json()
        names = {attr.get("name") for attr in profile.get("attributes", [])}
        changed = False
        for attr_name in _AUTH_MAIL_PROFILE_ATTRS:
            if attr_name in names:
                continue
            profile.setdefault("attributes", []).append(
                {
                    "name": attr_name,
                    "displayName": attr_name,
                    "multivalued": False,
                    "group": "user-metadata",
                    "permissions": {
                        "view": ["admin"],
                        "edit": ["admin"],
                    },
                }
            )
            changed = True
        if changed:
            async with httpx.AsyncClient(
                timeout=self._session_timeout, verify=self.settings.verify_ssl
            ) as client:
                put_response = await client.put(
                    self._user_profile_url,
                    json=profile,
                    headers=headers,
                )
            if put_response.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=(
                        "Failed to register auth mail user profile attributes: "
                        f"{put_response.text}"
                    ),
                )
        self._auth_mail_profile_ready = True

    async def _get_raw_user(
        self, user_id: str, admin_token: str | None = None
    ) -> dict[str, Any]:
        token = admin_token or await self._get_admin_access_token()
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                f"{self._admin_users_url}/{user_id}",
                headers=self._admin_headers(token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User not found: {user_id}",
            )
        return response.json()

    async def _put_raw_user(self, user: dict[str, Any], admin_token: str) -> None:
        user_id = user["id"]
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.put(
                f"{self._admin_users_url}/{user_id}",
                json=user,
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Update user failed: {response.text}",
            )

    async def _set_user_attr(
        self, user_id: str, attr_name: str, value: str | None
    ) -> None:
        await self._set_user_attrs(user_id, {attr_name: value})

    async def _set_user_attrs(
        self, user_id: str, updates: dict[str, str | None]
    ) -> None:
        await self._ensure_auth_mail_profile_attributes()
        admin_token = await self._get_admin_access_token()
        user = await self._get_raw_user(user_id, admin_token)
        attrs = dict(user.get("attributes") or {})
        for attr_name, value in updates.items():
            if value is None:
                attrs.pop(attr_name, None)
            else:
                attrs[attr_name] = [value]
        user["attributes"] = attrs
        await self._put_raw_user(user, admin_token)

    def _attr_first(self, user: dict[str, Any], attr_name: str) -> str | None:
        attrs = user.get("attributes") or {}
        raw = attrs.get(attr_name)
        if isinstance(raw, list) and raw:
            return str(raw[0])
        if isinstance(raw, str) and raw:
            return raw
        return None

    def _auth_mail_attr_names(self, purpose: str) -> tuple[str, str, str]:
        if purpose == "verify_email":
            return _VERIFY_JTI_ATTR, _VERIFY_CODE_ATTR, _VERIFY_TOKEN_ATTR
        return _RESET_JTI_ATTR, _RESET_CODE_ATTR, _RESET_TOKEN_ATTR

    async def _clear_auth_mail_attrs(self, user_id: str, *, purpose: str) -> None:
        jti_attr, code_attr, token_attr = self._auth_mail_attr_names(purpose)
        await self._set_user_attrs(
            user_id,
            {jti_attr: None, code_attr: None, token_attr: None},
        )

    async def _find_user_by_attr(
        self, attr_name: str, value: str
    ) -> dict[str, Any] | None:
        """Lookup via Keycloak Admin `q=attr:value` (KC 20+). Falls back to None."""
        code = (value or "").strip()
        if not code:
            return None
        admin_token = await self._get_admin_access_token()
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.get(
                self._admin_users_url,
                params={"q": f"{attr_name}:{code}", "max": 5},
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            return None
        users = response.json() or []
        matches: list[dict[str, Any]] = []
        for brief in users:
            uid = brief.get("id")
            if not uid:
                continue
            # List payloads may omit attributes; always load the full user.
            full = await self._get_raw_user(str(uid), admin_token)
            stored = self._attr_first(full, attr_name)
            if stored and hmac_compare(stored, code):
                matches.append(full)
        if len(matches) == 1:
            return matches[0]
        return None

    async def _resolve_auth_mail_token(
        self,
        *,
        purpose: str,
        token: str | None,
        code: str | None,
        invalid_detail: str,
    ) -> dict[str, Any]:
        raw_token = (token or "").strip() or None
        raw_code = (code or "").strip() or None
        if bool(raw_token) == bool(raw_code):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide exactly one of token or code",
            )
        if raw_code:
            _, code_attr, token_attr = self._auth_mail_attr_names(purpose)
            user = await self._find_user_by_attr(code_attr, raw_code)
            if not user or not user.get("id"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=invalid_detail,
                )
            stored_token = self._attr_first(user, token_attr)
            if not stored_token:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=invalid_detail,
                )
            raw_token = stored_token
        try:
            return verify_auth_mail_token(
                raw_token,  # type: ignore[arg-type]
                secret=self.settings.auth_email_token_secret,
                expected_purpose=purpose,  # type: ignore[arg-type]
            )
        except AuthMailTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=invalid_detail,
            ) from exc

    async def _assert_jti_matches(
        self, user_id: str, attr_name: str, expected_jti: str
    ) -> None:
        user = await self._get_raw_user(user_id)
        stored = self._attr_first(user, attr_name)
        if not stored or not hmac_compare(stored, expected_jti):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired token",
            )

    async def _set_email_verified(self, user_id: str, *, verified: bool) -> None:
        admin_token = await self._get_admin_access_token()
        user = await self._get_raw_user(user_id, admin_token)
        user["emailVerified"] = verified
        await self._put_raw_user(user, admin_token)

    async def _clear_required_actions(
        self, user_id: str, *, remove: set[str] | None = None
    ) -> None:
        admin_token = await self._get_admin_access_token()
        user = await self._get_raw_user(user_id, admin_token)
        current = list(user.get("requiredActions") or [])
        if remove is None:
            user["requiredActions"] = []
        else:
            user["requiredActions"] = [a for a in current if a not in remove]
        await self._put_raw_user(user, admin_token)

    async def _set_password(
        self, user_id: str, password: str, *, temporary: bool = False
    ) -> None:
        admin_token = await self._get_admin_access_token()
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.put(
                f"{self._admin_users_url}/{user_id}/reset-password",
                json={
                    "type": "password",
                    "value": password,
                    "temporary": temporary,
                },
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Password update failed: {response.text}",
            )

    async def _send_branded_auth_mail(
        self,
        *,
        user_id: str,
        purpose: str,
        email: str | None = None,
    ) -> None:
        if purpose not in ("verify_email", "reset_password"):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Unknown auth mail purpose: {purpose}",
            )
        user = await self._get_raw_user(user_id)
        to_email = (email or user.get("email") or "").strip()
        if not to_email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User has no email address",
            )
        try:
            token, jti = mint_auth_mail_token(
                secret=self.settings.auth_email_token_secret,
                purpose=purpose,  # type: ignore[arg-type]
                user_id=user_id,
                email=to_email,
                ttl_seconds=self.settings.auth_email_token_ttl_seconds,
            )
        except AuthMailTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

        short_code = mint_short_code()
        jti_attr, code_attr, token_attr = self._auth_mail_attr_names(purpose)
        await self._set_user_attrs(
            user_id,
            {
                jti_attr: jti,
                code_attr: short_code,
                token_attr: token,
            },
        )

        base = (self.settings.auth_ui_base_url or "").strip().rstrip("/")
        if not base:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AUTH_UI_BASE_URL is not configured (set via Vault)",
            )
        # Prefer short ?c= links; HTML never displays the raw URL (button-only).
        # app_home / action hosts come only from Vault AUTH_UI_BASE_URL at runtime.
        if purpose == "verify_email":
            action_url = f"{base}/verify-email?c={short_code}"
            subject, html, plain = build_welcome_verify_email(
                action_url=action_url, app_home=base
            )
        else:
            action_url = f"{base}/reset-password?c={short_code}"
            subject, html, plain = build_reset_password(
                action_url=action_url, app_home=base
            )

        try:
            send_auth_email(
                smtp=self.settings.resolved_smtp(),
                to_email=to_email,
                subject=subject,
                html_body=html,
                text_body=plain,
            )
        except SmtpNotConfiguredError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except Exception as exc:  # noqa: BLE001 — surface SMTP failures cleanly
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Failed to send auth email: {exc}",
            ) from exc

    async def logout_user_sessions(self, user_id: str) -> None:
        admin_token = await self._get_admin_access_token()
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.post(
                f"{self._admin_users_url}/{user_id}/logout",
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Logout user sessions failed: {response.text}",
            )

    async def logout_keycloak_session(self, keycloak_session_id: str) -> None:
        admin_token = await self._get_admin_access_token()
        async with httpx.AsyncClient(
            timeout=self._session_timeout, verify=self.settings.verify_ssl
        ) as client:
            response = await client.delete(
                f"{self._admin_sessions_url}/{keycloak_session_id}",
                headers=self._admin_headers(admin_token),
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Logout session failed: {response.text}",
            )


def hmac_compare(a: str, b: str) -> bool:
    import hmac as _hmac

    if len(a) != len(b):
        return False
    return _hmac.compare_digest(a, b)
