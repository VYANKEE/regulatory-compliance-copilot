"""Start-up order and config for the background job path.

- The LangGraph checkpointer must exist before a job opens a DB session: on a
  fresh Postgres, PostgresSaver.setup() runs CREATE INDEX CONCURRENTLY, which
  waits for every open transaction -- including the job's own session.
- The worker must run RQ's scheduler, or job-level retries never re-enqueue.
- The agents' chat model comes from settings, not a hard-coded retired id.
"""

from unittest import mock

import graph
from app.core.config import Settings
from app.jobs import tasks, worker


def test_job_sets_up_checkpointer_before_opening_db_session():
    calls = []
    session = mock.MagicMock()
    session.get.return_value = None  # thread deleted -> job returns early

    with (
        mock.patch.object(graph, "ensure_checkpointer", side_effect=lambda: calls.append("checkpointer")),
        mock.patch.object(tasks, "SessionLocal", side_effect=lambda: calls.append("session") or session),
    ):
        tasks.run_analysis_job("t1", "circ", "policy.pdf")

    assert calls == ["checkpointer", "session"]


def test_worker_sets_up_checkpointer_and_runs_scheduler():
    calls = []

    class FakeWorker:
        def __init__(self, queues, connection):
            pass

        def work(self, **kwargs):
            calls.append(("work", kwargs))

    with (
        mock.patch.object(worker.redis, "from_url"),
        mock.patch.object(graph, "ensure_checkpointer", side_effect=lambda: calls.append("checkpointer")),
        mock.patch.object(worker, "Worker", FakeWorker),
        mock.patch.object(worker, "SimpleWorker", FakeWorker),
    ):
        worker.main()

    assert calls == ["checkpointer", ("work", {"with_scheduler": True})]


def test_chat_model_default_is_not_the_retired_one():
    assert Settings(_env_file=None).nvidia_chat_model != "nvidia/nemotron-3-super-120b-a12b"


def test_chat_model_can_be_overridden_from_env(monkeypatch):
    monkeypatch.setenv("NVIDIA_CHAT_MODEL", "nvidia/some-other-model")
    assert Settings(_env_file=None).nvidia_chat_model == "nvidia/some-other-model"
