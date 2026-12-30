import json

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from tests.conftest import INVALID_EXAMPLES, SCHEMA_PATH, VALID_EXAMPLES


def _json_files(directory):
    assert directory.is_dir(), f"Missing contract directory: {directory}"
    files = sorted(directory.glob("*.json"), key=lambda path: path.name)
    assert files, f"No JSON samples in contract directory: {directory}"
    return files


def _load(path):
    text = path.read_text(encoding="utf-8-sig")
    assert text.strip(), f"Sample file is empty: {path}"
    return json.loads(text)


def test_schema_is_draft_2020_12():
    schema = _load(SCHEMA_PATH)

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(schema)


def test_valid_examples_pass_schema():
    schema = _load(SCHEMA_PATH)
    validator = Draft202012Validator(
        schema,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )

    for path in _json_files(VALID_EXAMPLES):
        validator.validate(_load(path))


def test_invalid_examples_fail_schema():
    schema = _load(SCHEMA_PATH)
    validator = Draft202012Validator(
        schema,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )

    for path in _json_files(INVALID_EXAMPLES):
        with pytest.raises(ValidationError):
            validator.validate(_load(path))
