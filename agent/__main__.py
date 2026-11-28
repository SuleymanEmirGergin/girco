"""python -m agent: run the tick loop through the simulation, then idle."""
import asyncio
import os
import signal
import sys

from agent.loop import ROOT, run_forever


async def main(settings, run=run_forever) -> None:
    """SIGTERM/SIGINT cancel the run, so `docker compose stop` exits 0 at once instead of being SIGKILLed.
    Abandoning a tick mid-way is safe: open transactions roll back and the outbox resends stored bodies with
    their idempotency keys on the next start (the same path as a crash)."""
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, task.cancel)
        except (NotImplementedError, RuntimeError):  # Windows: asyncio.run already turns Ctrl+C into a cancel
            pass
    try:
        await run(settings)
    except asyncio.CancelledError:
        print("stopping on signal", flush=True)
    finally:
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.remove_signal_handler(sig)
            except (NotImplementedError, RuntimeError):
                pass


if __name__ == "__main__":
    os.chdir(ROOT)  # .env and the executor's cwd-relative KILL_FILE resolve against the repo root, like loop.kill_path
    if sys.platform == "win32":  # psycopg async cannot run on the Proactor loop
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    from agent.config import get_settings

    asyncio.run(main(get_settings()))
