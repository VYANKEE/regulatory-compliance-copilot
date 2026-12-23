"""
RQ worker entrypoint. Run from `backend/` with venv active:

    python -m app.jobs.worker

Multiple worker processes can run at once (RQ ensures one job goes to only
one worker) for horizontal throughput.

RQ's default Worker forks a child process per job (isolation: one crashed
job doesn't take down the worker), but os.fork() doesn't exist on Windows.
SimpleWorker runs jobs in-process instead, so it's used on Windows; Linux
deployments get the fully-isolated Worker. Chosen automatically by platform.
"""

import sys

import redis
from rq import Worker
from rq.worker import SimpleWorker

from ..core.config import get_settings


def main() -> None:
    settings = get_settings()
    conn = redis.from_url(settings.redis_url)
    worker_cls = SimpleWorker if sys.platform == "win32" else Worker
    # Set up the LangGraph checkpointer before the first job opens a DB
    # session -- see graph.ensure_checkpointer() for why this can't be lazy.
    from . import tasks  # noqa: F401  (puts app/agents on sys.path)
    import graph

    graph.ensure_checkpointer()

    worker = worker_cls(["analysis"], connection=conn)
    print(f"RQ worker starting ({worker_cls.__name__}), listening on queue: analysis")
    # with_scheduler=True: the job-level Retry(interval=[120, 300]) set in
    # api/routes/analysis.py puts failed jobs in RQ's scheduled registry, and
    # only a scheduler moves them back onto the queue. Without it a retried
    # analysis would sit in "pending" forever.
    worker.work(with_scheduler=True)


if __name__ == "__main__":
    main()
