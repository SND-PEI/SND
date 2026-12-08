"""PYTHONPATH=.:backend python -m worker.diagnosis.queue [--once]."""
import argparse
import asyncio
from pathlib import Path
from dotenv import load_dotenv
from app.db.session import session_factory
from app.diagnosis_worker import run_next,recover


async def execute(once):
    factory=session_factory()
    while True:
        await recover(factory)
        worked=await run_next(factory)
        if once:return
        if not worked:await asyncio.sleep(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once',action='store_true')
    load_dotenv(Path(__file__).resolve().parents[2]/'.env',override=False)
    asyncio.run(execute(parser.parse_args().once))
