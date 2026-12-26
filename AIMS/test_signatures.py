"""Offline regression suite. No Windows changes or provider calls."""
import unittest
from evaluation import cas, site
from evidence_match import fingerprint


class Signatures(unittest.TestCase):
    def test_reference_cases(self):
        for kind, message, agents, expected in cas:
            with self.subTest(kind=kind, message=message, expected=expected):
                observed = fingerprint({"kind": kind, "description": message},
                                       agents, {"disque": 95, "ram": 90})
                self.assertEqual((observed or {}).get("code"), expected)

    def test_absent_contradictory_or_unrelated_evidence(self):
        zero = ["0.0.0.0"]
        for message, answers, entries in [
            ("www.google.com", zero, []),
            ("www.google.com", zero, [*zero, "192.0.2.1"]),
            ("www.google.com", [*zero, "192.0.2.1"], zero),
            ("www.example.org", zero, zero),
        ]:
            with self.subTest(message=message, answers=answers, entries=entries):
                self.assertIsNone(fingerprint(
                    {"kind": "Réseau", "description": message},
                    site(answers, entries), {}
                ))
