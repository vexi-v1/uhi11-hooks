"""Disk-cached, batched eth_call at historical blocks (archive). Results cached in ./cache/calls-<name>.json.gz.

Each key is (to, data, block). A value is the hex result, or "ERR:<message>" for a revert (message redacted).
Rate-limit errors are retried, never cached.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import dr_common as D
from rpcx import redact

RATE_WORDS = ("rate", "rps", "exceeded", "429", "too many", "limit exceeded", "timeout", "temporar", "capacity")


class CallCache:
    def __init__(self, r, name):
        self.r = r
        self.f = D.CACHE / f"calls-{name}.json.gz"
        self.m = D.read_json(self.f) if self.f.exists() else {}
        # never keep a rate-limit answer as a result
        self.m = {k: v for k, v in self.m.items() if not (v.startswith("ERR:") and any(w in v.lower() for w in RATE_WORDS))}
        self.lock = threading.Lock()
        self.new = 0

    @staticmethod
    def key(to, data, block):
        return f"{to.lower()}|{block}|{data}"

    def get(self, to, data, block):
        return self.m.get(self.key(to, data, block))

    def _batch(self, items):
        payload = [{"jsonrpc": "2.0", "id": i, "method": "eth_call", "params": [{"to": to, "data": data}, hex(b)]}
                   for i, (to, data, b) in enumerate(items)]
        for attempt in range(10):
            out = self.r._post(payload)
            if isinstance(out, dict):
                time.sleep(1 + attempt)
                continue
            byid = {o.get("id"): o for o in out}
            res, retry = {}, []
            for i, it in enumerate(items):
                o = byid.get(i)
                if o is None:
                    retry.append(i)
                elif "error" in o:
                    msg = redact(o["error"])
                    if any(w in msg.lower() for w in RATE_WORDS):
                        retry.append(i)
                    else:
                        res[i] = "ERR:" + msg[:300]
                else:
                    res[i] = o["result"]
            if not retry:
                return [res[i] for i in range(len(items))]
            time.sleep(1 + attempt)
            if len(retry) < len(items):
                sub = self._batch([items[i] for i in retry])
                for i, v in zip(retry, sub):
                    res[i] = v
                return [res[i] for i in range(len(items))]
        raise RuntimeError("eth_call batch retries exhausted")

    def fetch(self, items, threads=4, chunk=10):
        """items: iterable of (to, data, block). Fills the cache; returns nothing."""
        need = []
        seen = set()
        for to, data, b in items:
            k = self.key(to, data, b)
            if k not in self.m and k not in seen:
                seen.add(k)
                need.append((to, data, b))
        chunks = [need[i:i + chunk] for i in range(0, len(need), chunk)]
        t0 = time.time()

        def one(c):
            vals = self._batch(c)
            with self.lock:
                for (to, data, b), v in zip(c, vals):
                    self.m[self.key(to, data, b)] = v
                self.new += len(c)
                if self.new % 1000 < len(c):
                    print(f"    calls {self.new}/{len(need)} {time.time() - t0:.0f}s", flush=True)
                    self.save()

        with ThreadPoolExecutor(threads) as ex:
            list(ex.map(one, chunks))
        self.save()

    def save(self):
        D.write_json(self.f, self.m, gz=True)
