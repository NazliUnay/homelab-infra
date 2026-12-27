"""Tests for the rules of the panel. Nothing here touches real servers."""

import http.client
import http.server
import json
import threading
import unittest
from unittest import mock

import server

TOKEN = "test-token"


def lab(memory=8000, **states):
    result = server.Lab(server.read_servers())
    result.states.update({name: "off" for name in result.servers})
    result.states.update({name.replace("_", "-"): state for name, state in states.items()})
    result.memory = memory
    return result


class Rules(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(server, "run", return_value=mock.Mock(returncode=0, stdout="", stderr=""))
        self.run = patcher.start()
        self.addCleanup(patcher.stop)

    def test_servers_come_from_the_vagrantfile(self):
        self.assertEqual({"edge-01", "edge-02", "app-01", "mon-01"}, set(server.read_servers()))
        self.assertEqual("192.168.56.11", server.read_servers()["edge-01"]["ip"])

    def test_one_of_two_edges_stops_without_a_question(self):
        lab(edge_01="on", edge_02="on").act("stop", "edge-01", False)
        self.assertIn("acpipowerbutton", self.run.call_args.args[0])

    def test_last_edge_needs_confirmation(self):
        subject = lab(edge_01="on")
        with self.assertRaises(server.NeedsConfirmation):
            subject.act("stop", "edge-01", False)
        self.run.assert_not_called()
        subject.act("stop", "edge-01", True)
        self.run.assert_called_once()

    def test_an_edge_that_is_shutting_down_does_not_count(self):
        subject = lab(edge_01="on", edge_02="on")
        subject.act("stop", "edge-01", False)
        with self.assertRaises(server.NeedsConfirmation):
            subject.act("stop", "edge-02", False)

    def test_low_memory_needs_confirmation(self):
        with self.assertRaises(server.NeedsConfirmation):
            lab(memory=1800).act("start", "app-01", False)
        lab(memory=2100).act("start", "app-01", False)

    def test_servers_that_are_starting_count_towards_memory(self):
        with self.assertRaises(server.NeedsConfirmation):
            lab(memory=3000, mon_01="starting").act("start", "app-01", False)

    def test_unplug_always_needs_confirmation(self):
        with self.assertRaises(server.NeedsConfirmation):
            lab(app_01="on").act("unplug", "app-01", False)
        self.run.assert_not_called()

    def test_a_server_that_lost_power_is_not_shown_as_answering(self):
        subject = lab(edge_01="on")
        subject.vip = "edge-01"
        self.assertEqual("edge-01", subject.snapshot()["holder"])
        subject.act("unplug", "edge-01", True)
        self.assertIsNone(subject.snapshot()["holder"])

    def test_unknown_actions_and_names_are_refused(self):
        for action, name in (("destroy", "edge-01"), ("start", "edge-01; id"), ("start", ""), ("execute", "edge-01")):
            with self.subTest(action=action, name=name), self.assertRaises(server.Refused):
                lab().act(action, name, True)
        self.run.assert_not_called()

    def test_failure_is_reported_and_logged(self):
        self.run.return_value = mock.Mock(returncode=1, stdout="", stderr="VBoxManage: error: locked\nmore")
        subject = lab()
        with self.assertRaisesRegex(server.Refused, "locked"):
            subject.act("start", "edge-01", False)
        self.assertFalse(subject.log[0]["ok"])
        self.assertEqual("off", subject.states["edge-01"])

    def test_the_new_state_is_visible_while_virtualbox_is_working(self):
        subject, seen = lab(), []

        def slow(*_args, **_kwargs):
            seen.append(subject.snapshot()["servers"][0]["state"])
            with self.assertRaisesRegex(server.Refused, "açılıyor"):
                subject.act("start", "edge-01", False)
            return mock.Mock(returncode=0, stdout="", stderr="")

        self.run.side_effect = slow
        subject.act("start", "edge-01", False)
        self.assertEqual(["starting"], seen)

    def test_one_missed_check_does_not_change_an_open_server(self):
        subject, everything = lab(edge_01="on"), set(server.read_servers())
        states = [subject.state_of("edge-01", everything, {"edge-01"}, False) for _ in range(server.SSH_MISSES)]
        self.assertEqual(["on"] * (server.SSH_MISSES - 1) + ["starting"], states)

    def test_states(self):
        subject, everything = lab(), set(server.read_servers())
        self.assertEqual("missing", subject.state_of("app-01", set(), set(), False))
        self.assertEqual("off", subject.state_of("app-01", everything, set(), False))
        self.assertEqual("starting", subject.state_of("app-01", everything, {"app-01"}, False))
        self.assertEqual("on", subject.state_of("app-01", everything, {"app-01"}, True))
        subject.act("start", "app-01", False)
        self.assertEqual("starting", subject.state_of("app-01", everything, set(), False))


class Requests(unittest.TestCase):
    def setUp(self):
        self.lab = lab()
        self.lab.act = mock.Mock(return_value="tamam")
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
        self.port = self.http.server_address[1]
        self.http.RequestHandlerClass = server.make_handler(self.lab, TOKEN, self.port)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def ask(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body, {key.replace("_", "-"): value for key, value in headers.items()})
        response = connection.getresponse()
        return response, response.read().decode()

    def test_page_has_a_strict_policy(self):
        response, body = self.ask("GET", "/")
        self.assertEqual(200, response.status)
        self.assertIn("default-src 'none'", response.getheader("Content-Security-Policy"))
        self.assertNotIn("__NONCE__", body)
        self.assertNotIn("__TOKEN__", body)

    def test_other_host_names_are_refused(self):
        for path in ("/", "/api/state"):
            self.assertEqual(403, self.ask("GET", path, Host="evil.example")[0].status)

    def test_action_needs_the_token(self):
        body = json.dumps({"action": "start", "name": "edge-01"})
        self.assertEqual(403, self.ask("POST", "/api/act", body)[0].status)
        self.assertEqual(403, self.ask("POST", "/api/act", body, X_Panel_Token="wrong")[0].status)
        self.lab.act.assert_not_called()
        self.assertEqual(200, self.ask("POST", "/api/act", body, X_Panel_Token=TOKEN)[0].status)
        self.lab.act.assert_called_once_with("start", "edge-01", False)

    def test_malformed_requests_are_refused(self):
        for body in ("", "[]", "{", "x" * 2000):
            self.assertEqual(400, self.ask("POST", "/api/act", body, X_Panel_Token=TOKEN)[0].status)
        self.lab.act.assert_not_called()


if __name__ == "__main__":
    unittest.main()
