"""Gerar JSON Schema a partir dos contratos Pydantic partilhados."""

import json
from pathlib import Path

from shared.models.network_spec import NetworkSpec


SCHEMA_PATH = Path(__file__).resolve().parent / "schemas/network_spec.schema.json"


def generate_network_spec_schema(output_path: Path = SCHEMA_PATH) -> None:
    schema = NetworkSpec.model_json_schema(mode="validation")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(schema, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    generate_network_spec_schema()
    print(f"Schema gerado: {SCHEMA_PATH}")
