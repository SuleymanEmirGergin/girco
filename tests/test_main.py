import asyncio
import os
import signal
import sys

import pytest

main_mod = pytest.importorskip("agent.__main__")


async def _forever(settings):
    await asyncio.Event().wait()


async def test_cancel_stops_cleanly():
    task = asyncio.create_task(main_mod.main(None, run=_forever))
    await asyncio.sleep(0.05)
    task.cancel()  # what the SIGTERM/SIGINT handler does
    assert await task is None  # swallowed: asyncio.run returns and the process exits 0


@pytest.mark.skipif(sys.platform == "win32", reason="loop signal handlers are POSIX only (docker runs Linux)")
async def test_sigterm_stops_cleanly():
    task = asyncio.create_task(main_mod.main(None, run=_forever))
    await asyncio.sleep(0.05)
    os.kill(os.getpid(), signal.SIGTERM)
    assert await asyncio.wait_for(task, 2) is None
