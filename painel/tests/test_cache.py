"""Histórico incremental com sobreposição e cache de imagens com limite."""
import unittest
from services.cache import DAY_MS, HistoryStore, ImageCache

NOW = 1_762_000_000.0  # segundos
NOW_MS = int(NOW * 1000)


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


class Remote:
    """Nó do RTDB ordenado por timestamp_ms; registra cada consulta e quantos itens ela devolveu."""
    def __init__(self):
        self.rows, self.queries = {}, []

    def add(self, key, ms):
        self.rows[key] = dict(id=key, timestamp_ms=ms)

    def __call__(self, start):
        result = {k: dict(v) for k, v in self.rows.items() if v['timestamp_ms'] >= start}
        self.queries.append((start, len(result)))
        return result


class HistoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.clock, self.remote = Clock(), Remote()
        self.store = HistoryStore(clock=self.clock)
        for i in range(10):
            self.remote.add(f'a{i}', NOW_MS - (10 - i) * 120_000)

    def fetch(self, hours=24):
        return self.store.fetch(self.remote, NOW_MS - hours * 3600_000)

    def test_cache_within_60s_does_not_query(self):
        self.assertEqual(len(self.fetch()), 10)
        self.clock.now += 30
        self.fetch()
        self.assertEqual(len(self.remote.queries), 1)

    def test_incremental_overlap_catches_late_item_and_dedupes(self):
        self.fetch()
        self.remote.add('nova', NOW_MS + 30_000)
        self.remote.add('atrasada', NOW_MS - 5 * 60_000)  # chegou depois, com horário antigo (dentro da sobreposição)
        self.clock.now += 61
        rows = self.fetch()
        ids = [r['id'] for r in rows]
        self.assertIn('nova', ids)
        self.assertIn('atrasada', ids)
        self.assertEqual(len(ids), len(set(ids)))
        start, returned = self.remote.queries[-1]
        self.assertEqual(start, NOW_MS - 120_000 - 10 * 60_000)  # 10 min antes do mais novo já conhecido (a9)
        self.assertLess(returned, 10)  # não reconsulta o período inteiro
        self.assertEqual([r['timestamp_ms'] for r in rows], sorted((r['timestamp_ms'] for r in rows), reverse=True))

    def test_full_reload_every_hour_recovers_older_late_items(self):
        self.fetch()
        self.remote.add('muito_atrasada', NOW_MS - 3 * 3600_000)  # fora da sobreposição
        self.clock.now += 61
        self.assertNotIn('muito_atrasada', [r['id'] for r in self.fetch()])
        self.clock.now += 3600
        self.assertIn('muito_atrasada', [r['id'] for r in self.fetch()])

    def test_full_reload_of_seven_days_is_spaced(self):
        self.store.fetch(self.remote, NOW_MS - 7 * DAY_MS)
        full_queries = lambda: sum(1 for start, _ in self.remote.queries if start == NOW_MS - 7 * DAY_MS)
        for _ in range(6):  # 6 h com consultas a cada 61 s seriam incrementais
            for _ in range(59):
                self.clock.now += 61
                self.store.fetch(self.remote, NOW_MS - 7 * DAY_MS)
        self.assertEqual(full_queries(), 1)
        self.clock.now += 3600 * 1.5
        self.store.fetch(self.remote, NOW_MS - 7 * DAY_MS)
        self.assertEqual(len([q for q in self.remote.queries if q[0] <= NOW_MS - 6 * DAY_MS]), 2)

    def test_period_filter_and_wider_period_triggers_reload(self):
        self.remote.add('ontem', NOW_MS - 30 * 3600_000)
        self.assertNotIn('ontem', [r['id'] for r in self.fetch(24)])
        self.assertEqual(len(self.fetch(6)), 10)
        self.assertIn('ontem', [r['id'] for r in self.fetch(72)])
        self.assertEqual(self.remote.queries[-1][0], NOW_MS - 72 * 3600_000)

    def test_cut_at_seven_days(self):
        self.remote.add('antiga', NOW_MS - 8 * DAY_MS)
        rows = self.store.fetch(self.remote, NOW_MS - 30 * DAY_MS)
        self.assertNotIn('antiga', [r['id'] for r in rows])
        self.assertEqual(self.remote.queries[-1][0], NOW_MS - 7 * DAY_MS)
        self.clock.now += 2 * 86400  # registros que envelhecem saem da memória
        self.store.fetch(self.remote, 0)
        self.assertTrue(all(r['timestamp_ms'] >= int(self.clock.now * 1000) - 7 * DAY_MS for r in self.store.records.values()))


class ImageCacheTests(unittest.TestCase):
    def test_lru_respects_max_entries(self):
        cache = ImageCache(max_entries=3)
        for i in range(5):
            cache.put(i, b'x')
        self.assertEqual(list(cache.items), [2, 3, 4])
        cache.get(2)
        cache.put(5, b'y')
        self.assertEqual(list(cache.items), [4, 2, 5])
        self.assertIsNone(cache.get(3))


if __name__ == '__main__':
    unittest.main()
