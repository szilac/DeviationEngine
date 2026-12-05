"""The checked-in frontend API types must reflect the current backend schema."""

from scripts.export_openapi import GENERATED_TYPES, render_types, schema_json


def test_generated_api_types_are_current():
    expected = render_types(schema_json())
    assert GENERATED_TYPES.is_file() and GENERATED_TYPES.read_text(encoding="utf-8") == expected, (
        "API types are stale. Run npm run gen:api from frontend/."
    )
