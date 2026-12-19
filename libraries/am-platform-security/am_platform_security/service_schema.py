"""Pydantic schema & loader for per-service declarative YAML definitions (services/*.yaml)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, Mapping

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

_DEFAULT_SERVICES_DIR = Path(__file__).resolve().parent / "services"


class UpstreamSpec(BaseModel):
    slug: str
    url_env: str
    default_url: str
    prefix: str
    visibility: Literal["internal", "subscriber", "public"] = "internal"
    required_roles: tuple[str, ...] = ("am-admin",)
    auth_mode: Literal["forward_user_jwt", "bearer_env", "none"] = "forward_user_jwt"
    auth_env: str | None = None
    enabled: bool = True

    @field_validator("default_url")
    @classmethod
    def _must_be_https(cls, v: str) -> str:
        val = (v or "").strip()
        if not val.startswith("https://"):
            raise ValueError(f"default_url must start with https://, got {val!r}")
        return val

    @model_validator(mode="after")
    def _require_auth_env_for_bearer(self) -> UpstreamSpec:
        if self.auth_mode == "bearer_env" and not (self.auth_env or "").strip():
            raise ValueError(f"Upstream {self.slug!r} with auth_mode='bearer_env' requires auth_env")
        return self


class RestBridgeSpec(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    url_env: str
    path: str
    default_base_url: str = ""
    token_env: str = ""
    auth_scheme: str = "Bearer"
    defaults: dict[str, Any] = Field(default_factory=dict)
    query_params: list[str] = Field(default_factory=list)
    body_params: list[str] = Field(default_factory=list)

    @field_validator("default_base_url")
    @classmethod
    def _https_when_set(cls, v: str) -> str:
        val = (v or "").strip()
        if val and not val.startswith("https://"):
            raise ValueError(f"default_base_url must start with https://, got {val!r}")
        return val


class ToolSpec(BaseModel):
    name: str
    description: str
    mode: Literal["read", "create", "write"] = "read"
    roles: tuple[str, ...] = ("am-admin",)
    visibility: Literal["internal", "subscriber", "public"] = "internal"
    rest: RestBridgeSpec | None = None


class ServiceSpec(BaseModel):
    id: str
    description: str = ""
    connect_roles: tuple[str, ...] = ("am-admin",)
    tool_prefixes: tuple[str, ...] = ()
    host_slugs: tuple[str, ...] = ()
    upstreams: list[UpstreamSpec] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _isolate_live_user(self) -> ServiceSpec:
        if self.id == "finance":
            return self
        if "am-user" in self.connect_roles:
            raise ValueError(f"am-user may only appear in finance connect_roles, not {self.id!r}")
        for u in self.upstreams:
            if "am-user" in u.required_roles:
                raise ValueError(f"am-user may only appear in finance upstream roles, not {self.id!r}/{u.slug!r}")
        for t in self.tools:
            if "am-user" in t.roles:
                raise ValueError(f"am-user may only appear in finance tool roles, not {self.id!r}/{t.name!r}")
        return self


@lru_cache(maxsize=4)
def load_all_services(services_dir: str | None = None) -> Mapping[str, ServiceSpec]:
    """Load, validate, and index all per-service YAML files in services/*.yaml."""
    root = Path(services_dir) if services_dir else _DEFAULT_SERVICES_DIR
    if not root.is_dir():
        return MappingProxyType({})
    out: dict[str, ServiceSpec] = {}
    seen_tools: dict[str, str] = {}
    for path in sorted(root.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        spec = ServiceSpec.model_validate(raw)
        if spec.id in out:
            raise ValueError(f"Duplicate service id {spec.id!r} in {path.name}")
        for tool in spec.tools:
            if tool.name in seen_tools:
                raise ValueError(
                    f"Duplicate tool {tool.name!r} in {path.name} (already in {seen_tools[tool.name]})"
                )
            seen_tools[tool.name] = path.name
        out[spec.id] = spec
    return MappingProxyType(out)


def clear_services_cache() -> None:
    load_all_services.cache_clear()
