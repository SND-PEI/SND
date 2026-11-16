import json

from shared.generate_schemas import SCHEMA_PATH, generate_network_spec_schema
from shared.models.network_spec import NetworkSpec


def test_committed_schema_matches_current_model():
    expected = NetworkSpec.model_json_schema(mode="validation")
    expected["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) == expected, (
        "Schema desatualizado. Executa: python -m shared.generate_schemas"
    )


def test_generation_creates_directory_and_is_repeatable(tmp_path):
    output_path = tmp_path / "schemas/network_spec.schema.json"
    generate_network_spec_schema(output_path)
    first_output = output_path.read_bytes()
    assert json.loads(first_output) == json.loads(
        SCHEMA_PATH.read_text(encoding="utf-8")
    )
    generate_network_spec_schema(output_path)
    assert output_path.read_bytes() == first_output
