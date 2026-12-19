"""Loose-coupled AuthorizationEngine (OpenFGA primary + rbac-policy.yaml fallback)."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Protocol

import httpx
import yaml

logger = logging.getLogger(__name__)

_DEFAULT_POLICY_PATH = Path(__file__).resolve().parent / "rbac-policy.yaml"
_BUILT_IN_SKIP = frozenset({"offline_access", "uma_authorization"})
_ALIASES = {
    "platform_admin": "am-admin",
    "admin": "am-admin",
    "super_admin": "am-admin",
    "operator": "am-ops",
    "viewer": "am-viewer",
    "mkt_pro": "marketing",
    "qa_operator": "access-qa-portal",
}


def _clean_roles(roles: Iterable[str]) -> tuple[str, ...]:
    out: list[str] = []
    for raw in roles:
        name = str(raw or "").strip().lower()
        if not name or name in _BUILT_IN_SKIP or name.startswith("default-roles-"):
            continue
        canon = _ALIASES.get(name, name)
        if canon not in out:
            out.append(canon)
    return tuple(out)


@lru_cache(maxsize=4)
def load_policy(path: str | None = None) -> dict[str, Any]:
    target = Path(path or os.getenv("RBAC_POLICY_PATH") or _DEFAULT_POLICY_PATH)
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    return data.get("roles") or {}


class AuthorizationEngine(Protocol):
    def check(
        self,
        *,
        principal: str,
        roles: Iterable[str],
        env: str,
        resource: str,
        is_write: bool,
    ) -> bool: ...

    def batch_check(
        self,
        *,
        principal: str,
        roles: Iterable[str],
        env: str,
        items: list[tuple[str, bool]],
    ) -> dict[tuple[str, bool], bool]: ...


class YamlPolicyEngine:
    """In-process declarative YAML evaluator (no external infra dependency)."""

    def __init__(self, policy_path: str | None = None) -> None:
        self._policy_path = policy_path

    def check(
        self,
        *,
        principal: str,
        roles: Iterable[str],
        env: str,
        resource: str,
        is_write: bool,
    ) -> bool:
        del principal  # evaluated by role rules in YAML
        norm_roles = _clean_roles(roles)
        if not norm_roles:
            return False
        rules = load_policy(self._policy_path)
        norm_env = (env or "dev").strip().lower()
        res = (resource or "").strip().lower()

        # Live-user isolation: am-user-only is strictly evaluated on its own rule.
        if norm_roles == ("am-user",):
            return self._role_allows(rules.get("am-user", {}), norm_env, res, is_write)

        for role in norm_roles:
            if role == "am-user":
                continue
            if self._role_allows(rules.get(role, {}), norm_env, res, is_write):
                return True
        return False

    @staticmethod
    def _role_allows(role_cfg: dict[str, Any], env: str, res: str, is_write: bool) -> bool:
        env_cfg = role_cfg.get(env)
        if not isinstance(env_cfg, dict):
            return False
        deny = set(env_cfg.get("deny") or ())
        if res in deny:
            return False
        allow = set(env_cfg.get("allow") or ())
        read_only = set(env_cfg.get("read_only") or ())
        fallback_read = set(env_cfg.get("fallback_read") or ())
        mode = str(env_cfg.get("mode") or "read").strip().lower()

        if res in allow or "*" in allow:
            if not is_write:
                return True
            return mode == "read_write" and res not in read_only

        if not is_write and (res in fallback_read or "*" in fallback_read):
            return True
        return False

    def batch_check(
        self,
        *,
        principal: str,
        roles: Iterable[str],
        env: str,
        items: list[tuple[str, bool]],
    ) -> dict[tuple[str, bool], bool]:
        return {
            (res, wr): self.check(principal=principal, roles=roles, env=env, resource=res, is_write=wr)
            for res, wr in set(items)
        }


class OpenFGAEngine:
    """OpenFGA HTTP evaluator with contextual role tuples and optional YAML fallback."""

    def __init__(
        self,
        api_url: str,
        store_id: str,
        *,
        api_token: str = "",
        model_id: str = "",
        fallback: AuthorizationEngine | None = None,
        timeout: float = 2.0,
    ) -> None:
        self._base = api_url.rstrip("/")
        self._store_id = store_id.strip()
        self._token = api_token.strip()
        self._model_id = model_id.strip()
        self._fallback = fallback
        self._timeout = timeout

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self._token:
            h["Authorization"] = f"Bearer {self._token}"
        return h

    @staticmethod
    def _contextual_tuples(principal: str, roles: tuple[str, ...]) -> list[dict[str, str]]:
        return [
            {"user": f"user:{principal}", "relation": "assignee", "object": f"role:{r}"}
            for r in roles
        ]

    def check(
        self,
        *,
        principal: str,
        roles: Iterable[str],
        env: str,
        resource: str,
        is_write: bool,
    ) -> bool:
        norm_roles = _clean_roles(roles)
        if not norm_roles:
            return False
        relation = "writer" if is_write else "reader"
        body: dict[str, Any] = {
            "tuple_key": {
                "user": f"user:{principal}",
                "relation": relation,
                "object": f"service_env:{env}/{resource}",
            },
            "contextual_tuples": {
                "tuple_keys": self._contextual_tuples(principal, norm_roles)
            },
        }
        if self._model_id:
            body["authorization_model_id"] = self._model_id
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(
                    f"{self._base}/stores/{self._store_id}/check",
                    headers=self._headers(),
                    json=body,
                )
                resp.raise_for_status()
                return bool(resp.json().get("allowed"))
        except Exception as exc:  # noqa: BLE001
            if self._fallback is not None:
                logger.warning("OpenFGA unavailable (%s); using YamlPolicyEngine fallback", type(exc).__name__)
                return self._fallback.check(
                    principal=principal, roles=norm_roles, env=env, resource=resource, is_write=is_write
                )
            logger.error("OpenFGA unavailable (%s) and fallback disabled; denying", type(exc).__name__)
            return False

    def batch_check(
        self,
        *,
        principal: str,
        roles: Iterable[str],
        env: str,
        items: list[tuple[str, bool]],
    ) -> dict[tuple[str, bool], bool]:
        norm_roles = _clean_roles(roles)
        unique = list(dict.fromkeys(items))
        if not norm_roles:
            return {k: False for k in unique}
        ctx_tuples = self._contextual_tuples(principal, norm_roles)
        checks = [
            {
                "correlation_id": str(idx),
                "tuple_key": {
                    "user": f"user:{principal}",
                    "relation": "writer" if wr else "reader",
                    "object": f"service_env:{env}/{res}",
                },
                "contextual_tuples": {"tuple_keys": ctx_tuples},
            }
            for idx, (res, wr) in enumerate(unique)
        ]
        body: dict[str, Any] = {"checks": checks}
        if self._model_id:
            body["authorization_model_id"] = self._model_id
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(
                    f"{self._base}/stores/{self._store_id}/batch-check",
                    headers=self._headers(),
                    json=body,
                )
                resp.raise_for_status()
                results = resp.json().get("result") or {}
                return {
                    unique[int(cid)]: bool((val or {}).get("allowed"))
                    for cid, val in results.items()
                    if cid.isdigit() and int(cid) < len(unique)
                }
        except Exception as exc:  # noqa: BLE001
            if self._fallback is not None:
                logger.warning("OpenFGA batch_check unavailable (%s); using YamlPolicyEngine fallback", type(exc).__name__)
                return self._fallback.batch_check(
                    principal=principal, roles=norm_roles, env=env, items=unique
                )
            return {k: False for k in unique}


def get_authorizer() -> AuthorizationEngine:
    """Resolve AuthorizationEngine from env: OpenFGA (with optional YAML fallback) or YAML-only."""
    backend = (os.getenv("AUTHZ_BACKEND") or "auto").strip().lower()
    yaml_engine = YamlPolicyEngine()
    if backend == "yaml":
        return yaml_engine
    api_url = (os.getenv("OPENFGA_API_URL") or "").strip()
    store_id = (os.getenv("OPENFGA_STORE_ID") or "").strip()
    if not api_url or not store_id:
        return yaml_engine
    allow_fallback = (os.getenv("OPENFGA_FALLBACK_YAML") or "true").strip().lower() in ("1", "true", "yes")
    return OpenFGAEngine(
        api_url=api_url,
        store_id=store_id,
        api_token=os.getenv("OPENFGA_API_TOKEN") or "",
        model_id=os.getenv("OPENFGA_MODEL_ID") or "",
        fallback=yaml_engine if allow_fallback else None,
    )
