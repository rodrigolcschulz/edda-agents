from collections.abc import Iterator
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError


class ContractValidationError(ValueError):
    pass


def validate_schema_definition(schema: dict[str, Any], name: str) -> None:
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        raise ValueError(f"{name} is not a valid JSON Schema: {error.message}") from error

    for reference in _schema_references(schema):
        if not reference.startswith("#"):
            raise ValueError(f"{name} may only use local JSON Schema references.")


def validate_schema_value(schema: dict[str, Any], value: Any, name: str) -> None:
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    error = next(
        iter(sorted(validator.iter_errors(value), key=lambda issue: tuple(map(str, issue.absolute_path)))),
        None,
    )
    if error is None:
        return
    path = ".".join(map(str, error.absolute_path)) or "$"
    raise ContractValidationError(f"{name} does not match its schema at '{path}': {error.message}")


def _schema_references(value: Any) -> Iterator[Any]:
    if isinstance(value, dict):
        for key, nested_value in value.items():
            if key in {"$ref", "$dynamicRef"}:
                yield nested_value
            else:
                yield from _schema_references(nested_value)
    elif isinstance(value, list):
        for nested_value in value:
            yield from _schema_references(nested_value)
