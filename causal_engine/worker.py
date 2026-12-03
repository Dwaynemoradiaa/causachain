"""Single collector process for the multi-worker Compose API."""
import asyncio
import signal
try:
    from .main import collector_session
except ImportError:
    from main import collector_session

async def main():
    stopped=asyncio.Event()
    loop=asyncio.get_running_loop()
    for sig in (signal.SIGTERM,signal.SIGINT):
        try: loop.add_signal_handler(sig,stopped.set)
        except NotImplementedError: pass
    async with collector_session():
        await stopped.wait()

if __name__=="__main__":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
