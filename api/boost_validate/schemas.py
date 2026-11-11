"""Load the vendored BOOST schemas once and validate entity documents against them.

The schema directory is the one the browser validator already pins
(``boost-validator/schema``, a copy of ``drafts/current/schema`` at a
release tag). Each ``<entity>/validation_schema.json`` holds the JSON
Schema under its ``"schema"`` key; the ``"rules"`` and ``"boost_metadata"``
keys are not used here. Validation mirrors the BOOST repository's own CI
check (``.github/scripts/validate-examples.py``): Draft 7 with format
checking on.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema
from jsonschema import Draft7Validator, FormatChecker

DEFAULT_SCHEMA_VERSION = "3.4.2"
_MAX_MESSAGE = 500


def schema_dir() -> Path:
    env = os.environ.get("BOOST_SCHEMA_DIR")
    if env:
        return Path(env)
    # api/boost_validate/schemas.py -> api -> repo root -> schema
    return Path(__file__).resolve().parents[2] / "schema"


def schema_version() -> str:
    return os.environ.get("BOOST_SCHEMA_VERSION", DEFAULT_SCHEMA_VERSION)


@dataclass(frozen=True)
class ValidationError:
    entity: str
    index: int | None
    path: str
    message: str
    validator: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity": self.entity,
            "index": self.index,
            "path": self.path,
            "message": self.message,
            "validator": self.validator,
        }


class SchemaRegistry:
    """All entity validators, keyed by the schema directory name (snake_case)."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or schema_dir()
        self.validators: dict[str, Draft7Validator] = {}
        self.titles: dict[str, str] = {}
        if not self.root.is_dir():
            raise FileNotFoundError(f"schema directory not found: {self.root}")
        for schema_file in sorted(self.root.glob("*/validation_schema.json")):
            entity = schema_file.parent.name
            doc = json.loads(schema_file.read_text())
            schema = doc["schema"]
            Draft7Validator.check_schema(schema)
            self.validators[entity] = Draft7Validator(schema, format_checker=FormatChecker())
            self.titles[entity] = schema.get("title", entity)
        if not self.validators:
            raise FileNotFoundError(f"no validation_schema.json files under {self.root}")

    @property
    def entities(self) -> list[str]:
        return sorted(self.validators)

    def validate_instance(self, entity: str, instance: Any, index: int | None) -> list[ValidationError]:
        validator = self.validators[entity]
        errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
        out: list[ValidationError] = []
        for err in errors:
            path = "/".join(str(p) for p in err.absolute_path) or "<root>"
            out.append(
                ValidationError(
                    entity=entity,
                    index=index,
                    path=path,
                    message=err.message[:_MAX_MESSAGE],
                    validator=str(err.validator),
                )
            )
        return out

    def validate_document(self, document: Any) -> list[ValidationError]:
        """Validate ``{"<entity>": <object> | [<object>, ...], ...}``.

        Unknown entity keys and non-object values are reported as errors, not
        exceptions, so one response carries everything the caller must fix.
        """
        if not isinstance(document, dict):
            return [
                ValidationError(
                    entity="<document>",
                    index=None,
                    path="<root>",
                    message="body must be a JSON object keyed by entity name, e.g. {\"traceable_unit\": {...}}",
                    validator="document",
                )
            ]
        if not document:
            return [
                ValidationError(
                    entity="<document>",
                    index=None,
                    path="<root>",
                    message="document is empty; include at least one entity",
                    validator="document",
                )
            ]
        errors: list[ValidationError] = []
        for key, value in document.items():
            if key not in self.validators:
                errors.append(
                    ValidationError(
                        entity=str(key),
                        index=None,
                        path="<root>",
                        message=f"unknown entity '{key}'; known entities are listed at GET /entities",
                        validator="entity",
                    )
                )
                continue
            if isinstance(value, list):
                for i, item in enumerate(value):
                    errors.extend(self.validate_instance(key, item, i))
            else:
                errors.extend(self.validate_instance(key, value, None))
        return errors


__all__ = [
    "DEFAULT_SCHEMA_VERSION",
    "SchemaRegistry",
    "ValidationError",
    "jsonschema",
    "schema_dir",
    "schema_version",
]
