"""Preserve unverified commentary separately from evidence and executable data."""

import json
import re

from jsonschema import Draft202012Validator
from pydantic_core import from_json


def unpack(content):
    if isinstance(content, list):
        content = "\n".join(
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") == "text"
            and isinstance(part.get("text"), str)
        )
    if not isinstance(content, str):
        return None, "", "empty"
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I).removesuffix("```").strip()
    try:
        value = from_json(text, allow_inf_nan=False)
        return value, value if isinstance(value, str) else "", "json"
    except ValueError:
        if not text.startswith(("{", "[")):
            return None, text, "prose"
    try:
        value = from_json(text, allow_partial=True, allow_inf_nan=False)
        narrative = from_json(text, allow_partial="trailing-strings", allow_inf_nan=False)
        if isinstance(value, dict) and isinstance(narrative, dict):
            for key in (
                "analysis",
                "reason",
                "reasoning",
                "summary",
                "conclusion",
                "answer",
                "recommendation",
                "explanation",
                "text",
                "risk",
                "uncertainty",
            ):
                if key not in value and isinstance(narrative.get(key), str):
                    value[key] = narrative[key]
    except ValueError:
        return None, "", "broken"
    # Partial decoding can synthesize a closing brace. Only accept whole records
    # ending in the original wire text, never an unfinished numeric item.
    if isinstance(value, dict):
        for key in ("estimates", "drivers", "observations", "proposals"):
            if key not in value:
                continue
            match = re.search(r'"' + key + r'"\s*:\s*\[', text)
            whole = []
            if match:
                rest = text[match.end() :].lstrip()
                for item in value[key] if isinstance(value[key], list) else []:
                    try:
                        parsed, end = json.JSONDecoder().raw_decode(rest)
                    except ValueError:
                        break
                    if parsed != item:
                        break
                    if isinstance(item, dict):
                        whole.append(item)
                    rest = rest[end:].lstrip()
                    if not rest.startswith(","):
                        break
                    rest = rest[1:].lstrip()
            value[key] = whole
    return value, "", "truncated"


def commentary(value, prose):
    parts = [prose]
    if isinstance(value, dict):
        parts += [
            value.get(k)
            for k in (
                "analysis",
                "summary",
                "text",
                "reason",
                "reasoning",
                "conclusion",
                "risk",
                "assumptions",
                "recommendation",
                "answer",
                "explanation",
            )
        ]
        if isinstance(value.get("observations"), list):
            parts.extend(
                i.get("text")
                for i in value["observations"]
                if isinstance(i, dict) and isinstance(i.get("text"), str) and i["text"].strip()
            )

    # Additional prose is never a verdict, a financial value or evidence.
    def collect(block, depth=0):
        if depth > 5:
            return
        if isinstance(block, dict):
            for key, child in block.items():
                if key not in {
                    "sources",
                    "references",
                    "source_ids",
                    "field",
                    "status",
                    "code",
                    "verdict",
                    "proposals",
                    "drivers",
                    "estimates",
                    "sales",
                    "observations",
                    "sector",
                    "search_topics",
                }:
                    collect(child, depth + 1)
        elif isinstance(block, list):
            for child in block:
                collect(child, depth + 1)
        elif isinstance(block, str) and len(block.split()) >= 2:
            parts.append(block)

    collect(value)
    if isinstance(value, dict):
        for key in ("drivers", "estimates", "proposals"):
            if isinstance(value.get(key), list):
                for record in value[key]:
                    if isinstance(record, dict):
                        parts.extend(
                            t
                            for t in (record.get("basis"), record.get("rationale"))
                            if isinstance(t, str) and len(t) > 120
                        )
    clean = {}
    for line in parts:
        if not isinstance(line, str) or not line.strip() or line.strip().startswith(("{", "[")):
            continue
        line = re.sub(r"https?://\S+|www\.\S+", "", line, flags=re.I).strip()
        if line and line not in clean:
            clean[line] = None
    return "\n".join(clean)


def analytical_result(content, schema, role):
    value, prose, mode = unpack(content)
    note = commentary(value, prose)
    if mode == "json" and Draft202012Validator(schema).is_valid(value):
        return value, note, mode
    if mode == "json" and isinstance(value, dict) and role in {f"A-{i}" for i in range(13, 23)}:
        # Keep all decision fields mandatory. Unknown textual annotations stay in the receipt.
        extra = value.keys() - schema.get("properties", {}).keys()
        if (
            extra
            and value.get("verdict") != "CLEAR"
            and all(isinstance(value[k], str) for k in extra)
        ):
            subset = {k: v for k, v in value.items() if k not in extra}
            if Draft202012Validator(schema).is_valid(subset):
                return subset, note, "partial_json"
    if role not in {"A-03", "A-05", "A-10"}:
        return None, note, mode
    obj = value if isinstance(value, dict) else {}
    result = {}
    for key, field in schema["properties"].items():
        if field.get("type") == "array":
            items = obj.get(key)
            if key in ("drivers", "estimates") and isinstance(items, list):
                limit = field["items"].get("properties", {}).get("basis", {}).get("maxLength")
                if limit:
                    items = [
                        dict(i, basis=i["basis"][: limit - 1] + "…")
                        if isinstance(i, dict)
                        and isinstance(i.get("basis"), str)
                        and len(i["basis"]) > limit
                        else i
                        for i in items
                    ]
            validator = Draft202012Validator(field["items"])
            valid = (
                [item for item in items if validator.is_valid(item)]
                if isinstance(items, list)
                else []
            )
            if key == "proposals" and mode != "json":
                valid = []
            result[key] = valid[: field.get("maxItems", 8)]
        elif (
            key == "sales" and mode == "json" and Draft202012Validator(field).is_valid(obj.get(key))
        ):
            result[key] = obj[key]
        elif key == "status":
            result[key] = (
                obj.get(key) if obj.get(key) in field.get("enum", []) else "INSUFFICIENT_DATA"
            )
        elif key == "sector":
            result[key] = obj.get(key) if obj.get(key) in field["enum"] else ""
        elif key == "analysis":
            result[key] = (commentary({"analysis": obj.get("analysis")}, prose) or note)[:700]
    if not note and not any(
        result.get(k) for k in ("observations", "drivers", "estimates", "proposals")
    ):
        return None, "", mode
    return result, note, "partial_" + mode


def read_analysis(content, schema, role, finish):
    result, note, mode = analytical_result(content, schema, role)
    if role=="A-06" and "answer" in schema.get("properties",{}):
        decoded,prose,_=unpack(content)
        if isinstance(decoded,dict) and isinstance(decoded.get("answer"),str):
            note=decoded["answer"].strip()
        elif prose:
            note=prose
        if not note or not note.strip():
            return None,"empty"
    if role == "A-06" and note and (result is None or finish == "length"):
        result = dict(
            answer=(result or {}).get("answer") or note,
            action="none",
            field="",
            unit="",
            value=None,
        )
    elif finish == "length" and role not in {"A-03", "A-05", "A-10"}:
        result, mode = None, "truncated"
    return result, mode
