"""One panel, one worker.

The panel can only do one thing at a time, and a refresh takes about eleven
seconds, so everything that draws goes through here. Requests that arrive while
a refresh is running are queued rather than refused, except button presses that
ask for the same thing: pressing "next" three times while the panel is busy
should move three times, not queue three stale refreshes.

Nothing in this module touches hardware: it takes a callable that draws.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

Draw = Callable[[], Awaitable[None]]


@dataclass
class Job:
    """A queued piece of work, for status reporting."""

    name: str
    state: str = "queued"
    error: str | None = None
    future: asyncio.Future | None = field(default=None, repr=False)


class Worker:
    """Serialises everything that draws on the panel."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[tuple[Job, Draw]] = asyncio.Queue()
        self._task: asyncio.Task | None = None
        self.busy = False
        self.last_error: str | None = None

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="panel-worker")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    @property
    def pending(self) -> int:
        return self._queue.qsize()

    async def submit(self, name: str, draw: Draw) -> None:
        """Queue ``draw`` and wait for it to finish.

        Waiting means a caller can report success honestly: an upload only
        claims to be on the panel once the panel has the pixels.
        """
        job = Job(name=name)
        job.future = asyncio.get_running_loop().create_future()
        await self._queue.put((job, draw))
        await job.future

    async def _run(self) -> None:
        while True:
            job, draw = await self._queue.get()
            job.state = "running"
            self.busy = True
            try:
                await draw()
            except Exception as error:
                job.state = "failed"
                job.error = str(error)
                self.last_error = str(error)
                logger.exception("job %s failed", job.name)
                if job.future is not None and not job.future.done():
                    job.future.set_exception(error)
            else:
                job.state = "done"
                if job.future is not None and not job.future.done():
                    job.future.set_result(None)
            finally:
                self.busy = False
                self._queue.task_done()
