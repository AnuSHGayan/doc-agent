"""LangGraph checkpointer on the agent's own database.

LangGraph ships savers for SQLite and Postgres only. This one is written against SQLAlchemy
Core, so the same code runs on SQL Server (production) and on SQLite (unit tests). It follows
``langgraph.checkpoint.sqlite``: one row per checkpoint holding the serialized state, and one
row per pending write.
"""

import asyncio
import json
import random
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    PendingWrite,
    get_checkpoint_id,
    get_checkpoint_metadata,
    writes_sort_key,
)
from langgraph.checkpoint.serde.base import SerializerProtocol
from sqlalchemy import ColumnElement, Connection, Engine, and_, delete, insert, select, update

from doc_agent.storage.models import checkpoint_writes, checkpoints

# Named here because, inside the class, `list` is the method of that name.
_PendingWrites = list[PendingWrite]

_CHECKPOINT = checkpoints.c
_WRITE = checkpoint_writes.c


class SqlCheckpointSaver(BaseCheckpointSaver[str]):
    """Stores LangGraph checkpoints in the ``checkpoints`` and ``checkpoint_writes`` tables.

    The work is synchronous SQLAlchemy; the async methods LangGraph calls run it on a worker
    thread, so the event loop is never blocked on the database.
    """

    def __init__(self, engine: Engine, *, serde: SerializerProtocol | None = None) -> None:
        super().__init__(serde=serde)
        self._engine = engine

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """The checkpoint named by ``config``, or the thread's latest when it names none."""
        thread_id, namespace = _thread_of(config)
        with self._engine.connect() as conn:
            checkpoint_id = get_checkpoint_id(config) or self._latest_id(conn, thread_id, namespace)
            if checkpoint_id is None:
                return None
            return self._load(conn, thread_id, namespace, checkpoint_id)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        """Checkpoints newest first, optionally narrowed by thread, metadata and position."""
        query = (
            select(_CHECKPOINT.thread_id, _CHECKPOINT.checkpoint_ns, _CHECKPOINT.checkpoint_id)
            .where(*_list_conditions(config, before))
            .order_by(_CHECKPOINT.checkpoint_id.desc())
        )
        # A metadata filter is applied here, not in SQL, so the limit has to be too.
        if limit is not None and not filter:
            query = query.limit(limit)
        with self._engine.connect() as conn:
            # Keys first: SQL Server allows one open result per connection, and each
            # checkpoint needs a second query for its writes.
            keys = conn.execute(query).all()
            yielded = 0
            for thread_id, namespace, checkpoint_id in keys:
                if limit is not None and yielded >= limit:
                    return
                found = self._load(conn, thread_id, namespace, checkpoint_id)
                if found is None or not _matches(found.metadata, filter):
                    continue
                yielded += 1
                yield found

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,  # noqa: ARG002 - the whole checkpoint is stored each time
    ) -> RunnableConfig:
        """Save ``checkpoint`` (replacing one with the same id) and return its config."""
        thread_id, namespace = _thread_of(config)
        type_, blob = self.serde.dumps_typed(checkpoint)
        key = {
            "thread_id": thread_id,
            "checkpoint_ns": namespace,
            "checkpoint_id": checkpoint["id"],
        }
        values = {
            "parent_checkpoint_id": config["configurable"].get("checkpoint_id"),
            "type": type_,
            "checkpoint": blob,
            "metadata": json.dumps(get_checkpoint_metadata(config, metadata), ensure_ascii=False),
        }
        with self._engine.begin() as conn:
            # UPDATE-then-INSERT rather than a dialect-specific upsert (MERGE, ON CONFLICT).
            updated = conn.execute(
                update(checkpoints).where(_same_checkpoint(_CHECKPOINT, key)).values(**values)
            )
            if updated.rowcount == 0:
                conn.execute(insert(checkpoints).values(**key, **values))
        return {"configurable": key}

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        """Save a task's pending writes for the checkpoint named by ``config``."""
        thread_id, namespace = _thread_of(config)
        key = {
            "thread_id": thread_id,
            "checkpoint_ns": namespace,
            "checkpoint_id": str(config["configurable"]["checkpoint_id"]),
            "task_id": task_id,
        }
        same_task = and_(_same_checkpoint(_WRITE, key), _WRITE.task_id == task_id)
        # Special channels (errors, interrupts) keep one fixed slot and are overwritten;
        # ordinary writes are immutable once stored.
        overwrite = all(channel in WRITES_IDX_MAP for channel, _ in writes)
        with self._engine.begin() as conn:
            stored = set(conn.scalars(select(_WRITE.idx).where(same_task)))
            for position, (channel, value) in enumerate(writes):
                idx = WRITES_IDX_MAP.get(channel, position)
                type_, blob = self.serde.dumps_typed(value)
                values = {"task_path": task_path, "channel": channel, "type": type_, "value": blob}
                if idx not in stored:
                    conn.execute(insert(checkpoint_writes).values(**key, idx=idx, **values))
                elif overwrite:
                    conn.execute(
                        update(checkpoint_writes)
                        .where(same_task, _WRITE.idx == idx)
                        .values(**values)
                    )

    def delete_thread(self, thread_id: str) -> None:
        """Delete every checkpoint and write of ``thread_id``."""
        with self._engine.begin() as conn:
            conn.execute(delete(checkpoint_writes).where(_WRITE.thread_id == str(thread_id)))
            conn.execute(delete(checkpoints).where(_CHECKPOINT.thread_id == str(thread_id)))

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """Async :meth:`get_tuple`."""
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        """Async :meth:`list`. Reads the whole result on a worker thread, then yields it."""

        def collect() -> list[CheckpointTuple]:
            return list(self.list(config, filter=filter, before=before, limit=limit))

        for found in await asyncio.to_thread(collect):
            yield found

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        """Async :meth:`put`."""
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        """Async :meth:`put_writes`."""
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        """Async :meth:`delete_thread`."""
        await asyncio.to_thread(self.delete_thread, thread_id)

    def get_next_version(self, current: str | None, channel: None) -> str:  # noqa: ARG002
        """The next channel version: a zero-padded counter, so versions sort as strings."""
        counter = 0 if current is None else int(str(current).split(".")[0])
        # Not security-sensitive: the fraction only tells apart versions made concurrently.
        return f"{counter + 1:032}.{random.random():016}"  # noqa: S311

    def _latest_id(self, conn: Connection, thread_id: str, namespace: str) -> str | None:
        query = (
            select(_CHECKPOINT.checkpoint_id)
            .where(_CHECKPOINT.thread_id == thread_id, _CHECKPOINT.checkpoint_ns == namespace)
            .order_by(_CHECKPOINT.checkpoint_id.desc())
            .limit(1)
        )
        return conn.scalar(query)

    def _load(
        self, conn: Connection, thread_id: str, namespace: str, checkpoint_id: str
    ) -> CheckpointTuple | None:
        key = {"thread_id": thread_id, "checkpoint_ns": namespace, "checkpoint_id": checkpoint_id}
        row = conn.execute(
            select(
                _CHECKPOINT.parent_checkpoint_id,
                _CHECKPOINT.type,
                _CHECKPOINT.checkpoint,
                _CHECKPOINT.metadata,
            ).where(_same_checkpoint(_CHECKPOINT, key))
        ).first()
        if row is None:
            return None
        writes = conn.execute(
            select(
                _WRITE.task_id,
                _WRITE.channel,
                _WRITE.type,
                _WRITE.value,
                _WRITE.task_path,
                _WRITE.idx,
            ).where(_same_checkpoint(_WRITE, key))
        ).all()
        parent_id, type_, blob, metadata = row
        parent: RunnableConfig | None = (
            {"configurable": {**key, "checkpoint_id": parent_id}} if parent_id else None
        )
        return CheckpointTuple(
            config={"configurable": key},
            checkpoint=self.serde.loads_typed((type_, bytes(blob))),
            metadata=cast("CheckpointMetadata", json.loads(metadata)),
            parent_config=parent,
            pending_writes=self._pending_writes(writes),
        )

    def _pending_writes(self, rows: Sequence[Any]) -> _PendingWrites:
        ordered = sorted(rows, key=lambda r: writes_sort_key(r.task_path, r.task_id, r.idx))
        return [
            (r.task_id, r.channel, self.serde.loads_typed((r.type, bytes(r.value or b""))))
            for r in ordered
        ]


def _thread_of(config: RunnableConfig) -> tuple[str, str]:
    configurable = config["configurable"]
    return str(configurable["thread_id"]), str(configurable.get("checkpoint_ns", ""))


def _same_checkpoint(columns: Any, key: dict[str, str]) -> ColumnElement[bool]:
    return and_(
        columns.thread_id == key["thread_id"],
        columns.checkpoint_ns == key["checkpoint_ns"],
        columns.checkpoint_id == key["checkpoint_id"],
    )


def _list_conditions(
    config: RunnableConfig | None, before: RunnableConfig | None
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if config is not None:
        configurable = config["configurable"]
        conditions.append(_CHECKPOINT.thread_id == str(configurable["thread_id"]))
        namespace = configurable.get("checkpoint_ns")
        if namespace is not None:
            conditions.append(_CHECKPOINT.checkpoint_ns == namespace)
        if checkpoint_id := get_checkpoint_id(config):
            conditions.append(_CHECKPOINT.checkpoint_id == checkpoint_id)
    if before is not None and (before_id := get_checkpoint_id(before)):
        conditions.append(_CHECKPOINT.checkpoint_id < before_id)
    return conditions


def _matches(metadata: CheckpointMetadata, wanted: dict[str, Any] | None) -> bool:
    if not wanted:
        return True
    stored = cast("dict[str, Any]", metadata)
    return all(stored.get(name) == value for name, value in wanted.items())
