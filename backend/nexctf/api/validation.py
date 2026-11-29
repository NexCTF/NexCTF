"""Body fields a handler validates itself, as a regular 422."""

from typing import Any

from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError


def validate_body_field[T](adapter: TypeAdapter[T], value: object, field: str) -> T:
    """Validate *value* with *adapter*, failing as a 422 on body field *field*."""
    try:
        return adapter.validate_python(value)
    except ValidationError as exc:
        errors = [{**e, "loc": ("body", field)} for e in exc.errors()]
        raise RequestValidationError(errors)


def validate_if_changed(
    fields: dict[str, Any], key: str, current: object, adapter: TypeAdapter
) -> None:
    """Drop *key* from *fields* when it equals *current* once stripped, else validate it."""
    if fields.get(key) is None:
        return
    if fields[key].strip() == current:
        del fields[key]
    else:
        fields[key] = validate_body_field(adapter, fields[key], key)
