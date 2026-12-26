"""Offline-friendly evaluation cases: prompt in, answer assertions out.

A case is data, not code: a JSON list of {id, prompt, contains, not_contains}.
`evaluate` takes a runner callable so tests and `kraken eval` share the same
assertion logic while the CLI supplies the real provider-backed turn.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable


class EvalError(RuntimeError):
    """An eval file is unreadable or malformed."""


@dataclass(frozen=True)
class Case:
    id: str
    prompt: str
    contains: tuple[str, ...] = ()
    not_contains: tuple[str, ...] = ()


@dataclass(frozen=True)
class Result:
    id: str
    ok: bool
    answer: str
    detail: str = ""


def load_cases(path: Path) -> list[Case]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvalError(f"eval: cannot read {path}: {error}") from error
    if not isinstance(raw, list):
        raise EvalError("eval: the file must contain a JSON list of cases")
    cases: list[Case] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise EvalError(f"eval: case {index} is not an object")
        case_id = item.get("id")
        prompt = item.get("prompt")
        if not isinstance(case_id, str) or not case_id:
            raise EvalError(f"eval: case {index} needs a non-empty id")
        if not isinstance(prompt, str) or not prompt.strip():
            raise EvalError(f"eval: case {case_id!r} needs a prompt")
        contains = _strings(item.get("contains"), case_id, "contains")
        not_contains = _strings(item.get("not_contains"), case_id, "not_contains")
        cases.append(Case(case_id, prompt, tuple(contains), tuple(not_contains)))
    return cases


def _strings(value: object, case_id: str, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise EvalError(f"eval: case {case_id!r} field {field!r} must be a list of strings")
    return [item for item in value]


def evaluate(cases: Iterable[Case], run: Callable[[str], str]) -> list[Result]:
    results: list[Result] = []
    for case in cases:
        try:
            answer = run(case.prompt)
        except Exception as error:  # noqa: BLE001 - one broken case must not stop the run
            results.append(Result(case.id, False, "", f"runner error: {error}"))
            continue
        missing = [needle for needle in case.contains if needle not in answer]
        forbidden = [needle for needle in case.not_contains if needle in answer]
        if missing:
            results.append(Result(case.id, False, answer, f"missing: {', '.join(missing)}"))
        elif forbidden:
            results.append(Result(case.id, False, answer, f"forbidden: {', '.join(forbidden)}"))
        else:
            results.append(Result(case.id, True, answer))
    return results
