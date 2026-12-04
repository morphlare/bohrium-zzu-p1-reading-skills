"""Write the case result after checking actual contract keys and emitted artifacts."""

import argparse
import json
import sys
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def field_names(fields):
    if isinstance(fields, dict):
        return set(fields)
    if not isinstance(fields, list):
        return None
    keys = []
    for field in fields:
        if isinstance(field, dict):
            if field.get("required") is False:
                continue
            field = field.get("name") or field.get("key")
        if not isinstance(field, str) or not field:
            return None
        keys.append(field)
    return set(keys)


def contract_requirements(contract):
    if not isinstance(contract, dict):
        return field_names(contract), {}, False
    properties = contract.get("properties")
    if isinstance(properties, dict):
        return field_names(contract.get("required", [])), properties, contract.get("additionalProperties") is False
    for name in ("required_fields", "fields", "required_keys"):
        if name in contract:
            fields = contract[name]
            return field_names(fields), fields if isinstance(fields, dict) else {}, False
    return None, {}, False


def validate_types(record, properties):
    classes = {
        "string": (str,), "object": (dict,), "array": (list,), "integer": (int,),
        "number": (int, float), "boolean": (bool,), "null": (type(None),),
    }
    for field, schema in properties.items():
        if field not in record:
            continue
        declared = schema.get("type") if isinstance(schema, dict) else schema
        names = declared if isinstance(declared, list) else [declared]
        legal_types = tuple(cls for name in names if isinstance(name, str) for cls in classes.get(name, ()))
        if legal_types and type(record[field]) not in legal_types:
            raise ValueError(f"result field {field!r} has the wrong JSON type, expected {declared!r}")


def create_result(case, values, required=()):
    if not isinstance(case, dict) or not isinstance(case.get("case_id"), str) or not case["case_id"]:
        raise ValueError("case.json needs its original nonempty case_id")
    if not isinstance(values, dict):
        raise ValueError("result values must be a JSON object")
    case_id = case["case_id"]
    if "case_id" in values and values["case_id"] != case_id:
        raise ValueError("result case_id differs from original case_id")
    result = {**values, "case_id": case_id}
    fields, properties, closed = contract_requirements(case.get("output_contract"))
    if fields is None and not required:
        raise ValueError("unrecognized output_contract structure; inspect it and pass --require for each actual result key")
    missing = (fields or set()) | set(required)
    missing -= result.keys()
    if missing:
        raise ValueError(f"missing required result fields {sorted(missing)}")
    if closed and (unknown := result.keys() - properties.keys() - {"case_id"}):
        raise ValueError(f"fields outside closed output_contract {sorted(unknown)}")
    validate_types(result, properties)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--values", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--require", action="append", default=[])
    parser.add_argument("--artifact", action="append", type=Path, default=[],
                        help="required file path relative to the result directory")
    args = parser.parse_args()
    try:
        result = create_result(read(args.case), read(args.values), args.require)
        output_dir = args.output.parent.resolve()
        for item in args.artifact:
            path = (output_dir / item).resolve()
            if item.is_absolute() or not path.is_relative_to(output_dir) or not path.is_file():
                raise ValueError(f"missing artifact or path outside result directory: {item}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        print(json.dumps({"case_id": result["case_id"], "result_keys": sorted(result), "verified_artifacts": len(args.artifact)}))
        return 0
    except (OSError, ValueError) as error:
        print(f"result_contract: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
