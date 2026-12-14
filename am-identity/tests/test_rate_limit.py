"""Speed limits: shared across replicas, and still there when Redis is not."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

import am_identity
from am_identity.email import rate_limit
from am_identity.email.rate_limit import SlidingWindowLimiter, limit_ip as client_ip
from conftest_mcp import client, keycloak  # noqa: F401
from mcp_fakes import FakeProvider, connect, refresh, register

class FakeRedis:
    """The sorted-set commands the limiter uses, shared by every limiter given this object."""

    def __init__(self) -> None:
        self.sets: dict[str, dict[str, float]] = {}

    def pipeline(self, transaction: bool = True):
        return _Pipeline(self)

    async def zrem(self, key, member):
        self.sets.get(key, {}).pop(member, None)


class _Pipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self.redis, self.ops = redis, []

    def zremrangebyscore(self, key, low, high):
        def run():
            bucket = self.redis.sets.get(key, {})
            for member in [m for m, s in bucket.items() if low <= s <= high]:
                del bucket[member]

        self.ops.append(run)

    def zadd(self, key, mapping):
        self.ops.append(lambda: self.redis.sets.setdefault(key, {}).update(mapping))

    def zcard(self, key):
        self.ops.append(lambda: len(self.redis.sets.get(key, {})))

    def zrange(self, key, start, end, withscores=False):
        def run():
            items = sorted(self.redis.sets.get(key, {}).items(), key=lambda i: i[1])
            return items[start : end + 1]

        self.ops.append(run)

    def expire(self, key, seconds):
        self.ops.append(lambda: True)

    async def execute(self):
        return [op() for op in self.ops]


class BrokenRedis:
    def __init__(self) -> None:
        self.attempts = 0

    def pipeline(self, transaction: bool = True):
        self.attempts += 1
        raise ConnectionError("redis down")


def request(peer: str, headers: dict) -> SimpleNamespace:
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers)


@pytest.mark.asyncio
async def test_two_replicas_share_one_window():
    redis = FakeRedis()
    a, b = SlidingWindowLimiter(redis), SlidingWindowLimiter(redis)
    assert await a.check("k", 2) is None
    assert await b.check("k", 2) is None
    assert 0 < await a.check("k", 2) <= 60
    assert len(redis.sets["ratelimit:k"]) == 2, "a refused hit must not be counted"


@pytest.mark.asyncio
async def test_redis_down_allows_a_third_and_retries_later(monkeypatch):
    redis = BrokenRedis()
    limiter = SlidingWindowLimiter(redis)
    now = [1000.0]
    monkeypatch.setattr(rate_limit, "_now", lambda: now[0])
    assert [await limiter.check("k", 9) is None for _ in range(4)] == [True, True, True, False]
    assert redis.attempts == 1
    now[0] += 31
    await limiter.check("k", 9)
    assert redis.attempts == 2


@pytest.mark.asyncio
async def test_window_slides(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(rate_limit, "_now", lambda: now[0])
    limiter = SlidingWindowLimiter()
    assert await limiter.check("k", 1) is None
    now[0] += 59
    assert await limiter.check("k", 1) == 1
    now[0] += 2
    assert await limiter.check("k", 1) is None


def test_client_ip_trusts_the_proxy_header_only_from_the_proxy():
    real = {"x-real-ip": "203.0.113.7"}
    assert client_ip(request("10.0.0.5", real)) == "203.0.113.7"
    assert client_ip(request("8.8.8.8", real)) == "8.8.8.8"
    assert client_ip(request("10.0.0.5", {"x-forwarded-for": "1.1.1.1"})) == "10.0.0.5"


def test_client_ip_trusts_cloudflare_only_when_told(monkeypatch):
    headers = {"cf-connecting-ip": "203.0.113.9", "x-real-ip": "203.0.113.7"}
    monkeypatch.delenv("TRUST_CLOUDFLARE", raising=False)
    assert client_ip(request("10.0.0.5", headers)) == "203.0.113.7"
    monkeypatch.setenv("TRUST_CLOUDFLARE", "1")
    assert client_ip(request("10.0.0.5", headers)) == "203.0.113.9"


def test_429_has_retry_after(client):
    last = [register(client) for _ in range(11)][-1]
    assert last.status_code == 429 and 0 < int(last.headers["retry-after"]) <= 60


def test_token_limit_is_per_connection_not_per_address(client, keycloak):
    first = connect(client)
    keycloak.signs_in_as = "user-2"
    second = connect(client, handoff="other-handoff")
    keycloak.signs_in_as = "user-1"
    token = first["refresh_token"]
    for _ in range(29):  # the code exchange is counted under its own key
        token = refresh(client, first["client_id"], token).json()["refresh_token"]
    token = refresh(client, first["client_id"], token).json()["refresh_token"]
    assert refresh(client, first["client_id"], token).status_code == 429
    keycloak.signs_in_as = "user-2"
    assert refresh(client, second["client_id"], second["refresh_token"]).status_code == 200


def test_token_endpoint_has_a_ceiling_per_address(client):
    codes = [refresh(client, f"client-{i}", "amr_nope").status_code for i in range(301)]
    assert codes[299] == 400 and codes[300] == 429


def test_every_limit_call_is_awaited():
    """An un-awaited limiter call would switch the limit off without any error."""
    calls, awaited = [], set()
    for path in Path(am_identity.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Await):
                awaited.add((path, getattr(node.value, "lineno", 0), getattr(node.value, "col_offset", 0)))
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in (
                "enforce_rate_limit",
                "enforce_limit",
            ):
                calls.append((path, node.lineno, node.col_offset))
    assert len(calls) >= 10
    assert [c for c in calls if c not in awaited] == []


async def _send_reset(self, email: str) -> None:
    return None


FakeProvider.send_password_reset_email = _send_reset


def reset_password(client, user_ip: str):
    return client.post(
        "/auth/password-reset",
        json={"email": "someone@example.com"},
        headers={"cf-connecting-ip": user_ip},
    )


def test_login_limits_stay_per_user_until_cloudflare_trust_is_decided(client, monkeypatch):
    """Behind one proxy, two people must not share a password-reset limit."""
    monkeypatch.delenv("TRUST_CLOUDFLARE", raising=False)
    first = [reset_password(client, "203.0.113.1").status_code for _ in range(6)]
    assert first[-1] == 429
    assert reset_password(client, "203.0.113.2").status_code == 202


def test_login_limits_use_the_strict_rule_once_decided(client, monkeypatch):
    monkeypatch.setenv("TRUST_CLOUDFLARE", "0")
    codes = [reset_password(client, f"203.0.113.{i}").status_code for i in range(6)]
    assert codes[-1] == 429


def test_tool_registration_always_uses_the_strict_rule(client, monkeypatch):
    monkeypatch.delenv("TRUST_CLOUDFLARE", raising=False)
    body = {"client_name": "x", "redirect_uris": ["http://127.0.0.1:1/cb"]}
    codes = [
        client.post(
            "/oauth/register", json=body, headers={"cf-connecting-ip": f"203.0.113.{i}"}
        ).status_code
        for i in range(11)
    ]
    assert codes[-1] == 429
