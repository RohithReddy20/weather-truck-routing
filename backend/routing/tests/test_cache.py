from routing.cache import TTLCache


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_expired_entries_are_purged_on_write():
    clock = Clock()
    cache = TTLCache(ttl_seconds=10, maxsize=100, clock=clock)
    for k in range(5):
        cache.set(k, k)
    clock.now = 11
    cache.set("fresh", 1)
    assert len(cache) == 1 and cache.get(0) is None and cache.get("fresh") == 1


def test_maxsize_evicts_least_recently_used():
    cache = TTLCache(ttl_seconds=60, maxsize=2, clock=Clock())
    cache.set("a", 1)
    cache.set("b", 2)
    cache.get("a")
    cache.set("c", 3)
    assert cache.get("b") is None and cache.get("a") == 1 and cache.get("c") == 3
