"""The LangGraph checkpointer. Runs on SQLite, or on SQL Server with TEST_DATABASE_URL."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    Checkpoint,
    CheckpointMetadata,
    empty_checkpoint,
)

from doc_agent.config import Settings
from doc_agent.storage.checkpoints import SqlCheckpointSaver
from doc_agent.storage.repository import create_db_engine

SPECIAL_CHANNEL = next(iter(WRITES_IDX_MAP))


@pytest.fixture
def saver(settings: Settings) -> Iterator[SqlCheckpointSaver]:
    engine = create_db_engine(settings.database_url, settings.database_password.get_secret_value())
    yield SqlCheckpointSaver(engine)
    engine.dispose()


@pytest.fixture
def thread() -> RunnableConfig:
    return {"configurable": {"thread_id": str(uuid.uuid4()), "checkpoint_ns": ""}}


def _checkpoint(checkpoint_id: str, **channel_values: Any) -> Checkpoint:
    checkpoint = empty_checkpoint()
    checkpoint["id"] = checkpoint_id
    checkpoint["channel_values"] = channel_values
    return checkpoint


def _metadata(step: int) -> CheckpointMetadata:
    return {"source": "loop", "step": step}


def _save(
    saver: SqlCheckpointSaver, config: RunnableConfig, checkpoint_id: str, step: int, **values: Any
) -> RunnableConfig:
    return saver.put(config, _checkpoint(checkpoint_id, **values), _metadata(step), {})


def test_unknown_thread_has_no_checkpoint(
    saver: SqlCheckpointSaver, thread: RunnableConfig
) -> None:
    assert saver.get_tuple(thread) is None
    assert list(saver.list(thread)) == []


def test_latest_checkpoint_is_returned_with_its_parent(
    saver: SqlCheckpointSaver, thread: RunnableConfig
) -> None:
    first = _save(saver, thread, "0001", 0, topic="first")
    second = _save(saver, first, "0002", 1, topic="second")

    found = saver.get_tuple(thread)

    assert found is not None
    assert found.config == second
    assert found.checkpoint["channel_values"] == {"topic": "second"}
    assert found.metadata["step"] == 1
    assert found.parent_config == first
    assert found.pending_writes == []


def test_checkpoint_is_found_by_id(saver: SqlCheckpointSaver, thread: RunnableConfig) -> None:
    first = _save(saver, thread, "0001", 0, topic="first")
    _save(saver, first, "0002", 1, topic="second")

    found = saver.get_tuple(first)

    assert found is not None
    assert found.checkpoint["channel_values"] == {"topic": "first"}
    assert found.parent_config is None


def test_saving_the_same_id_replaces_it(saver: SqlCheckpointSaver, thread: RunnableConfig) -> None:
    _save(saver, thread, "0001", 0, topic="draft")
    _save(saver, thread, "0001", 0, topic="final")

    stored = list(saver.list(thread))

    assert len(stored) == 1
    assert stored[0].checkpoint["channel_values"] == {"topic": "final"}


def test_messages_and_binary_values_survive_a_round_trip(
    saver: SqlCheckpointSaver, thread: RunnableConfig
) -> None:
    payload = bytes(range(256)) * 400  # ~100 KB: larger than one database page
    _save(saver, thread, "0001", 0, messages=[HumanMessage("héllo ✓ 日本語")], blob=payload)

    found = saver.get_tuple(thread)

    assert found is not None
    values = found.checkpoint["channel_values"]
    assert values["messages"][0].content == "héllo ✓ 日本語"
    assert values["blob"] == payload


def test_pending_writes_are_stored_in_order_and_not_overwritten(
    saver: SqlCheckpointSaver, thread: RunnableConfig
) -> None:
    config = _save(saver, thread, "0001", 0)
    saver.put_writes(config, [("alpha", 1), ("beta", {"n": 2})], task_id="task-b", task_path="b")
    saver.put_writes(config, [("gamma", None)], task_id="task-a", task_path="a")
    saver.put_writes(config, [("alpha", "changed")], task_id="task-b", task_path="b")

    found = saver.get_tuple(config)

    assert found is not None
    assert found.pending_writes == [
        ("task-a", "gamma", None),
        ("task-b", "alpha", 1),
        ("task-b", "beta", {"n": 2}),
    ]


def test_special_channel_writes_are_overwritten(
    saver: SqlCheckpointSaver, thread: RunnableConfig
) -> None:
    config = _save(saver, thread, "0001", 0)
    saver.put_writes(config, [(SPECIAL_CHANNEL, "first")], task_id="task")
    saver.put_writes(config, [(SPECIAL_CHANNEL, "second")], task_id="task")

    found = saver.get_tuple(config)

    assert found is not None
    assert found.pending_writes == [("task", SPECIAL_CHANNEL, "second")]


def test_list_is_newest_first_and_can_be_narrowed(
    saver: SqlCheckpointSaver, thread: RunnableConfig
) -> None:
    config = thread
    for step, checkpoint_id in enumerate(["0001", "0002", "0003", "0004"]):
        config = _save(saver, config, checkpoint_id, step)

    def ids(**options: Any) -> list[str]:
        return [found.checkpoint["id"] for found in saver.list(thread, **options)]

    assert ids() == ["0004", "0003", "0002", "0001"]
    assert ids(limit=2) == ["0004", "0003"]
    assert ids(before={"configurable": {"checkpoint_id": "0003"}}) == ["0002", "0001"]
    assert ids(filter={"step": 1}) == ["0002"]
    assert ids(filter={"source": "loop"}, limit=1) == ["0004"]
    assert ids(filter={"step": 99}) == []


def test_delete_thread_removes_only_that_thread(
    saver: SqlCheckpointSaver, thread: RunnableConfig
) -> None:
    other: RunnableConfig = {"configurable": {"thread_id": str(uuid.uuid4()), "checkpoint_ns": ""}}
    config = _save(saver, thread, "0001", 0)
    saver.put_writes(config, [("alpha", 1)], task_id="task")
    _save(saver, other, "0001", 0)

    saver.delete_thread(thread["configurable"]["thread_id"])

    assert saver.get_tuple(thread) is None
    assert saver.get_tuple(config) is None
    assert saver.get_tuple(other) is not None


async def test_async_methods_do_the_same_work(
    saver: SqlCheckpointSaver, thread: RunnableConfig
) -> None:
    config = await saver.aput(thread, _checkpoint("0001", topic="async"), _metadata(0), {})
    await saver.aput_writes(config, [("alpha", 1)], task_id="task")

    found = await saver.aget_tuple(thread)
    listed = [item async for item in saver.alist(thread)]

    assert found is not None
    assert found.checkpoint["channel_values"] == {"topic": "async"}
    assert found.pending_writes == [("task", "alpha", 1)]
    assert [item.config for item in listed] == [config]

    await saver.adelete_thread(thread["configurable"]["thread_id"])
    assert await saver.aget_tuple(thread) is None


def test_versions_increase_and_sort_as_strings(saver: SqlCheckpointSaver) -> None:
    first = saver.get_next_version(None, None)
    second = saver.get_next_version(first, None)
    eleventh = first
    for _ in range(10):
        eleventh = saver.get_next_version(eleventh, None)

    assert first < second < eleventh
    assert int(eleventh.split(".")[0]) == 11
