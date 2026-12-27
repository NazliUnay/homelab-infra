"""Tests for the recovery actions. Nothing here touches real servers."""

import json
import unittest
from unittest import mock

import recovery
import server
from errors import NeedsConfirmation, Refused

DROPS = """2026-12-26 16:01:40.875661+00  base/16384/16393 base/16384/16398
2026-12-26 16:02:00.5+00  base/16384/t3_16400
noise
2026-12-26 17:00:00.000001+00  base/16384/16405
"""
FIRST, LAST = "2026-12-26T16:01:40.875661Z", "2026-12-26T17:00:00.000001Z"


class Parsing(unittest.TestCase):
    def test_drops_are_newest_first_without_temporary_tables(self):
        self.assertEqual([{"id": LAST, "files": 1}, {"id": FIRST, "files": 2}], recovery.parse_drops(DROPS))

    def test_counts(self):
        self.assertEqual({"public.orders": 50500, "public.empty": 0},
                         recovery.parse_counts("Rows:\npublic.orders\t50500\npublic.empty\t0\nRECOVERED in 5 seconds"))

    def test_target_is_just_before_the_drop(self):
        self.assertEqual("2026-12-26 16:01:40.874661+00", recovery.just_before(FIRST))
        self.assertEqual("2026-12-26 16:59:59.999001+00", recovery.just_before(LAST))


class Actions(unittest.TestCase):
    def setUp(self):
        self.lab = server.Lab(server.read_servers())
        self.lab.states.update({"app-01": "on", "mon-01": "on", "edge-01": "off", "edge-02": "off"})
        self.subject = self.lab.recovery
        self.commands, self.answers = [], {}
        patches = [mock.patch.object(self.subject, "ssh", side_effect=self.ssh),
                   mock.patch.object(recovery.threading, "Thread", side_effect=self.at_once)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def ssh(self, host, command, **_options):
        self.commands.append((host, command))
        for part, answer in self.answers.items():
            if part in command:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return ""

    @staticmethod
    def at_once(target, args, daemon):  # pylint: disable=unused-argument
        return mock.Mock(start=lambda: target(*args))

    def rewound(self, live="public.customers\t1000\n"):
        self.answers = {"pg-find-drops": DROPS, "row-counts": live,
                        "pg-pitr-restore": "public.customers\t1000\npublic.orders\t50500\nRECOVERED in 5.2 seconds"}
        self.lab.act("find", "24", False)
        self.lab.act("rewind", FIRST, False)

    def test_missing_tables_come_first(self):
        self.rewound()
        self.assertEqual([("public.orders", None), ("public.customers", 1000)],
                         [(t["name"], t["live"]) for t in self.subject.recovered["tables"]])
        self.assertTrue(self.subject.job["ok"])

    def test_only_listed_moments_are_accepted(self):
        for moment in (FIRST, "'; reboot; '", ""):
            with self.subTest(moment=moment), self.assertRaises(Refused):
                self.lab.act("rewind", moment, True)
        self.assertEqual([], self.commands)

    def test_an_existing_table_is_never_overwritten(self):
        self.rewound()
        self.commands.clear()
        with self.assertRaisesRegex(Refused, "zaten var"):
            self.lab.act("put-back", "public.customers", True)
        self.assertEqual([], self.commands)

    def test_put_back_asks_first_and_checks_the_rows(self):
        self.rewound()
        self.commands.clear()
        with self.assertRaises(NeedsConfirmation):
            self.lab.act("put-back", "public.orders", False)
        self.assertEqual([], self.commands)
        self.answers["row-counts"] = "public.customers\t1000\npublic.orders\t50499\n"
        self.lab.act("put-back", "public.orders", True)
        self.assertFalse(self.subject.job["ok"])

    def test_a_failed_copy_never_reaches_the_live_database(self):
        self.rewound()
        self.commands.clear()
        self.answers["pg_dump"] = Refused("bağlantı koptu")
        self.lab.act("put-back", "public.orders", True)
        self.assertFalse(self.subject.job["ok"])
        self.assertEqual(["mon-01"], [host for host, _ in self.commands])

    def test_unusual_table_names_are_refused(self):
        self.subject.recovered = {"moment": FIRST, "tables": [{"name": "public.a b; id", "rows": 1, "live": None}]}
        with self.assertRaises(Refused):
            self.lab.act("put-back", "public.a b; id", True)
        self.assertEqual([], self.commands)

    def test_both_servers_must_be_on(self):
        self.lab.states["app-01"] = "off"
        with self.assertRaisesRegex(Refused, "açık olmalı"):
            self.lab.act("find", "1", False)

    def test_one_job_at_a_time_and_a_warning_before_switching_off(self):
        self.subject.job = {"title": "Yedek testi", "text": "", "running": True, "ok": None}
        with self.assertRaisesRegex(Refused, "Yedek testi"):
            self.lab.act("find", "1", False)
        with self.assertRaisesRegex(NeedsConfirmation, "yarıda"):
            self.lab.act("stop", "mon-01", False)

    def test_a_failed_backup_test_is_not_reported_as_good(self):
        self.answers = {"evidence": json.dumps({"result": "passed", "rows": 1, "restore_seconds": 1}),
                        "pg-restore-test.service": Refused("failed")}
        self.lab.act("test-backup", "", False)
        self.assertFalse(self.subject.job["ok"])

    def test_problems_with_a_known_reason_are_explained(self):
        mock.patch.stopall()
        failure = mock.Mock(returncode=1, stdout="", stderr="Changes up to x are not archived yet, try again")
        with mock.patch.object(recovery.subprocess, "run", return_value=failure):
            with self.assertRaisesRegex(Refused, "İki dakika sonra"):
                recovery.Recovery(self.lab).ssh("mon-01", "true")


if __name__ == "__main__":
    unittest.main()
