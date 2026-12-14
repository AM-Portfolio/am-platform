"""Hub limits: per signed-in user, and per address only for calls without a valid token."""

from __future__ import annotations

import pytest

from am_mcp_hub.services import rate_limit
from am_mcp_hub.services.rate_limit import SlidingWindowLimiter
from test_mcp_tokens import client, forwarded, identity, rpc  # noqa: F401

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


@pytest.fixture(autouse=True)
def _fresh_limits(monkeypatch):
    rate_limit.reset()
    now = [1000.0]
    monkeypatch.setattr(rate_limit, "_now", lambda: now[0])
    yield now
    rate_limit.reset()


def ping(client, token):
    return rpc(client, token, "ping")


@pytest.mark.asyncio
async def test_two_replicas_share_one_window():
    redis = FakeRedis()
    a, b = SlidingWindowLimiter(redis), SlidingWindowLimiter(redis)
    assert await a.check("k", 2) is None
    assert await b.check("k", 2) is None
    assert 0 < await a.check("k", 2) <= 60


@pytest.mark.asyncio
async def test_redis_down_allows_a_third():
    limiter = SlidingWindowLimiter(BrokenRedis())
    assert [await limiter.check("k", 9) is None for _ in range(4)] == [True, True, True, False]


def test_a_user_gets_120_a_minute_and_others_are_not_affected(client, identity):
    identity.give("amt_a")
    identity.give("amt_b")
    codes = [ping(client, "amt_a").status_code for _ in range(121)]
    assert codes[119] == 200 and codes[120] == 429
    assert ping(client, "amt_b").status_code == 200
    assert int(ping(client, "amt_a").headers["retry-after"]) > 0


def test_bad_tokens_are_limited_per_address_without_hurting_signed_in_users(client, identity):
    identity.give("amt_good")
    assert ping(client, "amt_good").status_code == 200
    codes = [ping(client, f"amt_bad{i}").status_code for i in range(301)]
    assert codes[299] == 401 and codes[300] == 429
    assert ping(client, "amt_good").status_code == 200


def test_junk_from_a_shared_address_never_locks_out_a_valid_caller(client, identity):
    for i in range(301):
        ping(client, f"amt_bad{i}")
    identity.give("amt_fresh")  # not checked before, as after every 15-minute refresh
    assert ping(client, "amt_fresh").status_code == 200
    assert ping(client, "the-admin-token").status_code == 200


def test_the_same_bad_token_costs_identity_one_check(client, identity):
    codes = [ping(client, "amt_dead").status_code for _ in range(5)]
    assert codes == [401] * 5
    assert len(identity.verify_calls) == 1


def test_calls_with_no_token_are_limited_too(client, identity):
    codes = [client.post("/mcp", json={}).status_code for _ in range(301)]
    assert codes[299] == 401 and codes[300] == 429


def test_health_is_not_limited(client, identity):
    for i in range(301):
        ping(client, f"amt_bad{i}")
    assert client.get("/health").status_code == 200
