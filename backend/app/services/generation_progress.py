"""Live notifications for generation jobs. The database supplies the replay snapshot."""

from asyncio import Queue
from collections import defaultdict
from contextlib import contextmanager

from app.models import GenerationJob

_subscribers: dict[str, set[Queue]] = defaultdict(set)


def publish(job: GenerationJob, revision: int, step: str | None = None) -> None:
    for subscriber in _subscribers.get(str(job.id), ()):
        subscriber.put_nowait((revision, job, step))


@contextmanager
def subscribe(job_id: str):
    queue = Queue()
    _subscribers[job_id].add(queue)
    try:
        yield queue
    finally:
        _subscribers[job_id].remove(queue)
        if not _subscribers[job_id]:
            del _subscribers[job_id]
