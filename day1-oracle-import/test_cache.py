"""Query embedding cache behavior and Document Librarian integration."""

from array import array
import re
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from cache import QueryEmbeddingCache
from golden_fixtures import FixtureCursor, fixture_services
import research_desk as ui


class QueryEmbeddingCacheTests(TestCase):
    def test_batches_distinct_misses_and_preserves_query_order(self):
        cache = QueryEmbeddingCache()
        embed = Mock(side_effect=[[array("f", [1]), array("f", [2])], [array("f", [3])]])
        first, hits, misses = cache.get_or_embed(["a", "b", "a"], embed, namespace=("model",))
        self.assertEqual(([list(vector) for vector in first], hits, misses), ([[1], [2], [1]], 0, 2))
        embed.assert_called_once_with(["a", "b"])

        first[0][0] = 99
        second, hits, misses = cache.get_or_embed(["c", "a", "b"], embed, namespace=("model",))
        self.assertEqual(([list(vector) for vector in second], hits, misses), ([[3], [1], [2]], 2, 1))
        embed.assert_called_with(["c"])

    def test_expires_entries_and_separates_model_settings(self):
        now = Mock(return_value=10)
        cache = QueryEmbeddingCache(ttl_seconds=5)
        embed = Mock(return_value=[array("f", [1])])
        with patch("cache.monotonic", now):
            cache.get_or_embed(["outlook"], embed, namespace=("first-model",))
            cache.get_or_embed(["outlook"], embed, namespace=("second-model",))
            now.return_value = 14
            _, hits, misses = cache.get_or_embed(["outlook"], embed, namespace=("first-model",))
            self.assertEqual((hits, misses), (1, 0))
            now.return_value = 15
            _, hits, misses = cache.get_or_embed(["outlook"], embed, namespace=("first-model",))
            self.assertEqual((hits, misses), (0, 1))
        self.assertEqual(embed.call_count, 3)

    def test_evicts_least_recently_used_entry(self):
        cache = QueryEmbeddingCache(max_entries=2)
        embed = Mock(return_value=[array("f", [1])])
        for query in ("a", "b", "a", "c", "a", "b"):
            cache.get_or_embed([query], embed, namespace=("model",))
        self.assertEqual([call.args[0] for call in embed.call_args_list], [["a"], ["b"], ["c"], ["b"]])

    def test_failed_or_incomplete_batch_is_not_cached(self):
        cache = QueryEmbeddingCache()
        embed = Mock(side_effect=[RuntimeError("OCI unavailable"), [array("f", [1])],
                                  [array("f", [1]), array("f", [2])]])
        for error in (RuntimeError, ValueError):
            with self.assertRaises(error):
                cache.get_or_embed(["a", "b"], embed, namespace=("model",))
        _, hits, misses = cache.get_or_embed(["a", "b"], embed, namespace=("model",))
        self.assertEqual((hits, misses), (0, 2))
        self.assertEqual([call.args[0] for call in embed.call_args_list], [["a", "b"]] * 3)

    def test_repeated_chat_uses_cached_vectors_and_refreshes_oracle_evidence(self):
        question = (
            "What did Deccan Cement management say about the margin outlook "
            "in the FY27Q2 earnings-call transcript?"
        )
        original_execute = FixtureCursor.execute
        vector_searches = []

        def execute(cursor, sql, *args, **kwargs):
            if "VECTOR_DISTANCE(" in sql:
                vector_searches.append(kwargs.pop("query_vector"))
                sql = re.sub(r"ORDER BY VECTOR_DISTANCE[^\n]+\s+FETCH FIRST :candidate_limit ROWS ONLY",
                             "ORDER BY chunk_id LIMIT :candidate_limit", sql)
            return original_execute(cursor, sql, *args, **kwargs)

        def embed_batch(_client, _compartment, queries, _input_type):
            return [array("f", [1]) * ui.EMBEDDING_DIMENSIONS for _ in queries]

        client = SimpleNamespace(base_client=SimpleNamespace(endpoint="https://test.example"))
        with (fixture_services() as database,
              patch.object(FixtureCursor, "execute", execute),
              patch.object(ui, "inference_client", return_value=client),
              patch.object(ui, "embed", side_effect=embed_batch) as embed,
              patch.object(ui, "rerank_report_sources", side_effect=lambda *args: args[-1])):
            scope = ("Deccan Cement", "FY27Q2", "transcript")
            database.execute(
                "UPDATE report_chunks SET embedding = ? WHERE company = ? AND period = ? AND doc_type = ?",
                (b"test-vector", *scope),
            )
            app = AppTest.from_string("import research_desk; research_desk.main()", default_timeout=30).run()
            app.chat_input[0].set_value(question).run()
            self.assertFalse(app.error or app.exception)
            embed.assert_called_once()
            unique_queries = len(embed.call_args.args[2])
            self.assert_cache_progress(app, f"Query embedding cache · Hits 0 · Misses {unique_queries}")
            first_searches = len(vector_searches)
            self.assertGreater(first_searches, 0)

            marker = "Updated report evidence about margin outlook."
            database.execute(
                "UPDATE report_chunks SET chunk_text = ? || ' ' || chunk_text "
                "WHERE company = ? AND period = ? AND doc_type = ?", (marker, *scope),
            )
            app.chat_input[0].set_value(question).run()
            self.assertFalse(app.error or app.exception)
            embed.assert_called_once()
            self.assert_cache_progress(app, f"Query embedding cache · Hits {unique_queries} · Misses 0")
            self.assertEqual(len(vector_searches), 2 * first_searches)
            self.assertTrue(any(marker in source["excerpt"] for source in app.session_state["messages"][-1][3]))

    def assert_cache_progress(self, app, expected):
        details = app.session_state["messages"][-1][4]
        librarian = next(node for node in details.workflow.nodes if node.label == "Document Librarian")
        self.assertIn(expected, librarian.detail)
        self.assertTrue(any(expected in caption.value for caption in app.caption))
