"""Replay saved, structured evidence against explicit answer dependencies."""

import argparse
import json
from pathlib import Path


def _required_text(row, name):
    value = row.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be nonempty text")
    return value


def _key(row):
    return tuple(_required_text(row, name) for name in ("source", "entity", "field"))


def _index(rows):
    if not isinstance(rows, list):
        raise ValueError("Each snapshot must be a list")
    indexed = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each fact must be an object")
        key = _key(row)
        if key in indexed:
            raise ValueError(f"Duplicate fact: {key}")
        _required_text(row, "evidence")
        for name in ("value", "unit", "evidence_ref"):
            if row.get(name) is not None:
                _required_text(row, name)
        indexed[key] = row
    return indexed


def _complete(row):
    return row is not None and row.get("value") is not None and row.get("unit") is not None


def replay(before, after, answers):
    """Return at most one flag per answer/field, in stable order."""
    old, new = _index(before), _index(after)
    if not isinstance(answers, list):
        raise ValueError("answers must be a list")
    flags = {}
    for answer in answers:
        if not isinstance(answer, dict):
            raise ValueError("Each dependency must be an object")
        answer_id, key = _required_text(answer, "answer_id"), _key(answer)
        a, b = old.get(key), new.get(key)
        if not _complete(a) or not _complete(b):
            status = "needs_verification"
        elif (a["value"], a["unit"]) != (b["value"], b["unit"]):
            status = "changed"
        else:
            continue
        flag = {
            "answer_id": answer_id, "source": key[0], "entity": key[1], "field": key[2],
            "status": status, "before": a["evidence"] if a else None,
            "after": b["evidence"] if b else None,
        }
        before_ref = a.get("evidence_ref") if a else None
        after_ref = b.get("evidence_ref") if b else None
        if before_ref is not None or after_ref is not None:
            flag.update(before_ref=before_ref, after_ref=after_ref)
        flags[answer_id, key] = flag
    return [flags[key] for key in sorted(flags)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path, help="JSON with before, after and answers")
    args = parser.parse_args()
    try:
        data = json.loads(args.scenario.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Scenario must be an object")
        result = replay(data["before"], data["after"], data["answers"])
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
