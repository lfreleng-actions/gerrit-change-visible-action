# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Fuzz the documented contract of parse_ssh query output."""

from __future__ import annotations

import importlib
import json
import re
import sys
import tempfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import NamedTuple, Protocol, cast

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_STATUS = re.compile(r"^[A-Z_]{1,32}$")
_INVALID = object()


class _IntegerToken(NamedTuple):
    text: str


def _integer_token(text: str) -> _IntegerToken:
    _ = int(text)
    return _IntegerToken(text)


class _Verdict(Protocol):
    visible: bool
    status: str


class _Parser(Protocol):
    ParseError: type[ValueError]
    Verdict: type[object]

    def parse_ssh(self, text: str, change_number: int) -> _Verdict: ...


class _Atheris(Protocol):
    def instrument_imports(self) -> AbstractContextManager[None]: ...

    def Setup(
        self, arguments: list[str], target: Callable[[bytes], None]
    ) -> object: ...

    def Fuzz(self) -> object: ...


def _as_object(value: object) -> object:
    return value


def _get_parser() -> _Parser:
    return cast(
        "_Parser", _as_object(importlib.import_module("scripts.parse_response"))
    )


def _load(text: str) -> object:
    try:
        return cast("object", json.loads(text, parse_int=_integer_token))
    except (ValueError, RecursionError):
        return _INVALID


def _expected_outcomes(text: str, change_number: int) -> tuple[bool, tuple[str, ...]]:
    """Return whether refusal is allowed and the statuses a verdict may use."""
    lines = [
        line.removesuffix("\r")
        for line in text.split("\n")
        if line.removesuffix("\r").strip()
    ]
    if not lines:
        return True, ()
    decoded = [_load(line) for line in lines]
    if any(record is _INVALID for record in decoded):
        return True, ()
    if any(
        isinstance(record, dict)
        and cast("dict[str, object]", record).get("type") == "error"
        for record in decoded
    ):
        return True, ()

    stats_value = decoded[-1]
    if not isinstance(stats_value, dict):
        return True, ()
    stats = cast("dict[str, object]", stats_value)
    count = stats.get("rowCount")
    if stats.get("type") != "stats" or not isinstance(count, _IntegerToken):
        return True, ()
    rows = decoded[:-1]
    if count.text != str(len(rows)) and not (not rows and count.text == "-0"):
        return True, ()
    if not rows:
        return False, ()

    for row_value in rows:
        if isinstance(row_value, dict):
            row = cast("dict[str, object]", row_value)
            number = row.get("number")
            if isinstance(number, _IntegerToken) and number.text == str(change_number):
                status = row.get("status")
                if isinstance(status, str) and _STATUS.fullmatch(status) is not None:
                    return False, (status,)
                return True, ()
    return True, ()


def check_ssh_result(text: str, change_number: int, actual: object) -> None:
    """Check parse_ssh against the rows and final stats in its input."""
    refusal_allowed, statuses = _expected_outcomes(text, change_number)
    parser = _get_parser()
    if type(actual) is parser.ParseError:
        if not refusal_allowed:
            raise AssertionError("parse_ssh rejected a valid response")
        return
    if type(actual) is not parser.Verdict:
        raise AssertionError("parse_ssh returned the wrong result type")
    verdict = cast("_Verdict", actual)
    if type(verdict.visible) is not bool or type(verdict.status) is not str:
        raise AssertionError("parse_ssh returned fields of the wrong type")
    if not statuses:
        if verdict.visible is not False or verdict.status != "":
            raise AssertionError("parse_ssh returned a verdict for an invalid response")
        if refusal_allowed:
            raise AssertionError("parse_ssh must reject this response")
        return
    if verdict.visible is not True or verdict.status not in statuses:
        raise AssertionError("parse_ssh returned the wrong verdict")


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8", "surrogatepass")
    except UnicodeDecodeError:
        return data.decode("utf-8", "surrogateescape")


def _change_number(data: bytes) -> int:
    return int.from_bytes(data[:4], "big") + 1


def fuzz_one_input(data: bytes) -> None:
    """Exercise parse_ssh with untrusted Gerrit query output."""
    text = _decode(data[4:])
    change_number = _change_number(data)
    parser = _get_parser()
    result: object
    try:
        result = parser.parse_ssh(text, change_number)
    except parser.ParseError as exc:
        result = exc
    check_ssh_result(text, change_number, result)


def _seed(text: bytes, change_number: int = 5) -> bytes:
    return (change_number - 1).to_bytes(4, "big") + text


SEEDS = (
    _seed(
        b'{"project":"sandbox","number":5,"status":"NEW"}\n'
        + b'{"type":"stats","rowCount":1}\n'
    ),
    _seed(
        b'{"project":"sandbox","number":5,"status":"NEW","subject":"A\xc2\x85B"}\n'
        + b'{"type":"stats","rowCount":1}\n'
    ),
    _seed(b'{"type":"stats","rowCount":0}\n'),
    _seed(
        b'{"number":true,"status":"MERGED"}\n' + b'{"type":"stats","rowCount":1}\n',
        1,
    ),
    _seed(b'{"number":5.0,"status":"MERGED"}\n' + b'{"type":"stats","rowCount":1}\n'),
    _seed(b'{"number":5,"status":"new"}\n' + b'{"type":"stats","rowCount":1}\n'),
    _seed(
        b'{"number":5,"status":"new"}\n'
        + b'{"number":5,"status":"NEW"}\n'
        + b'{"type":"stats","rowCount":2}\n'
    ),
    _seed(
        b'{"type":"error","message":"unavailable"}\n'
        + b'{"type":"stats","rowCount":0}\n'
    ),
    _seed(b"not JSON\n" + b'{"type":"stats","rowCount":1}\n'),
    _seed(b"\xed\xa0\x80\n"),
    _seed(b"\xed\xb0\x80\n"),
    _seed(b"[" * 100_000 + b"\n" + b'{"type":"stats","rowCount":1}\n'),
    _seed(
        b'{"number":'
        + b"1" * 5000
        + b',"status":"NEW"}\n'
        + b'{"type":"stats","rowCount":1}\n'
    ),
    _seed(
        b'{"number":5,"status":"NEW","unrelated":'
        + b"1" * 5000
        + b'}\n{"type":"stats","rowCount":1}\n'
    ),
    _seed(b'{"type":"stats","rowCount":0,"unrelated":' + b"1" * 5000 + b"}\n"),
    _seed(b'{"type":"stats","rowCount":' + b"1" * 5000 + b"}\n"),
)


def main() -> None:
    import atheris  # type: ignore[import-not-found]  # pyright: ignore[reportMissingModuleSource]

    fuzzing = cast("_Atheris", _as_object(atheris))
    with fuzzing.instrument_imports():
        _ = _get_parser()

    arguments = list(sys.argv)
    if any(Path(argument).is_file() for argument in arguments[1:]):
        _ = fuzzing.Setup(arguments, fuzz_one_input)
        _ = fuzzing.Fuzz()
        return

    with tempfile.TemporaryDirectory(prefix="fuzz-parse-ssh-") as seed_dir:
        for index, seed in enumerate(SEEDS):
            _ = Path(seed_dir, f"seed-{index:03d}").write_bytes(seed)
        arguments.append(seed_dir)
        _ = fuzzing.Setup(arguments, fuzz_one_input)
        _ = fuzzing.Fuzz()


if __name__ == "__main__":
    main()
