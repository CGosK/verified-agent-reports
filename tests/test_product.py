import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from vawr import chainlog, check, configure, receiver
from vawr.logdata import api_requests

T0 = datetime(2026, 11, 13, 6, 0, tzinfo=timezone.utc)


def kv(k, v):
    return {"key": k, "value": {"stringValue": v}}


class ReceiverAuthTest(unittest.TestCase):
    def test_plan_becomes_auth_account_and_is_dropped(self):
        a = receiver.attrs([kv("anthropic.plan", "example-plan"), kv("anthropic.seat_type", "example-seat"),
                            kv("anthropic.provider", "firstParty"), kv("user.email", "x@y.z")])
        self.assertEqual(a.get("auth"), "account")
        for k in ("anthropic.plan", "anthropic.seat_type", "user.email"):
            self.assertNotIn(k, a)

    def test_no_plan_means_api_key(self):
        self.assertEqual(receiver.attrs([kv("anthropic.provider", "firstParty")]).get("auth"), "api_key")

    def test_resource_without_provider_gets_no_auth(self):
        self.assertNotIn("auth", receiver.attrs([kv("service.name", "claude-code")]))


class ConfigureTest(unittest.TestCase):
    def test_merge_keeps_other_settings_and_backs_up(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "settings.json")
            json.dump({"theme": "dark", "env": {"FOO": "1"}}, open(path, "w"))
            changes, _ = configure.merge_env(path, {"BAR": "2"}, write=False)
            self.assertEqual(changes, [("BAR", None, "2")])
            self.assertEqual(json.load(open(path))["env"], {"FOO": "1"})  # dry run wrote nothing
            configure.merge_env(path, {"BAR": "2"}, write=True)
            self.assertEqual(json.load(open(path)), {"theme": "dark", "env": {"FOO": "1", "BAR": "2"}})
            self.assertEqual(len([f for f in os.listdir(d) if ".vawr-backup-" in f]), 1)

    def test_tag_rejects_unknown_category(self):
        with self.assertRaises(SystemExit):
            configure.tag_env("marketing", "p")


class CheckCoverageTest(unittest.TestCase):
    def test_unlogged_session_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            projects = os.path.join(d, "projects")
            os.makedirs(os.path.join(projects, "proj"))
            t = (T0 + timedelta(minutes=3, seconds=20)).isoformat().replace("+00:00", "Z")
            usage = {"input_tokens": 5, "output_tokens": 5, "cache_read_input_tokens": 0,
                     "cache_creation_input_tokens": 0}
            with open(os.path.join(projects, "proj", "s1.jsonl"), "w") as fh:
                for rid in ("r1", "r2"):
                    fh.write(json.dumps({"type": "assistant", "requestId": rid, "sessionId": "s1",
                                         "timestamp": t, "message": {"model": "m", "usage": usage}}) + "\n")
            log = os.path.join(d, "events.jsonl")
            chainlog.ChainLog(log).append({"name": "api_request", "time": t, "attributes": {
                "request_id": "r1", "session.id": "s1", "model": "m", "input_tokens": 5,
                "output_tokens": 5, "cache_read_tokens": 0, "cache_creation_tokens": 0,
                "anthropic.provider": "firstParty", "auth": "api_key"}, "resource": {}})
            res = check.run(T0, T0 + timedelta(minutes=10), log, projects)
            self.assertTrue(res["chain"]["ok"])
            self.assertFalse(res["coverage"]["ok"])
            self.assertEqual(res["coverage"]["unlogged_sessions"][0]["requests"], 1)


class AuxiliaryNotDoubleCountedTest(unittest.TestCase):
    def test_metric_usage_already_in_events_counts_once(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "events.jsonl")
            cl = chainlog.ChainLog(log)
            t = (T0 + timedelta(minutes=1)).isoformat()
            # a title request reported as an event...
            cl.append({"name": "api_request", "time": t, "attributes": {
                "request_id": "r1", "session.id": "s", "model": "h", "query_source": "generate_session_title",
                "input_tokens": 100, "output_tokens": 10, "cache_read_tokens": 0, "cache_creation_tokens": 0},
                "resource": {}})
            # ...and the same usage, plus 5 more output tokens, in the auxiliary metric
            for typ, v in (("input", 100), ("output", 15)):
                cl.append({"name": "metric", "metric": "claude_code.token.usage", "time": t, "value": v,
                           "attributes": {"type": typ, "query_source": "auxiliary", "model": "h", "session.id": "s"},
                           "resource": {}})
            reqs = api_requests(log)
            self.assertEqual(sum(sum(r["tokens"].values()) for r in reqs), 115)


class VerifyReportTest(unittest.TestCase):
    def test_matches_then_catches_an_edited_total(self):
        from vawr import report
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "events.jsonl")
            cl = chainlog.ChainLog(log)
            t = (T0 + timedelta(minutes=1)).isoformat()
            for i in range(3):
                cl.append({"name": "api_request", "time": t, "attributes": {
                    "request_id": "r%d" % i, "session.id": "s", "model": "m", "input_tokens": 10,
                    "output_tokens": 5, "cache_read_tokens": 0, "cache_creation_tokens": 0,
                    "category": "safety"}, "resource": {}})
            rep = report.build(log)
            path = os.path.join(d, "report.json")
            json.dump(rep, open(path, "w"))
            cl.append({"name": "api_request", "time": t, "attributes": {"request_id": "late", "input_tokens": 99,
                       "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0,
                       "category": "safety"}, "resource": {}})  # added after the report
            self.assertTrue(check.verify_report(log, path)["ok"])
            rep["categories"][0]["tokens"]["output"] += 1
            json.dump(rep, open(path, "w"))
            self.assertFalse(check.verify_report(log, path)["ok"])


if __name__ == "__main__":
    unittest.main()
