import json

from shared.generate_schemas import SCHEMA_PATH
from shared.models.network_spec import NetworkSpec


def test_committed_schema_matches_current_model():
    expected = NetworkSpec.model_json_schema(mode="validation")
    expected["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) == expected, (
        "Schema desatualizado. Executa: python -m shared.generate_schemas"
    )
