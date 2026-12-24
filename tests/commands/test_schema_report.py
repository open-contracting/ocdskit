import json

import pytest

from ocdskit.__main__ import main
from tests import path, run_command


def test_command(capsys, monkeypatch):
    actual = run_command(
        capsys,
        monkeypatch,
        main,
        ["schema-report", "--codelists", "--definitions", "--min-occurrences", "2", path("test-schema.json")],
    )

    assert actual.out == (
        "codelist,openCodelist\n"
        "a.csv,False/True\n"
        "b.csv,False\n"
        "c.csv,False\n"
        "d.csv,False\n"
        "\n"
        " 2: {'codelist': 'a.csv', 'openCodelist': True, 'type': ['string', 'null']}\n"
    )


def test_command_definitions(capsys, monkeypatch):
    actual = run_command(
        capsys,
        monkeypatch,
        main,
        ["schema-report", "--definitions", "--min-occurrences", "2", path("test-schema.json")],
    )

    assert "codelist,openCodelist" not in actual.out
    assert ":" in actual.out


def test_command_min_occurrences(capsys, monkeypatch):
    actual = run_command(
        capsys,
        monkeypatch,
        main,
        ["schema-report", "--definitions", "--min-occurrences", "1", path("test-schema.json")],
    )

    assert "codelist,openCodelist" not in actual.out
    assert "1:" in actual.out


def test_command_codelists(capsys, monkeypatch):
    actual = run_command(
        capsys,
        monkeypatch,
        main,
        ["schema-report", "--codelists", path("test-schema.json")],
    )

    assert "codelist,openCodelist" in actual.out
    assert ":" not in actual.out


def test_command_field_count(capsys, monkeypatch):
    actual = run_command(
        capsys,
        monkeypatch,
        main,
        ["schema-report", "--field-count", path("test-schema.json")],
    )

    assert actual.out == "6 fields\n"


def test_vocabulary(capsys, monkeypatch, tmp_path):
    # The field names and instance examples are not schema keywords.
    schema = {
        "type": "object",
        "properties": {
            "type": {"anyOf": [{"type": ["string", "null"], "format": "date"}, True]},
            "format": {"$ref": "common.json#/$defs/identifier"},
        },
        "examples": [{"stray": {"type": "object", "format": "not-a-format"}}],
        "default": {"$ref": "absent.json", "unused": "not a keyword"},
    }
    common = {
        "$defs": {
            "identifier": {
                "type": "object",
                "properties": {"next": {"$ref": "#/$defs/identifier"}, "id": {"type": "integer"}},
            },
            "unrelated": {"type": "boolean", "format": "irrelevant"},
        },
    }
    file = tmp_path / "schema.json"
    file.write_text(json.dumps(schema))
    (tmp_path / "common.json").write_text(json.dumps(common))
    actual = run_command(capsys, monkeypatch, main, ["schema-report", "--vocabulary", str(file)])

    assert actual.out == (
        "Keywords: $ref, anyOf, default, examples, format, properties, type\n"
        "Types: integer, null, object, string\n"
        "Formats: date\n"
    )
    assert actual.err == ""


def test_vocabulary_schema_positions(capsys, monkeypatch, tmp_path):
    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "items": [{"type": "integer"}, {"type": "null"}],
        "dependencies": {"tags": ["tagCount"], "source": {"type": "object"}},
        "if": {"patternProperties": {"x-": {"type": "boolean"}}},
        "then": {"additionalProperties": {"type": "number"}},
        "else": {"not": {"enum": [{"type": "bogus", "format": "bogus"}]}},
    }
    file = tmp_path / "schema.json"
    file.write_text(json.dumps(schema))
    actual = run_command(capsys, monkeypatch, main, ["schema-report", "--vocabulary", str(file)])

    assert actual.out == (
        "Keywords: $schema, additionalProperties, dependencies, else, enum, if, items, not, "
        "patternProperties, then, type\n"
        "Types: boolean, integer, null, number, object\n"
        "Formats:\n"
    )


def test_vocabulary_unresolved_ref(capsys, caplog, monkeypatch, tmp_path):
    file = tmp_path / "schema.json"
    file.write_text('{"properties": {"missing": {"$ref": "missing.json"}}}')
    with pytest.raises(SystemExit) as excinfo:
        run_command(capsys, monkeypatch, main, ["schema-report", "--vocabulary", str(file)])

    assert excinfo.value.code == 1
    assert "missing.json" in caplog.text
    assert capsys.readouterr().out == ""


def test_vocabulary_referenced_chain(capsys, monkeypatch, tmp_path):
    file = tmp_path / "schema.json"
    file.write_text('{"$ref": "middle.json", "title": "Root"}')
    (tmp_path / "middle.json").write_text('{"$ref": "end.json", "description": "Alias"}')
    (tmp_path / "end.json").write_text('{"type": "string", "format": "date"}')
    actual = run_command(capsys, monkeypatch, main, ["schema-report", "--vocabulary", str(file)])
    assert actual.out == "Keywords: $ref, description, format, title, type\nTypes: string\nFormats: date\n"


def test_vocabulary_recursive_documents(capsys, monkeypatch, tmp_path):
    file = tmp_path / "schema.json"
    file.write_text('{"$ref": "other.json", "title": "Root"}')
    (tmp_path / "other.json").write_text('{"$ref": "schema.json", "description": "Other"}')
    actual = run_command(capsys, monkeypatch, main, ["schema-report", "--vocabulary", str(file)])
    assert actual.out == "Keywords: $ref, description, title\nTypes:\nFormats:\n"


def test_vocabulary_resource_id(capsys, monkeypatch, tmp_path):
    file = tmp_path / "root.json"
    file.write_text('{"$ref": "other.json"}')
    (tmp_path / "other.json").write_text(
        '{"$id": "v1/description.json", "properties": {"amount": {"$ref": "amount.json"}}}'
    )
    (tmp_path / "v1").mkdir()
    (tmp_path / "v1" / "amount.json").write_text('{"type": "number"}')

    actual = run_command(capsys, monkeypatch, main, ["schema-report", "--vocabulary", str(file)])
    assert actual.out == "Keywords: $id, $ref, properties, type\nTypes: number\nFormats:\n"


@pytest.mark.parametrize("reference", ["https://example.invalid/remote.json", "../not-in-this-directory.json"])
def test_vocabulary_does_not_follow_outside_refs(capsys, caplog, monkeypatch, tmp_path, reference):
    directory = tmp_path / "input"
    directory.mkdir()
    file = directory / "schema.json"
    (tmp_path / "not-in-this-directory.json").write_text('{"type":"string"}')
    file.write_text(json.dumps({"$ref": reference}))

    with pytest.raises(SystemExit) as excinfo:
        run_command(capsys, monkeypatch, main, ["schema-report", str(file), "--vocabulary"])
    assert excinfo.value.code == 1
    assert reference in caplog.text
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("string_list_first", [True, False])
def test_vocabulary_draft4_mixed_dependencies(capsys, monkeypatch, tmp_path, string_list_first):
    file = tmp_path / "schema.json"
    dependencies = {"source": {"type": "integer"}, "tags": ["tagCount"]}
    if string_list_first:
        dependencies = dict(reversed(dependencies.items()))
    file.write_text(
        json.dumps(
            {
                "$schema": "http://json-schema.org/draft-04/schema#",
                "dependencies": dependencies,
                "properties": {"amount": {"$ref": "amount.json#/definitions/f~1g"}},
            }
        )
    )
    (tmp_path / "amount.json").write_text('{"definitions": {"f/g": {"type": "number"}}}')
    actual = run_command(capsys, monkeypatch, main, ["schema-report", "--vocabulary", str(file)])
    assert actual.out == "Keywords: $ref, $schema, dependencies, properties, type\nTypes: integer, number\nFormats:\n"


def test_vocabulary_anchor_and_explicit_pointer(capsys, monkeypatch, tmp_path):
    file = tmp_path / "root.json"
    file.write_text(
        json.dumps(
            {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "id": "not-an-id-in-this-dialect/missing.json",
                "allOf": [{"$ref": "external/defs.json#/$defs/entry"}, {"$ref": "external/defs.json#/unusual"}],
            }
        )
    )
    directory = tmp_path / "external"
    directory.mkdir()
    (directory / "defs.json").write_text(
        json.dumps(
            {
                "$defs": {"entry": {"$ref": "#time"}, "clock": {"$anchor": "time", "format": "time"}},
                "unusual": {"$ref": "other.json"},
            }
        )
    )
    (directory / "other.json").write_text('{"type": "string"}')
    actual = run_command(capsys, monkeypatch, main, ["schema-report", "--vocabulary", str(file)])
    assert actual.out == ("Keywords: $anchor, $ref, $schema, allOf, format, id, type\nTypes: string\nFormats: time\n")
