"""Operator CLI: real SSH probes and, by default, the real Skynet model."""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError

from shared.models.diagnosis import DiagnosisRequest
from worker.planner.client import PlannerError, SkynetClient, SkynetSettings
from .agent import DiagnosisAgent, observed_health
from .evidence import EvidenceCollector


async def execute(request: DiagnosisRequest, *, checks_only=False):
    if checks_only:
        collector = EvidenceCollector(request)
        await asyncio.to_thread(collector.checks)
        if request.include_peer_checks:
            await asyncio.to_thread(collector.ue_connectivity)
        return dict(health=observed_health(request, collector.evidence),
                    evidence=[e.model_dump(mode='json') for e in collector.evidence])
    settings = SkynetSettings.from_env()
    model = os.getenv('DIAGNOSIS_MODEL', '').strip()
    if model:
        settings = SkynetSettings.model_validate({**settings.model_dump(), 'model': model})
    return (await DiagnosisAgent(SkynetClient(settings)).run(request)).model_dump(mode='json')


def main(argv=None):
    parser = argparse.ArgumentParser(description='SND Diagnosis: real VM/UE health probes and Skynet analysis')
    parser.add_argument('--request', type=Path, required=True, help='Trusted operator-owned DiagnosisRequest JSON')
    parser.add_argument('--checks-only', action='store_true', help='Run real SSH probes without contacting the model')
    parser.add_argument("--ue-peers", action="store_true", help="Include initial live UE-to-UE ICMP probes")
    args = parser.parse_args(argv)
    load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)
    try:
        if args.request.stat().st_size > 1_048_576:
            raise ValueError('request too large')
        request = DiagnosisRequest.model_validate_json(args.request.read_text(encoding='utf-8'))
        if args.ue_peers:
            request.include_peer_checks = True
        result = asyncio.run(execute(request, checks_only=args.checks_only))
    except (OSError, ValueError, ValidationError, PlannerError):
        print('Diagnosis could not start: check the request file, environment and access configuration.', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
