"""Synthetic-only authorization tests (no IO, no real credentials)."""
import copy
import json
import unittest

from src.security.authorization import (DEFAULT_POLICY, REDACTED, AuthorizationError,
                                        authorize, check_grant, check_policy, redact, rotate)

NOW = "2026-01-01T00:30:00Z"


def grant(gid="synthetic:g1", principal="synthetic:p1", role="connector", adapter="synthetic:adapter-a",
          env="synthetic-local", issued="2026-01-01T00:00:00Z", expires="2026-01-01T01:00:00Z"):
    g = {"grant_id": gid, "principal_id": principal, "role": role, "environment": env,
         "issued_at": issued, "expires_at": expires}
    if adapter and role == "connector":
        g["adapter_id"] = adapter
    return g


def ask(action, gid="synthetic:g1", env="synthetic-local", **extra):
    return {"grant_id": gid, "action": action, "environment": env, **extra}


class AuthorizationTests(unittest.TestCase):
    def test_allowed_actions(self):
        self.assertTrue(authorize(ask("observation.write"), [grant()], now=NOW)["allowed"])
        self.assertTrue(authorize(ask("secret.use", adapter_id="synthetic:adapter-a"), [grant()], now=NOW)["allowed"])
        for role, action in (("scheduler", "job.enqueue"), ("reviewer", "review.decide"),
                             ("signer", "release.sign"), ("delivery", "artifact.read_public")):
            g = grant(role=role, principal="synthetic:" + role)
            self.assertTrue(authorize(ask(action), [g], now=NOW)["allowed"])

    def test_cross_role_state_changes_denied(self):
        cases = {"connector": ["review.decide", "release.sign", "artifact.read_public", "job.enqueue"],
                 "scheduler": ["observation.write", "review.decide", "release.sign"],
                 "reviewer": ["observation.write", "release.sign"],
                 "signer": ["review.decide", "observation.write", "restricted_observation.read"],
                 "delivery": ["restricted_observation.read", "observation.write", "review.decide", "release.sign"]}
        for role, actions in cases.items():
            g = grant(role=role, principal="synthetic:x")
            for action in actions:
                with self.assertRaises(AuthorizationError, msg=(role, action)):
                    authorize(ask(action), [g], now=NOW)

    def test_nobody_publishes_or_edits_research_authority(self):
        for role in DEFAULT_POLICY["roles"]:
            g = grant(role=role, principal="synthetic:x")
            for action in ("release.publish", "research_authority.write"):
                with self.assertRaises(AuthorizationError):
                    authorize(ask(action), [g], now=NOW)

    def test_policy_cannot_add_unknown_or_forbidden_action(self):
        for action in ("release.publish", "research_authority.write", "anything"):
            policy = copy.deepcopy(DEFAULT_POLICY)
            policy["roles"]["connector"]["actions"].append(action)
            with self.assertRaises(AuthorizationError):
                check_policy(policy)
        policy = copy.deepcopy(DEFAULT_POLICY)
        policy["production_eligible"] = True
        with self.assertRaises(AuthorizationError):
            check_policy(policy)

    def test_secret_bound_to_adapter_and_environment(self):
        with self.assertRaises(AuthorizationError):
            authorize(ask("secret.use", adapter_id="synthetic:adapter-b"), [grant()], now=NOW)
        with self.assertRaises(AuthorizationError):
            authorize(ask("secret.use"), [grant()], now=NOW)
        with self.assertRaises(AuthorizationError):
            authorize(ask("secret.use", env="synthetic-ci", adapter_id="synthetic:adapter-a"), [grant()], now=NOW)

    def test_expiry_and_lifetime(self):
        for now in ("2025-12-31T23:59:59Z", "2026-01-01T01:00:00Z"):
            with self.assertRaises(AuthorizationError):
                authorize(ask("observation.write"), [grant()], now=now)
        with self.assertRaises(AuthorizationError):
            authorize(ask("observation.write"), [grant(expires="2026-01-01T02:00:01Z")], now=NOW)
        with self.assertRaises(AuthorizationError):
            authorize(ask("observation.write"), [grant(expires="2026-01-01T00:00:00Z")], now=NOW)

    def test_revocation_and_unknown_grant(self):
        with self.assertRaises(AuthorizationError):
            authorize(ask("observation.write"), [grant()], now=NOW, revoked=frozenset({"synthetic:g1"}))
        with self.assertRaises(AuthorizationError):
            authorize(ask("observation.write", gid="synthetic:none"), [grant()], now=NOW)

    def test_one_principal_cannot_hold_incompatible_roles(self):
        gs = [grant(), grant(gid="synthetic:g2", role="signer", adapter=None)]
        with self.assertRaises(AuthorizationError):
            authorize(ask("observation.write"), gs, now=NOW)
        gs = [grant(), grant(gid="synthetic:g2", principal="synthetic:p2", role="signer", adapter=None)]
        self.assertTrue(authorize(ask("observation.write"), gs, now=NOW)["allowed"])

    def test_revoked_or_expired_conflicting_grant_does_not_block(self):
        signer = grant(gid="synthetic:g2", role="signer", adapter=None)
        got = authorize(ask("observation.write"), [grant(), signer], now=NOW, revoked=frozenset({"synthetic:g2"}))
        self.assertTrue(got["allowed"])
        old_signer = grant(gid="synthetic:g2", role="signer", adapter=None,
                           issued="2025-12-31T22:00:00Z", expires="2025-12-31T23:00:00Z")
        self.assertTrue(authorize(ask("observation.write"), [grant(), old_signer], now=NOW)["allowed"])
        # A live conflicting grant still denies, and a revoked grant is still validated.
        with self.assertRaises(AuthorizationError):
            authorize(ask("observation.write"), [grant(), signer], now=NOW)
        bad = dict(signer, expires_at="not-a-time")
        with self.assertRaises(AuthorizationError):
            authorize(ask("observation.write"), [grant(), bad], now=NOW, revoked=frozenset({"synthetic:g2"}))

    def test_check_grant_validates_policy_and_unhashable_request_fields_fail_closed(self):
        with self.assertRaises(AuthorizationError):
            check_grant(grant(), {})
        over_max = copy.deepcopy(DEFAULT_POLICY)
        over_max["max_grant_seconds"] = 86401
        with self.assertRaises(AuthorizationError):
            check_grant(grant(expires="2026-01-02T00:00:01Z"), over_max)
        for bad_req in (
            ask("observation.write", gid=["synthetic:g1"]),
            ask(["observation.write"]),
            ask({"action": "observation.write"}, gid={"id": "x"}),
        ):
            with self.subTest(bad_req=bad_req), self.assertRaises(AuthorizationError) as ctx:
                authorize(bad_req, [grant()], now=NOW)
            self.assertEqual(str(ctx.exception), "denied")

    def test_adapter_binding_rules(self):
        no_adapter = {k: v for k, v in grant().items() if k != "adapter_id"}
        with self.assertRaises(AuthorizationError):
            authorize(ask("observation.write"), [no_adapter], now=NOW)
        g = grant(role="scheduler")
        g["adapter_id"] = "synthetic:adapter-a"
        with self.assertRaises(AuthorizationError):
            authorize(ask("job.enqueue"), [g], now=NOW)

    def test_rotation_keeps_principal_for_audit_continuity(self):
        old = grant()
        new = grant(gid="synthetic:g2", issued="2026-01-01T00:20:00Z", expires="2026-01-01T01:20:00Z")
        r = rotate(old, new)
        self.assertEqual((r["principal_id"], r["revoke"], r["activate"]), ("synthetic:p1", "synthetic:g1", "synthetic:g2"))
        got = authorize(ask("observation.write", gid="synthetic:g2"), [new], now=NOW, revoked=frozenset({"synthetic:g1"}))
        self.assertEqual(got["principal_id"], "synthetic:p1")
        for bad in (grant(gid="synthetic:g2", principal="synthetic:p9"), grant(gid="synthetic:g2", adapter="synthetic:adapter-b"),
                    grant(gid="synthetic:g2", env="synthetic-ci"), grant()):
            with self.assertRaises(AuthorizationError):
                rotate(old, bad)

    def test_errors_do_not_echo_input(self):
        g = grant(gid="synthetic:g1")
        g["principal_id"] = "SECRET-TOKEN"
        with self.assertRaises(AuthorizationError) as ctx:
            authorize(ask("observation.write"), [g], now=NOW)
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_redaction(self):
        data = {"headers": {"Authorization": "Bearer abc.def", "X-Api-Key": "k", "Accept": "json"},
                "url": "see https://host.invalid/o?X-Amz-Signature=abc&x=1 now",
                "note": "sent Bearer abc123 here", "items": [{"cookie": "c", "n": 1}]}
        out = redact(data)
        text = repr(out)
        for leaked in ("abc.def", "abc123", "X-Amz-Signature=abc", "'k'", "'c'"):
            self.assertNotIn(leaked, text)
        self.assertEqual(out["headers"]["Accept"], "json")
        self.assertEqual(out["headers"]["Authorization"], REDACTED)
        self.assertIn("abc.def", repr(data))  # input is not mutated

    def test_redaction_header_lines(self):
        text = "GET / HTTP/1.1\nAccept: json\nX-Auth-Token: TOK1\nSet-Cookie: sid=COOK1; Path=/\r\nauthorization: Basic\n"
        out = redact(text)
        for leaked in ("TOK1", "COOK1"):
            self.assertNotIn(leaked, out)
        self.assertIn("Accept: json", out)
        self.assertIn("X-Auth-Token: " + REDACTED, out)
        self.assertNotIn("TOK2", redact("log line X-Api-Key: TOK2"))

    def test_redaction_query_parameters(self):
        for name in ("api_key", "apikey", "API-KEY", "secret", "password", "token", "client_secret"):
            out = redact(f"https://h.invalid/p?page=2&{name}=VAL1&x=1")
            self.assertNotIn("VAL1", out, msg=name)
        out = redact("form body token=VAL2&page=3")
        self.assertNotIn("VAL2", out)
        self.assertIn("page=3", out)

    def test_redaction_json_string(self):
        out = redact('{"api_key": "VAL3", "inner": {"password": "VAL4"}, "ok": 1}')
        self.assertIsInstance(out, str)
        self.assertNotIn("VAL3", out)
        self.assertNotIn("VAL4", out)
        self.assertEqual(json.loads(out)["ok"], 1)
        self.assertNotIn("VAL5", redact('  [{"token": "VAL5"}]'))
        self.assertNotIn("VAL6", redact('{"body": "{\\"secret\\": \\"VAL6\\"}"}'))
        self.assertEqual(redact("{not json"), "{not json")


if __name__ == "__main__":
    unittest.main()
