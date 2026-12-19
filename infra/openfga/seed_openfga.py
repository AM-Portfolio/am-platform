"""Idempotently seed base role->service_env tuples into OpenFGA from rbac-policy.yaml."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import httpx
import yaml

def _load_plugin_ids(policy_path: Path) -> tuple[str, ...]:
    services_dir = policy_path.resolve().parent / "services"
    if services_dir.is_dir():
        ids = []
        for p in sorted(services_dir.glob("*.yaml")):
            raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            if raw.get("id"):
                ids.append(str(raw["id"]))
        if ids:
            return tuple(ids)
    return (
        "platform", "marketing", "developer", "finance", "market-data",
        "product", "notifications", "data", "support", "workflows",
        "observability", "release", "billing", "identity", "infra",
        "jarvis", "corp",
    )


def tuples_from_policy(policy_path: Path) -> list[dict[str, str]]:
    all_plugins = _load_plugin_ids(policy_path)
    data: dict[str, Any] = yaml.safe_load(policy_path.read_text(encoding="utf-8")) or {}
    roles: dict[str, Any] = data.get("roles") or {}
    tuples: list[dict[str, str]] = []
    for role_name, envs in roles.items():
        if not isinstance(envs, dict):
            continue
        for env_name, cfg in envs.items():
            if not isinstance(cfg, dict):
                continue
            deny = set(cfg.get("deny") or ())
            allow = set(cfg.get("allow") or ())
            read_only = set(cfg.get("read_only") or ())
            fallback_read = set(cfg.get("fallback_read") or ())
            mode = str(cfg.get("mode") or "read").strip().lower()

            expanded_allow = set(all_plugins) if "*" in allow else (allow & set(all_plugins))
            expanded_allow -= deny
            for plugin in sorted(expanded_allow):
                rel = "writer" if (mode == "read_write" and plugin not in read_only) else "reader"
                tuples.append(
                    {
                        "user": f"role:{role_name}#assignee",
                        "relation": rel,
                        "object": f"service_env:{env_name}/{plugin}",
                    }
                )
            expanded_fb = set(all_plugins) if "*" in fallback_read else (fallback_read & set(all_plugins))
            expanded_fb -= deny | expanded_allow
            for plugin in sorted(expanded_fb):
                tuples.append(
                    {
                        "user": f"role:{role_name}#assignee",
                        "relation": "reader",
                        "object": f"service_env:{env_name}/{plugin}",
                    }
                )
    return tuples


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--api-url", required=True)
    p.add_argument("--store-id", required=True)
    p.add_argument("--api-token", default="")
    p.add_argument(
        "--policy",
        default=str(
            Path(__file__).resolve().parents[2]
            / "libraries"
            / "am-platform-security"
            / "am_platform_security"
            / "rbac-policy.yaml"
        ),
    )
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    tuples = tuples_from_policy(Path(args.policy))
    print(f"Generated {len(tuples)} OpenFGA tuples from {args.policy}")
    if args.dry_run:
        return

    headers = {"Content-Type": "application/json"}
    if args.api_token:
        headers["Authorization"] = f"Bearer {args.api_token}"
    base = args.api_url.rstrip("/")

    with httpx.Client(timeout=20.0) as client:
        for i in range(0, len(tuples), 40):
            chunk = tuples[i : i + 40]
            resp = client.post(
                f"{base}/stores/{args.store_id}/write",
                headers=headers,
                json={"writes": {"tuple_keys": chunk}},
            )
            if resp.status_code >= 400:
                if "cannot write a tuple which already exists" not in resp.text:
                    raise SystemExit(f"Write failed ({resp.status_code}): {resp.text}")
                # Retry per-tuple so new tuples in the same chunk are not dropped.
                for tup in chunk:
                    r2 = client.post(
                        f"{base}/stores/{args.store_id}/write",
                        headers=headers,
                        json={"writes": {"tuple_keys": [tup]}},
                    )
                    if r2.status_code >= 400 and "cannot write a tuple which already exists" not in r2.text:
                        raise SystemExit(f"Write failed ({r2.status_code}): {r2.text}")
    print(json.dumps({"ok": True, "tuples_processed": len(tuples)}))


if __name__ == "__main__":
    main()
