"""Stateless wire references, acknowledged only by an in-memory client."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from copy import deepcopy
from typing import Any

from .utils import sha256_hex

Row = dict[str, Any]
_FIELDS = ("schema_slice", "boundaries", "lessons")


def _contexts(response: Row) -> Iterator[Row]:
    if "next_context" in response:
        yield response["next_context"]
    elif "tasks" in response:
        yield from response["tasks"]
    else:
        yield response


def _block(ctx: Row) -> Row:
    return {k: ctx[k] for k in _FIELDS if k in ctx}


def _digest(ctx: Row, block: Row) -> str:
    admission = ctx["admission"]
    scope = [admission.get(k) for k in ("root", "actor", "runner", "runtime", "action", "contract_sha256")]
    return sha256_hex(["esaa.context.v1", scope, block])


def reference_contexts(response: Row, known: list[str]) -> None:
    """Apply after all decisions and hashes, never to an agent envelope or stored event."""
    for ctx in _contexts(response):
        if "schema_slice" not in ctx or not ctx.get("admission", {}).get("contract_sha256"):
            continue
        block = _block(ctx)
        digest = _digest(ctx, block)
        if digest in known:
            for key in block:
                del ctx[key]
            ctx["context_ref"] = digest
        else:
            ctx["context_sha256"] = digest


class ContextSession:
    """One per model conversation. No persistent state or implicit re-execution."""

    def __init__(self, capacity: int = 4) -> None:
        if not 1 <= capacity <= 32:
            raise ValueError("capacity must be 1..32")
        self.capacity = capacity
        self._cache: dict[str, Row] = {}

    def options(self) -> list[str]:
        return [arg for digest in self._cache or ["new"] for arg in ("--known-context", digest)]

    def accept(self, response: Row) -> Row:
        """Restore acknowledged blocks on a copy. Never cache live task state."""
        restored = deepcopy(response)
        pending = {}
        for ctx in _contexts(restored):
            if "context_ref" in ctx:
                digest = ctx.pop("context_ref")
                block = self._cache.get(digest)
                if block is None or _block(ctx) or "context_sha256" in ctx or _digest(ctx, block) != digest:
                    raise ValueError("unknown or invalid context reference")
                ctx.update(deepcopy(block))
                pending[digest] = block
            elif "context_sha256" in ctx:
                digest = ctx.pop("context_sha256")
                block = _block(ctx)
                if "schema_slice" not in block or _digest(ctx, block) != digest:
                    raise ValueError("invalid context digest")
                pending[digest] = deepcopy(block)
        for digest, block in pending.items():
            self._cache.pop(digest, None)
            self._cache[digest] = block
        while len(self._cache) > self.capacity:
            del self._cache[next(iter(self._cache))]
        return restored

    def exchange(self, fetch: Callable[[list[str]], Row], *, expand: bool = False) -> Row:
        """Call fetch once. Send the short form to a model retaining earlier responses."""
        response = fetch(self.options())
        restored = self.accept(response)
        return restored if expand else response
