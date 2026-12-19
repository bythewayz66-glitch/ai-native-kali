"""The semantic embedder measured against a *real* model endpoint.

Phase 7 proved the harness discriminates by plugging in a hand-built stand-in
(:class:`SynonymEmbedder`) and checking the number moved. That proved the *rig*
works; it did not prove a real embedding model helps, because no model was ever
reachable in CI.

This module closes that gap. It runs the same D5 harness against a real model:
a live Ollama-compatible endpoint when one is reachable, otherwise the local
fastembed ONNX transformer (``BAAI/bge-small-en-v1.5``) provisioned through
requirements-dev. There is no skip path - a machine with neither backend fails
these tests loudly rather than reporting green without measuring anything. The
recorded Ollama result (see ``docs/VERIFICATION.md``) is recall@3 semantic
0.25 -> 1.00, a +0.75 delta, from ``nomic-embed-text``; bge-small measures the
same 1.00 semantic / 1.00 lexical recall@3 on this corpus.
"""
from __future__ import annotations

import os

import pytest

from memory_store.quality import builtin_corpus, measure_with
from memory_store.vector import FastEmbedEmbedder, HashingEmbedder, OllamaEmbedder

#: Where a live endpoint is expected. Overridable so a build host can point the
#: test at its own service.
EMBED_URL = os.environ.get("MEMORY_EMBED_URL", "http://127.0.0.1:11434")
EMBED_MODEL = os.environ.get("MEMORY_EMBED_MODEL", "nomic-embed-text")

#: A real embedding model on a CPU-only host is genuinely slow: ``nomic-embed-text``
#: measured ~34 s per call on this 2-core sandbox, and the harness makes 13 calls
#: per ``measure_with`` (5 memories + 8 probes). The default 60 s timeout is a
#: statement about a *stub* embedder, not a real one, so these tests carry their
#: own budget rather than being marked as failures for being honest.
pytestmark = pytest.mark.timeout(1800)


def _live_embedder():
    """A real model embedder: Ollama endpoint if one answers, else the local
    fastembed ONNX transformer (provisioned via requirements-dev + model
    cache; CI warms the cache before running the suite).

    There is deliberately no skip path: if neither real backend is available
    the test fails loudly, because a skipped semantic-recall test is exactly
    how the hashing baseline went unmeasured. The assertions are identical
    for either backend.
    """
    impl = OllamaEmbedder(model=EMBED_MODEL, base_url=EMBED_URL, timeout=120.0)
    try:
        reachable = impl.available()
    except Exception:  # noqa: BLE001 - fall through to the local model
        reachable = False
    if reachable:
        return impl
    return FastEmbedEmbedder()


class TestRealSemanticEmbedder:
    def test_a_real_model_beats_the_lexical_baseline_on_semantics(self):
        """The claim the whole swap rests on, measured rather than asserted.

        The lexical baseline scores 0.25 on the semantic family (one accidental
        collision out of four). A real embedding model must do strictly better,
        or bundling it is not worth the bytes.
        """
        memories, probes = builtin_corpus()
        hashing = measure_with(HashingEmbedder(), memories, probes, k=3)
        semantic = measure_with(_live_embedder(), memories, probes, k=3)

        assert semantic.by_family("semantic")["recall_at_k"] > hashing.by_family("semantic")["recall_at_k"]
        assert semantic.by_family("semantic")["recall_at_k"] > 0.25

    def test_a_real_model_does_not_cost_lexical_recall(self):
        """An improvement that trades away lexical recall is a trade, not a win."""
        memories, probes = builtin_corpus()
        hashing = measure_with(HashingEmbedder(), memories, probes, k=3)
        semantic = measure_with(_live_embedder(), memories, probes, k=3)
        assert semantic.by_family("lexical")["recall_at_k"] >= hashing.by_family("lexical")["recall_at_k"]

    def test_the_real_backend_reports_itself_as_not_degraded(self):
        """If the endpoint answered, the embedder must not be silently falling
        back to hashing - a degraded backend would make the numbers above a
        measurement of the *fallback*, not the model."""
        impl = _live_embedder()
        impl.encode("probe")
        assert impl.degraded is False
        assert impl.name in (f"ollama:{EMBED_MODEL}", "fastembed:BAAI/bge-small-en-v1.5")

    def test_the_real_backend_returns_a_usable_vector(self):
        impl = _live_embedder()
        vector = impl.encode("SMB file sharing is exposed on the file server")
        assert isinstance(vector, list) and len(vector) > 0
        assert all(isinstance(v, float) for v in vector)
