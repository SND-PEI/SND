"""Pedido manual: python -m infrastructure.proxmox."""
import asyncio
from pathlib import Path

from dotenv import load_dotenv

from .client import configured_settings, ProxmoxError, ProxmoxSettings, get_node_resources


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    try:
        result = asyncio.run(get_node_resources(configured_settings()))
    except ProxmoxError as error:
        print(str(error))
        return 1
    print(result.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
