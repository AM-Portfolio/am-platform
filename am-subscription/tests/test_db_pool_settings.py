from am_subscription.core.config import SubscriptionSettings


def test_pool_defaults_match_sqlalchemy_defaults(monkeypatch):
    for k in ("AM_SUBSCRIPTION_DB_POOL_SIZE", "AM_SUBSCRIPTION_DB_MAX_OVERFLOW",
              "AM_SUBSCRIPTION_DB_POOL_TIMEOUT", "AM_SUBSCRIPTION_DB_POOL_RECYCLE"):
        monkeypatch.delenv(k, raising=False)
    kw = SubscriptionSettings().engine_pool_kwargs
    assert kw == {"pool_size": 5, "max_overflow": 10, "pool_timeout": 30.0, "pool_recycle": -1}


def test_pool_env_overrides(monkeypatch):
    monkeypatch.setenv("AM_SUBSCRIPTION_DB_POOL_SIZE", "2")
    monkeypatch.setenv("AM_SUBSCRIPTION_DB_MAX_OVERFLOW", "2")
    monkeypatch.setenv("AM_SUBSCRIPTION_DB_POOL_RECYCLE", "300")
    kw = SubscriptionSettings().engine_pool_kwargs
    assert kw["pool_size"] == 2 and kw["max_overflow"] == 2 and kw["pool_recycle"] == 300


def test_engine_accepts_pool_kwargs():
    from sqlalchemy.ext.asyncio import create_async_engine
    s = SubscriptionSettings()
    e = create_async_engine(s.database_url, pool_pre_ping=True, **s.engine_pool_kwargs)
    assert e.pool.size() == s.db_pool_size
