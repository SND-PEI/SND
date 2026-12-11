"""Operator CLI: real SSH probes and, by default, the real Skynet model."""
import argparse
import asyncio
import os
import sys
from uuid import uuid4
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError, TypeAdapter, Field
from typing import Annotated, Literal
from shared.models.network_spec import ContractModel
from shared.models.plugin import PluginMetadata

from shared.models.diagnosis import DiagnosisRequest
from worker.planner.client import PlannerError, SkynetClient, SkynetSettings
from .agent import DiagnosisAgent
from .session import DiagnosisSession
from .plugins import InMemoryPluginRepository, RegistryError
from .iperf import IperfQuery
from .presentation import report_text
from .reporting import save_report


class IperfTest(ContractModel):
    tool: Literal['iperf__run']
    arguments: IperfQuery


TESTS = TypeAdapter(Annotated[list[IperfTest], Field(max_length=8)])
PLUGINS = TypeAdapter(Annotated[list[PluginMetadata], Field(max_length=16)])


async def execute(request: DiagnosisRequest, *, checks_only=False, repository=None,
                  allow_active_probes=True, tests=(), allow_rag=False):
    tests = TESTS.validate_python(list(tests), strict=True)
    if tests and not checks_only:
        raise ValueError('explicit tests require checks-only mode')
    if checks_only:
        session = DiagnosisSession(request, repository, allow_active_probes=allow_active_probes)
        async with asyncio.timeout(300):
            await session.start()
            for test in tests:
                await session.execute(test.tool, test.arguments.model_dump())
        return dict(health=session.health, unavailable_initial_tools=sorted(session.missing_initial),
                    scope='executed checks and selected probes only; no performance acceptance thresholds',
                    evidence=[e.model_dump(mode='json') for e in session.evidence])
    settings = SkynetSettings.from_env()
    model = os.getenv('DIAGNOSIS_MODEL', '').strip()
    if model:
        settings = SkynetSettings.model_validate({**settings.model_dump(), 'model': model})
    return (await DiagnosisAgent(SkynetClient(settings), repository=repository,
                                allow_active_probes=allow_active_probes, allow_rag=allow_rag).run(request)).model_dump(mode='json')


def _read_config(path):
    if path.stat().st_size > 65536:
        raise ValueError('configuration too large')
    return path.read_text(encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description='SND Diagnosis: real VM/UE health probes and Skynet analysis')
    parser.add_argument('--request', type=Path, required=True, help='Trusted operator-owned DiagnosisRequest JSON')
    parser.add_argument('--checks-only', action='store_true', help='Run real SSH probes without contacting the model')
    parser.add_argument('--plugins', type=Path, help='Trusted operator plugin metadata JSON; local defaults if omitted')
    parser.add_argument('--no-active-probes', action='store_true', help='Disable optional iperf probes; existing checks remain available')
    parser.add_argument('--tests', type=Path, help='Explicit TCP/UDP iperf test JSON list; requires --checks-only')
    parser.add_argument('--output', type=Path, help='Private JSON result file; default: unique file in .diagnosis-lab')
    rag_flags = parser.add_mutually_exclusive_group()
    rag_flags.add_argument('--withrag', dest='allow_rag', action='store_true', default=None,
                           help='Authorize selective documentary search; no forced retrieval')
    rag_flags.add_argument('--no-rag', dest='allow_rag', action='store_false',
                           help='Disable documentary search, overriding the environment')
    args = parser.parse_args(argv)
    output = args.output or Path('.diagnosis-lab') / f'diagnosis-{uuid4()}.json'
    if args.tests and not args.checks_only:
        parser.error('--tests requires --checks-only')
    load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)
    try:
        if output.exists() or output.is_symlink():
            raise FileExistsError('result already exists')
        if args.request.stat().st_size > 1_048_576:
            raise ValueError('request too large')
        request = DiagnosisRequest.model_validate_json(args.request.read_text(encoding='utf-8'))
        repository = (InMemoryPluginRepository(PLUGINS.validate_json(_read_config(args.plugins), strict=True))
                      if args.plugins else None)
        tests = TESTS.validate_json(_read_config(args.tests), strict=True) if args.tests else []
        result = asyncio.run(execute(request, checks_only=args.checks_only, repository=repository,
                                    allow_active_probes=not args.no_active_probes, tests=tests,
                                    allow_rag=args.allow_rag if args.allow_rag is not None else
                                    os.getenv('DIAGNOSIS_RAG_ENABLED', '').lower() == 'true'))
        save_report(output, result)
    except (OSError, ValueError, ValidationError, PlannerError, RegistryError, TimeoutError):
        print('Diagnosis could not start: check the request file, environment and access configuration.', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    if result.get('summary'):
        print(result['summary'])
    print(report_text(dict(status='observed', observed_health=result['health'], evidence=result['evidence'])))
    print(f'Full JSON result: {output}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
