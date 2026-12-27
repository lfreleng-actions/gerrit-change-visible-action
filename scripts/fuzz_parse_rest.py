# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Fuzz the documented contracts of parse_rest and parse_version."""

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
_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")
_XSSI_PREFIX = ")]}'"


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

    def parse_rest(self, text: str, change_number: int) -> _Verdict: ...

    def parse_version(self, text: str) -> str: ...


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


def _load(text: str) -> object | None:
    try:
        return cast("object", json.loads(text, parse_int=_integer_token))
    except (ValueError, RecursionError):
        return None


def _expected_rest(text: str, change_number: int) -> object | None:
    value = _load(text.removeprefix(_XSSI_PREFIX))
    if not isinstance(value, dict):
        return None
    record = cast("dict[str, object]", value)
    number = record.get("_number")
    status = record.get("status")
    if (
        not isinstance(number, _IntegerToken)
        or number.text != str(change_number)
        or not isinstance(status, str)
        or _STATUS.fullmatch(status) is None
    ):
        return None
    return (True, status)


def _expected_version(text: str) -> str | None:
    value = _load(text.removeprefix(_XSSI_PREFIX))
    if not isinstance(value, str) or _VERSION.fullmatch(value) is None:
        return None
    return value


def check_rest_result(text: str, change_number: int, actual: object) -> None:
    """Check parse_rest against an independently parsed JSON record."""
    expected = _expected_rest(text, change_number)
    parser = _get_parser()
    if expected is None:
        if type(actual) is not parser.ParseError:
            raise AssertionError("parse_rest must reject this response")
        return
    if type(actual) is not parser.Verdict:
        raise AssertionError("parse_rest returned the wrong result type")
    verdict = cast("_Verdict", actual)
    if (
        type(verdict.visible) is not bool
        or verdict.visible is not True
        or type(verdict.status) is not str
        or (verdict.visible, verdict.status) != expected
    ):
        raise AssertionError("parse_rest returned the wrong verdict")


def check_version_result(text: str, actual: object) -> None:
    """Check parse_version against its documented version-string grammar."""
    expected = _expected_version(text)
    parser = _get_parser()
    if expected is None:
        if type(actual) is not parser.ParseError:
            raise AssertionError("parse_version must reject this response")
        return
    if type(actual) is not str or actual != expected:
        raise AssertionError("parse_version returned the wrong version")


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8", "surrogatepass")
    except UnicodeDecodeError:
        return data.decode("utf-8", "surrogateescape")


def _change_number(data: bytes) -> int:
    return int.from_bytes(data[:4], "big") + 1


def fuzz_one_input(data: bytes) -> None:
    """Exercise both REST response parsers with the same untrusted text."""
    text = _decode(data[4:])
    change_number = _change_number(data)
    parser = _get_parser()
    rest_result: object
    try:
        rest_result = parser.parse_rest(text, change_number)
    except parser.ParseError as exc:
        rest_result = exc
    check_rest_result(text, change_number, rest_result)

    version_result: object
    try:
        version_result = parser.parse_version(text)
    except parser.ParseError as exc:
        version_result = exc
    check_version_result(text, version_result)


def _seed(text: bytes, change_number: int = 5) -> bytes:
    return (change_number - 1).to_bytes(4, "big") + text


SEEDS = (
    _seed(b')]}\'\n{"_number":5,"status":"NEW"}\n'),
    _seed(b'{"_number":5,"status":"MERGED"}\n'),
    _seed(b'{"_number":true,"status":"NEW"}\n', 1),
    _seed(b'{"_number":5.0,"status":"NEW"}\n'),
    _seed(b'{"_number":5,"status":"new"}\n'),
    _seed(b'"3.7.2"\n'),
    _seed(b')]}\'\n"3.13.0-rc1"\n'),
    _seed(b"1\n"),
    _seed(b"not JSON\n"),
    _seed(b"\xed\xa0\x80\n"),
    _seed(b"\xed\xb0\x80\n"),
    _seed(b")]}'\n" + b"[" * 100_000 + b"\n"),
    _seed(b'{"_number":' + b"1" * 5000 + b',"status":"NEW"}\n'),
    _seed(b'{"_number":5,"status":"NEW","unrelated":' + b"1" * 5000 + b"}\n"),
    _seed(b"1" * 5000 + b"\n"),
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

    with tempfile.TemporaryDirectory(prefix="fuzz-parse-rest-") as seed_dir:
        for index, seed in enumerate(SEEDS):
            _ = Path(seed_dir, f"seed-{index:03d}").write_bytes(seed)
        arguments.append(seed_dir)
        _ = fuzzing.Setup(arguments, fuzz_one_input)
        _ = fuzzing.Fuzz()


if __name__ == "__main__":
    main()
