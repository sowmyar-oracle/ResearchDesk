"""Bounded, session-local cache for query embeddings."""

from array import array
from collections import OrderedDict
from hashlib import sha256
from threading import Lock
from time import monotonic


class QueryEmbeddingCache:
    def __init__(self, *, ttl_seconds=600, max_entries=128):
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._entries = OrderedDict()
        self._lock = Lock()

    def get_or_embed(self, queries, embed_batch, *, namespace):
        """Embed distinct misses in one call and return fresh arrays in query order."""
        keys = [(namespace, sha256(query.encode("utf-8")).digest()) for query in queries]
        unique_queries = dict(zip(keys, queries, strict=True))
        vectors = {}
        with self._lock:
            now = monotonic()
            for key in unique_queries:
                entry = self._entries.get(key)
                if entry is None:
                    continue
                expires_at, vector = entry
                if now >= expires_at:
                    del self._entries[key]
                    continue
                self._entries.move_to_end(key)
                vectors[key] = vector

        missing = {key: query for key, query in unique_queries.items() if key not in vectors}
        if missing:
            embedded = embed_batch(list(missing.values()))
            new_vectors = {key: vector.tobytes() for key, vector in zip(missing, embedded, strict=True)}
            with self._lock:
                expires_at = monotonic() + self._ttl_seconds
                for key, vector in new_vectors.items():
                    self._entries[key] = (expires_at, vector)
                    self._entries.move_to_end(key)
                while len(self._entries) > self._max_entries:
                    self._entries.popitem(last=False)
            vectors.update(new_vectors)

        result = []
        for key in keys:
            vector = array("f")
            vector.frombytes(vectors[key])
            result.append(vector)
        return result, len(unique_queries) - len(missing), len(missing)
