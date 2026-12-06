"""Read cache: tenant isolation, invalidation, fail-open, key hygiene."""

import pytest

from app import cache


class FakeRedis:
    def __init__(self):
        self.d = {}

    async def get(self, k):
        return self.d.get(k)

    async def set(self, k, v, ex=None, nx=False):
        if nx and k in self.d:
            return None
        self.d[k] = v
        return True

    async def incr(self, k):
        self.d[k] = str(int(self.d.get(k, 0)) + 1)

    async def expire(self, k, s):
        pass

    async def delete(self, k):
        self.d.pop(k, None)


class DeadRedis:
    async def get(self, *a, **k):
        raise ConnectionError("down")

    set = incr = expire = get


@pytest.fixture
def fake(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr(cache, "_enabled", lambda: True)
    monkeypatch.setattr(cache, "_get_client", lambda: r)
    cache.stats.clear()
    return r


async def _load(value, calls):
    calls.append(1)
    return value


async def test_tenants_never_share_entries(fake):
    calls = []
    a = await cache.get_or_set("tenant-a", "dashboard", ("x",), 30, lambda: _load({"sales": 1}, calls))
    b = await cache.get_or_set("tenant-b", "dashboard", ("x",), 30, lambda: _load({"sales": 2}, calls))
    assert a == {"sales": 1} and b == {"sales": 2}
    assert len(calls) == 2
    assert all("tenant-a" in k or "tenant-b" in k or ":gen:" in k for k in fake.d)


async def test_hit_then_invalidate(fake):
    calls = []
    await cache.get_or_set("t1", "dashboard", ("s",), 30, lambda: _load({"n": 1}, calls))
    again = await cache.get_or_set("t1", "dashboard", ("s",), 30, lambda: _load({"n": 99}, calls))
    assert again == {"n": 1} and len(calls) == 1
    await cache.invalidate("t1", "dashboard")
    fresh = await cache.get_or_set("t1", "dashboard", ("s",), 30, lambda: _load({"n": 2}, calls))
    assert fresh == {"n": 2}
    assert cache.snapshot()["dashboard"]["hit"] == 1


async def test_invalidating_one_tenant_leaves_another(fake):
    calls = []
    await cache.get_or_set("t1", "dashboard", ("s",), 30, lambda: _load({"n": 1}, calls))
    await cache.get_or_set("t2", "dashboard", ("s",), 30, lambda: _load({"n": 2}, calls))
    await cache.invalidate("t1", "dashboard")
    kept = await cache.get_or_set("t2", "dashboard", ("s",), 30, lambda: _load({"n": 3}, calls))
    assert kept == {"n": 2}


async def test_different_scope_parts_do_not_collide(fake):
    calls = []
    a = await cache.get_or_set("t1", "dashboard", (None, ["s1"]), 30, lambda: _load({"v": "a"}, calls))
    b = await cache.get_or_set("t1", "dashboard", (None, ["s2"]), 30, lambda: _load({"v": "b"}, calls))
    assert a != b


async def test_redis_down_is_not_an_error(monkeypatch):
    monkeypatch.setattr(cache, "_enabled", lambda: True)
    monkeypatch.setattr(cache, "_get_client", lambda: DeadRedis())
    calls = []
    got = await cache.get_or_set("t1", "dashboard", ("s",), 30, lambda: _load({"ok": True}, calls))
    assert got == {"ok": True}
    await cache.invalidate("t1", "dashboard")  # must not raise


def test_key_requires_tenant_and_hashes_odd_input():
    with pytest.raises(ValueError):
        cache.make_key("", "dashboard", 0, "x")
    k = cache.make_key("t1", "dashboard", 0, "a b*c\n")
    assert " " not in k and "*" not in k and "\n" not in k


async def test_evicted_generation_never_revives_old_entries(fake):
    calls = []
    await cache.get_or_set("t1", "dashboard", ("s",), 30, lambda: _load({"n": 1}, calls))
    await cache.invalidate("t1", "dashboard")
    await cache.get_or_set("t1", "dashboard", ("s",), 30, lambda: _load({"n": 2}, calls))
    for k in [k for k in fake.d if ":gen:" in k]:
        del fake.d[k]  # Redis evicted the generation key
    import asyncio
    await asyncio.sleep(0.01)
    after = await cache.get_or_set("t1", "dashboard", ("s",), 30, lambda: _load({"n": 3}, calls))
    assert after == {"n": 3}


async def test_cross_worker_lock_makes_second_worker_wait_for_first(fake):
    import asyncio

    calls = []

    async def slow():
        calls.append(1)
        await asyncio.sleep(0.3)
        return {"n": 1}

    # Simulate a second worker: it has its own in-process state but shares Redis.
    first = asyncio.create_task(cache.get_or_set("t1", "dashboard", ("s",), 30, slow, lock_wait_seconds=5))
    await asyncio.sleep(0.05)
    saved = dict(cache._inflight)
    cache._inflight.clear()
    second = await cache.get_or_set("t1", "dashboard", ("s",), 30, slow, lock_wait_seconds=5)
    cache._inflight.update(saved)
    assert (await first) == {"n": 1} and second == {"n": 1}
    assert len(calls) == 1


async def test_stale_entry_is_served_at_once_and_refreshed_in_background(fake):
    import asyncio

    calls = []

    async def first():
        calls.append("first")
        return {"v": 1}

    async def refresh():
        calls.append("refresh")
        await asyncio.sleep(0.1)
        return {"v": 2}

    args = ("t1", "dashboard", ("s",), 1)
    await cache.get_or_set(*args, first, stale_seconds=30, refresh_loader=refresh)
    await asyncio.sleep(1.2)  # past fresh time, inside the stale window
    t0 = asyncio.get_running_loop().time()
    served = await cache.get_or_set(*args, first, stale_seconds=30, refresh_loader=refresh)
    assert asyncio.get_running_loop().time() - t0 < 0.08  # did not wait for the rebuild
    assert served == {"v": 1}  # old value, immediately
    await asyncio.sleep(0.4)
    fresh = await cache.get_or_set(*args, first, stale_seconds=30, refresh_loader=refresh)
    assert fresh == {"v": 2}
    assert calls.count("refresh") == 1 and calls.count("first") == 1


async def test_stale_refresh_runs_once_even_if_many_ask(fake):
    import asyncio

    calls = []

    async def refresh():
        calls.append(1)
        await asyncio.sleep(0.2)
        return {"v": 2}

    async def first():
        return {"v": 1}

    args = ("t1", "dashboard", ("s",), 1)
    await cache.get_or_set(*args, first, stale_seconds=30, refresh_loader=refresh)
    await asyncio.sleep(1.2)
    got = await asyncio.gather(*(cache.get_or_set(*args, first, stale_seconds=30, refresh_loader=refresh) for _ in range(20)))
    assert all(g == {"v": 1} for g in got)
    await asyncio.sleep(0.5)
    assert len(calls) == 1


async def test_failed_refresh_keeps_serving_stale_and_never_raises(fake):
    import asyncio

    async def first():
        return {"v": 1}

    async def boom():
        raise RuntimeError("db down")

    args = ("t1", "dashboard", ("s",), 1)
    await cache.get_or_set(*args, first, stale_seconds=30, refresh_loader=boom)
    await asyncio.sleep(1.2)
    assert (await cache.get_or_set(*args, first, stale_seconds=30, refresh_loader=boom)) == {"v": 1}
    await asyncio.sleep(0.2)
    assert (await cache.get_or_set(*args, first, stale_seconds=30, refresh_loader=boom)) == {"v": 1}
