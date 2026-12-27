# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Replay the parser fuzz corpora and validate their oracles."""

from __future__ import annotations

import unittest

from scripts import fuzz_parse_rest, fuzz_parse_ssh, parse_response


class FuzzParseRest(unittest.TestCase):
    """The REST and server-version harness seeds and result checks."""

    def test_seed_corpus(self) -> None:
        for index, seed in enumerate(fuzz_parse_rest.SEEDS):
            with self.subTest(seed=index):
                fuzz_parse_rest.fuzz_one_input(seed)

    def test_rest_oracle_rejects_a_wrong_verdict(self) -> None:
        text = ")]}'\n" + '{"_number":5,"status":"NEW"}'
        with self.assertRaises(AssertionError):
            fuzz_parse_rest.check_rest_result(
                text, 5, parse_response.Verdict(visible=False)
            )

    def test_version_oracle_rejects_a_wrong_version(self) -> None:
        fuzz_parse_rest.check_version_result('"3.7.2"', "3.7.2")
        with self.assertRaises(AssertionError):
            fuzz_parse_rest.check_version_result('"3.7.2"', "3.7.3")


class FuzzParseSsh(unittest.TestCase):
    """The SSH query harness seeds and result check."""

    def test_seed_corpus(self) -> None:
        for index, seed in enumerate(fuzz_parse_ssh.SEEDS):
            with self.subTest(seed=index):
                fuzz_parse_ssh.fuzz_one_input(seed)

    def test_oracle_rejects_a_wrong_verdict(self) -> None:
        text = (
            '{"project":"sandbox","number":5,"status":"NEW"}\n'
            '{"type":"stats","rowCount":1}\n'
        )
        with self.assertRaises(AssertionError):
            fuzz_parse_ssh.check_ssh_result(
                text, 5, parse_response.Verdict(visible=False)
            )

    def test_oracle_rejects_verdict_after_bad_first_matching_row(self) -> None:
        text = (
            '{"number":5,"status":"new"}\n'
            '{"number":5,"status":"NEW"}\n'
            '{"type":"stats","rowCount":2}\n'
        )
        with self.assertRaises(AssertionError):
            fuzz_parse_ssh.check_ssh_result(
                text, 5, parse_response.Verdict(visible=True, status="NEW")
            )

    def test_ssh_records_split_only_on_newline(self) -> None:
        text = (
            '{"number":5,"status":"NEW","subject":"A\u0085B"}\n'
            '{"type":"stats","rowCount":1}\n'
        )
        self.assertEqual(
            parse_response.parse_ssh(text, 5),
            parse_response.Verdict(visible=True, status="NEW"),
        )


if __name__ == "__main__":
    _ = unittest.main()
