import csv
import json
import pathlib
import sys
from collections import defaultdict
from operator import itemgetter
from urllib.parse import unquote, urldefrag, urljoin, urlsplit
from urllib.request import url2pathname

import jsonref
from jsonpointer import JsonPointerException, resolve_pointer

from ocdskit.commands.base import BaseCommand
from ocdskit.exceptions import CommandError
from ocdskit.schema import get_schema_fields

KEYWORDS_TO_IGNORE = (
    # Metadata keywords
    # https://tools.ietf.org/html/draft-fge-json-schema-validation-00#section-6
    "title",
    "description",
    "default",
    # Extended keywords
    # http://os4d.opendataservices.coop/development/schema/#extended-json-schema
    "omitWhenMerged",
    "wholeListMerge",
    "versionId",
)


def _subschemas(node):
    for key in ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas", "dependencies"):
        if key in node:
            yield from node[key].values()
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        if key in node:
            yield from node[key]
    if isinstance(node.get("items"), list):  # tuple validation through draft-07
        yield from node["items"]
    for key in (
        "items",
        "additionalItems",
        "contains",
        "unevaluatedItems",
        "additionalProperties",
        "unevaluatedProperties",
        "propertyNames",
        "not",
        "if",
        "then",
        "else",
        "contentSchema",
    ):
        if key in node:
            yield node[key]


def _schema_vocabulary(text, file):
    """Inspect schema positions, never property names, examples or instance values."""
    resources = {}
    bases = {}

    def index(document, uri, *, register=True):
        # Index named subschemas before following refs; declarations can appear after their uses.
        if register:
            resources[uri] = document
        pending = [(document, uri, None)]
        while pending:
            node, base, id_key = pending.pop()
            if not isinstance(node, dict):
                continue
            if "$schema" in node:
                id_key = "id" if "/draft-04/" in node["$schema"] or "/draft-03/" in node["$schema"] else "$id"
            identifier = node.get(id_key) if id_key else node.get("$id", node.get("id"))
            if isinstance(identifier, str):
                base = urljoin(base, identifier)
                resources[base] = node
            bases[id(node)] = base
            for key in ("$anchor", "$dynamicAnchor"):
                if key in node:
                    resources[urldefrag(base).url + "#" + node[key]] = node
            pending.extend((subschema, base, id_key) for subschema in _subschemas(node))

    def resolve(reference, base):
        target = urljoin(base, reference)
        uri, fragment = urldefrag(target)
        if target not in resources and uri not in resources:
            parts = urlsplit(uri)
            if parts.scheme != "file" or parts.netloc or parts.query or parts.path.startswith("//"):
                raise ValueError("only local schema files are supported")
            path = pathlib.Path(url2pathname(parts.path)).resolve()
            if not path.is_relative_to(file.parent):
                raise ValueError("referenced schema is outside the input directory")
            with path.open(encoding="utf-8") as f:
                index(json.load(f), uri)
        # Whole documents, named resources and anchors are indexed; other fragments are JSON Pointers.
        node = resources[target] if target in resources else resolve_pointer(resources[uri], unquote(fragment))
        if not isinstance(node, (dict, bool)):
            raise TypeError("reference does not identify a schema")
        if isinstance(node, dict) and id(node) not in bases:
            # A pointer can explicitly select a schema outside the usual schema positions.
            index(node, uri, register=False)
        return node

    source = json.loads(text)
    uri = file.as_uri()
    index(source, uri)
    pending = [(source, uri)]
    seen = set()
    keywords, types, formats = set(), set(), set()
    while pending:
        node, base = pending.pop()
        if not isinstance(node, dict) or id(node) in seen:
            continue
        seen.add(id(node))
        base = bases.get(id(node), base)
        keywords.update(node)
        if "type" in node:
            types.update(node["type"] if isinstance(node["type"], list) else [node["type"]])
        if "format" in node:
            formats.add(node["format"])
        if "$ref" in node:
            try:
                match = resolve(node["$ref"], base)
            except (OSError, TypeError, ValueError, JsonPointerException) as e:
                raise CommandError(f"Cannot resolve {node['$ref']!r} in {base}: {e}") from e
            pending.append((match, base))
        pending.extend((subschema, base) for subschema in _subschemas(node))

    return keywords, types, formats


class Command(BaseCommand):
    name = "schema-report"
    help = "reports details of a JSON Schema"

    def add_arguments(self):
        self.add_argument("file", help="the schema file")
        self.add_argument("--vocabulary", action="store_true", help="report schema keywords, types and formats")
        self.add_argument("--field-count", action="store_true", help="report the number of fields")
        self.add_argument("--codelists", action="store_true", help="report open and closed codelists")
        self.add_argument(
            "--definitions",
            action="store_true",
            help="report definitions that can use a common $ref in the versioned release schema",
        )
        self.add_argument(
            "--min-occurrences",
            type=int,
            default=5,
            help="report definitions that occur at least this many times (default 5)",
        )

    def handle(self):
        def _add_definition(data):
            if "$ref" not in data:
                definition = {key: value for key, value in sorted(data.items()) if key not in KEYWORDS_TO_IGNORE}
                definitions[repr(definition)] += 1

        def _recurse(data):
            if isinstance(data, list):
                for item in data:
                    _recurse(item)
            elif isinstance(data, dict):
                if "codelist" in data:
                    open_codelist = data.get("openCodelist", "enum" not in data)
                    codelists[data["codelist"]].add(open_codelist)

                for key, value in data.items():
                    # Find definitions that can use a common $ref in the versioned release schema. Unversioned fields,
                    # like the `id`'s of objects in arrays that are not `wholeListMerge`, should be excluded, but it's
                    # too much work with too little advantage to do so.
                    if key in {"$defs", "definitions", "properties"}:
                        for definition in value.values():
                            _add_definition(definition)
                    _recurse(value)

        with open(self.args.file) as f:
            text = f.read()

        if self.args.codelists or self.args.definitions:
            deref_schema = jsonref.loads(text, base_uri=pathlib.Path(self.args.file).resolve().as_uri())

            codelists = defaultdict(set)
            definitions = defaultdict(int)
            _recurse(deref_schema)

            if self.args.codelists:
                writer = csv.writer(sys.stdout, lineterminator="\n")
                writer.writerow(["codelist", "openCodelist"])
                for codelist, openness in sorted(codelists.items()):
                    writer.writerow([codelist, "/".join(str(value) for value in sorted(openness))])

            if self.args.codelists and self.args.definitions:
                print()

            if self.args.definitions:
                for definition, count in sorted(definitions.items(), key=itemgetter(1), reverse=True):
                    if count < self.args.min_occurrences:
                        break
                    print(f"{count:2d}: {definition}")

        if self.args.field_count:
            schema = json.loads(text)
            print(f"{sum(1 for field in get_schema_fields(schema))} fields")

        if self.args.vocabulary:
            vocabulary = _schema_vocabulary(text, pathlib.Path(self.args.file).resolve())
            for name, values in zip(("Keywords", "Types", "Formats"), vocabulary, strict=True):
                print(f"{name}: {', '.join(sorted(values))}".rstrip())
