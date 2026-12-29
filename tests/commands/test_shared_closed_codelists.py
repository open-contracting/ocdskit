import itertools
import json

import pytest
from jsonschema import Draft4Validator

from ocdskit.__main__ import main
from tests import assert_command

FIELDS = {
    "nullable1": {"type": ["string", "null"]},
    "required_string": {"type": "string"},
    "nullable2": {"type": ["string", "null"]},
    "array": {"type": ["array", "null"], "items": {"type": "string"}},
}


@pytest.mark.parametrize("order", tuple(itertools.permutations(FIELDS)))
def test_shared_codelist_enums_are_independent(capsys, monkeypatch, tmp_path, order):
    (tmp_path / "shared.csv").write_text("Code\nfoo\nbar\n")
    schema_file = tmp_path / "release-schema.json"
    properties = {name: {**FIELDS[name], "codelist": "shared.csv", "openCodelist": False} for name in order}
    schema_file.write_text(json.dumps({"properties": properties}))
    command = ["set-closed-codelist-enums", str(tmp_path)]

    assert_command(capsys, monkeypatch, main, command, "")
    first_result = schema_file.read_text()
    schema = json.loads(first_result)
    actual = schema["properties"]

    assert actual["nullable1"]["enum"] == ["foo", "bar", None]
    assert actual["nullable2"]["enum"] == ["foo", "bar", None]
    assert actual["required_string"]["enum"] == ["foo", "bar"]
    assert actual["array"]["items"]["enum"] == ["foo", "bar"]
    Draft4Validator.check_schema(schema)
    assert_command(capsys, monkeypatch, main, command, "")
    assert schema_file.read_text() == first_result


def test_previously_generated_duplicate_null_is_repaired(capsys, monkeypatch, tmp_path):
    (tmp_path / "shared.csv").write_text("Code\nfoo\nbar\n")
    schema_file = tmp_path / "release-schema.json"
    properties = {
        "nullable": {
            "type": ["string", "null"],
            "codelist": "shared.csv",
            "openCodelist": False,
            "enum": ["foo", "bar", None, None],
        }
    }
    schema_file.write_text(json.dumps({"properties": properties}))
    assert_command(capsys, monkeypatch, main, ["set-closed-codelist-enums", str(tmp_path)], "")
    schema = json.loads(schema_file.read_text())
    assert schema["properties"]["nullable"]["enum"] == ["foo", "bar", None]
    Draft4Validator.check_schema(schema)
