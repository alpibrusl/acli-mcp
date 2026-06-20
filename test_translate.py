"""Tests for the ACLI-introspect -> MCP-tool translation (pure, no deps).

Run:  python test_translate.py
"""
import json

import translate

# A sample ACLI introspect tree shaped like elu-cli (groups -> leaf commands,
# flags with types, a required positional).
SAMPLE = {
    "name": "elu",
    "version": "0.1.0",
    "description": "ELU Mobility CLI.",
    "flags": [
        {"name": "env", "short": "e", "description": "Environment profile", "type": "str", "default": "prod"},
        {"name": "output", "short": "o", "description": "Output format", "type": "str", "default": "text"},
    ],
    "subcommands": [
        {"name": "depot", "description": "Depot operations", "flags": [], "positionals": [], "subcommands": [
            {"name": "list", "description": "List depots", "flags": [], "positionals": []},
            {"name": "status", "description": "Depot status", "flags": [
                {"name": "depot-id", "short": "", "description": "Depot UUID", "type": "str", "default": ""}],
             "positionals": []},
        ]},
        {"name": "route", "description": "Route operations", "flags": [], "positionals": [], "subcommands": [
            {"name": "list", "description": "List routes", "flags": [
                {"name": "vin", "short": "", "description": "Filter by VIN", "type": "str", "default": ""}],
             "positionals": []},
            {"name": "show", "description": "Show one route", "flags": [
                {"name": "verbose", "short": "v", "description": "Verbose", "type": "bool", "default": False}],
             "positionals": [{"name": "route_id", "description": "Route id", "required": True}]},
        ]},
    ],
}


def test_leaf_tools_enumerated():
    tools = translate.tools_from_introspect(SAMPLE)
    names = sorted(t["name"] for t in tools)
    assert names == ["depot_list", "depot_status", "route_list", "route_show"], names


def test_schema_built_from_flags_and_positionals():
    tools = {t["name"]: t for t in translate.tools_from_introspect(SAMPLE)}
    # required positional surfaces as required string
    show = tools["route_show"]
    props = show["input_schema"]["properties"]
    assert props["route_id"]["type"] == "string"
    assert show["input_schema"]["required"] == ["route_id"]
    # bool flag -> boolean
    assert props["verbose"]["type"] == "boolean"
    # str flag -> string
    assert tools["depot_status"]["input_schema"]["properties"]["depot-id"]["type"] == "string"
    # auto-injected --output is NOT surfaced
    assert "output" not in tools["depot_list"]["input_schema"]["properties"]


def test_build_argv_positional_then_flags_plus_global_and_output():
    spec = {t["name"]: t for t in translate.tools_from_introspect(SAMPLE)}["route_show"]
    argv = translate.build_argv("elu", spec, {"route_id": "R-1", "verbose": True}, True, {"env": "prod"})
    assert argv == ["elu", "--env", "prod", "route", "show", "R-1", "--verbose", "--output", "json"], argv


def test_build_argv_string_flag_and_skips_empty():
    spec = {t["name"]: t for t in translate.tools_from_introspect(SAMPLE)}["route_list"]
    argv = translate.build_argv("elu", spec, {"vin": "NL-EV-003"}, True)
    assert argv == ["elu", "route", "list", "--vin", "NL-EV-003", "--output", "json"], argv
    # empty/missing flag omitted, no global flags
    argv2 = translate.build_argv("elu", spec, {"vin": ""}, False)
    assert argv2 == ["elu", "route", "list"], argv2


def test_parse_envelope_json_ndjson_and_text():
    assert translate.parse_envelope('{"ok": true, "data": [1, 2]}')["data"] == [1, 2]
    nd = 'progress\n{"ok": true, "command": "x"}\n{"ok": true, "data": 5}'
    assert translate.parse_envelope(nd)["data"] == 5
    assert translate.parse_envelope("plain text")["data"] == "plain text"
    assert translate.parse_envelope("")["ok"] is False


def test_envelope_tree_or_data_wrapped():
    wrapped = {"ok": True, "command": "introspect", "data": SAMPLE}
    assert len(translate.tools_from_introspect(wrapped)) == 4


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  ok  {name}")
    print("ALL TRANSLATE TESTS PASSED")


if __name__ == "__main__":
    main()
