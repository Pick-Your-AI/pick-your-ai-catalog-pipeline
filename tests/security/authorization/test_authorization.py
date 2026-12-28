"""Synthetic-only authorization tests (no IO, no real credentials)."""
import copy
import json
import unittest
from unittest.mock import patch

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

    def test_redaction_url_userinfo(self):
        cases = (
            (
                "GET https://svc_user:SUPER_SECRET_PASS@api.example.invalid/v1/items failed",
                f"GET https://{REDACTED}@api.example.invalid/v1/items failed",
                ("svc_user", "SUPER_SECRET_PASS"),
            ),
            (
                "https://token_only_99@api.example.invalid/v1/items",
                f"https://{REDACTED}@api.example.invalid/v1/items",
                ("token_only_99",),
            ),
            (
                "redis://:cache_secret_1@cache.example.invalid:6379/0",
                f"redis://{REDACTED}@cache.example.invalid:6379/0",
                ("cache_secret_1",),
            ),
            (
                "https://user%40corp:p%40ss%3Aword%2F1@api.example.invalid/v1/items",
                f"https://{REDACTED}@api.example.invalid/v1/items",
                ("user%40corp", "p%40ss%3Aword%2F1"),
            ),
            (
                "https://svc_user:p@ssword@api.example.invalid/v1/items",
                f"https://{REDACTED}@api.example.invalid/v1/items",
                ("svc_user", "ssword"),
            ),
            (
                "postgresql+psycopg://db_user:DB_PASS_1@db.example.invalid:5432/app",
                f"postgresql+psycopg://{REDACTED}@db.example.invalid:5432/app",
                ("db_user", "DB_PASS_1"),
            ),
            (
                "https://token:SECRET_VAL@api.example.invalid/v1",
                f"https://{REDACTED}@api.example.invalid/v1",
                ("SECRET_VAL",),
            ),
            (
                "https://u1:p1@api.example.invalid/@handle",
                f"https://{REDACTED}@api.example.invalid/@handle",
                ("u1", "p1"),
            ),
            (
                "https://u1:p1@api.example.invalid/path?user=a@b",
                f"https://{REDACTED}@api.example.invalid/path?user=a@b",
                ("u1", "p1"),
            ),
            (
                "https://u1:PASS1@api.example.invalid/v1?password=PASS2&page=1",
                f"https://{REDACTED}@api.example.invalid/v1?password={REDACTED}&page=1",
                ("PASS1", "PASS2"),
            ),
        )
        for raw, expected, secrets in cases:
            with self.subTest(raw=raw):
                out = redact(raw)
                self.assertEqual(out, expected)
                for secret in secrets:
                    self.assertNotIn(secret, out)
                self.assertEqual(redact(out), expected)

        embedded = redact('{"url": "https://svc_user:SUPER_SECRET_PASS@api.example.invalid/v1/items"}')
        self.assertNotIn("SUPER_SECRET_PASS", embedded)
        self.assertEqual(json.loads(embedded)["url"], f"https://{REDACTED}@api.example.invalid/v1/items")

    def test_redaction_url_password_with_unencoded_delimiter(self):
        cases = [(f"postgres://svc_user:PASS{char}WORD@db.example.invalid:5432/app",
                  f"postgres://{REDACTED}@db.example.invalid:5432/app") for char in "/\\?# '\"<>`"]
        cases += [
            ("redis://:PASS/WORD@cache.example.invalid:6379/0", f"redis://{REDACTED}@cache.example.invalid:6379/0"),
            ("https://user:PASS/W@RD/1@api.example.invalid/v1", f"https://{REDACTED}@api.example.invalid/v1"),
            ("http://CORP\\svc_user:PASSWORD@proxy.example.invalid:8080",
             f"http://{REDACTED}@proxy.example.invalid:8080"),
            ("connect https://user:PASS/WORD@api.example.invalid failed, mail ops@example.invalid",
             f"connect https://{REDACTED}@api.example.invalid failed, mail ops@example.invalid"),
            # The value of a sensitive name stays masked when it contains an "@" itself.
            ("http://proxy:corp failed, password: PASS@WORD", f"http://proxy:corp failed, password: {REDACTED}"),
            ("https://user:PASS/WORD@api.example.invalid/?password=PASS@WORD",
             f"https://{REDACTED}@api.example.invalid/?password={REDACTED}"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(redact(raw), expected)
                self.assertEqual(redact(expected), expected)

    def test_redaction_url_userinfo_safe_controls(self):
        controls = (
            "user@example.com",
            "mailto:user@example.com",
            "https://example.invalid/@handle",
            "https://example.invalid/@handle/posts",
            "https://example.invalid/path?user=a@b",
            "https://example.invalid?user=a@b",
            "https://example.invalid#user@section",
            "https://example.invalid:8443/@handle",
            "https://example.invalid:8443, or mail user@example.com",
            "https://example.invalid: mail user@example.com",
            "http://[::1]:8080/@handle",
            "file://C:/node_modules/@scope/pkg/index.js",
            "mongodb://db1.example.invalid:27017,db2.example.invalid:27017/app?owner=a@b",
            "http://localhost:port\nmail user@example.com",
            "see https://example.invalid/docs or contact user@example.com",
            "{'url': 'https://example.invalid', 'email': 'user@example.com'}",
            "<https://example.invalid><user@example.com>",
        )
        for text in controls:
            with self.subTest(text=text):
                self.assertEqual(redact(text), text)

    def test_redaction_long_hostile_text_stays_linear(self):
        # No timer, so this cannot be flaky: a pattern that rescans the text needs many minutes per input.
        for unit in ("a+", "a://b:", "token"):
            text = unit * (1_000_000 // len(unit))
            with self.subTest(unit=unit):
                out = redact(text + " https://a.invalid/?next=https://b.invalid/?sig=VAL7 token=VAL8")
                self.assertEqual(out, f"{text} {REDACTED} token={REDACTED}")

    def test_redaction_deep_json_string_fails_closed_without_context_leak(self):
        deep_array = "[" * 20000 + "]" * 20000
        deep_object = '{"a":' * 20000 + '"PRIVATE_SENTINEL"' + "}" * 20000
        for payload in (
            deep_array,
            deep_object,
            {"payload": deep_array},
            "[" * 17 + "]" * 17,
        ):
            with self.subTest(payload_type=type(payload).__name__):
                with self.assertRaises(AuthorizationError) as ctx:
                    redact(payload)
                self.assertEqual(str(ctx.exception), "telemetry too deep")
                self.assertIsNone(ctx.exception.__cause__)
                self.assertIsNone(ctx.exception.__context__)
                self.assertNotIn("PRIVATE_SENTINEL", str(ctx.exception))

        # Exact max depth still succeeds, and brackets inside JSON strings are ignored.
        at_limit = "[" * 16 + "]" * 16
        self.assertEqual(redact(at_limit), at_limit)
        quoted_brackets = '{"note": "' + "[" * 100 + '", "token": "SECRET_9"}'
        redacted_quoted = redact(quoted_brackets)
        self.assertNotIn("SECRET_9", redacted_quoted)
        self.assertEqual(json.loads(redacted_quoted)["note"], "[" * 100)

        # Unclosed deep brackets are not valid JSON and must not crash json.loads.
        unclosed = "[" * 20000 + " https://u:SECRET_7@api.example.invalid/v1"
        redacted_unclosed = redact(unclosed)
        self.assertNotIn("SECRET_7", redacted_unclosed)
        self.assertIn(f"https://{REDACTED}@api.example.invalid/v1", redacted_unclosed)

        # Deeply nested text that is not JSON is ordinary text, not a refusal.
        nested_text = "[a" * 17 + "]" * 17
        self.assertEqual(redact(nested_text), nested_text)

        # Balanced non-JSON brackets do not trigger the nesting guard and still redact URLs.
        non_json = "[tag] " * 30 + "https://u:SECRET_8@api.example.invalid/v1"
        redacted_non_json = redact(non_json)
        self.assertNotIn("SECRET_8", redacted_non_json)
        self.assertIn(f"https://{REDACTED}@api.example.invalid/v1", redacted_non_json)

        # Even if json.loads itself raises RecursionError, it fails closed with clean context.
        with patch("src.security.authorization.json.loads", side_effect=RecursionError("PRIVATE_SENTINEL")):
            with self.assertRaises(AuthorizationError) as ctx:
                redact('{"ok": 1}')
        self.assertEqual(str(ctx.exception), "telemetry too deep")
        self.assertIsNone(ctx.exception.__cause__)
        self.assertIsNone(ctx.exception.__context__)
        self.assertNotIn("PRIVATE_SENTINEL", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
