import pytest
from jsonschema import Draft202012Validator, ValidationError


def test_schema_validation() -> None:
    schema = {
        "type": "object",
        "required": ["count"],
        "properties": {"count": {"type": "integer"}},
    }
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    validator.validate({"count": 2})
    with pytest.raises(ValidationError):
        validator.validate({"count": "two"})
