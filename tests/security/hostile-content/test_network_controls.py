"""Synthetic SSRF, redirect and DNS-answer tests. No DNS lookup or socket is used.

Hosts are under the reserved ``example.invalid`` domain. Address literals are
only text given to the checker; nothing connects to them.
"""
import ipaddress
import unittest

from src.security.network_controls import (
    CheckedURL, Destination, UnsafeDestinationError, check_redirect,
    check_resolved_addresses, check_url,
)

HOST = "api.synthetic-source.example.invalid"
ALLOW = (Destination(HOST, "/v1/models"),)
SENTINEL = "PRIVATE_SENTINEL_5521"


class CheckURLTests(unittest.TestCase):
    def refuse(self, url, code=None):
        with self.assertRaises(UnsafeDestinationError) as ctx:
            check_url(url, ALLOW)
        if code:
            self.assertEqual(ctx.exception.code, code)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertIsNone(ctx.exception.__context__)
        return ctx.exception

    def test_canonical_allowlisted_url_passes(self):
        for url in (f"https://{HOST}/v1/models", f"https://{HOST}/v1/models/a-1?page=2"):
            with self.subTest(url=url):
                self.assertEqual(check_url(url, ALLOW).host, HOST)

    def test_ip_literals_and_numeric_hosts_are_refused(self):
        for host in ("127.0.0.1", "169.254.169.254", "2130706433", "0x7f.1", "0177.0.0.1",
                     "127.1", "0x7f000001", "1.2.3.04"):
            with self.subTest(host=host):
                self.refuse(f"https://{host}/v1/models", "host_not_canonical")
        self.refuse("https://[::1]/v1/models", "port_or_ip_literal")
        self.refuse("https://[::ffff:127.0.0.1]/v1/models", "port_or_ip_literal")

    def test_host_confusion_is_refused(self):
        cases = {
            f"https://{HOST}@evil.example.invalid/v1/models": "userinfo_present",
            f"https://evil.example.invalid#@{HOST}/v1/models": "fragment_present",
            f"https://{HOST}:8443/v1/models": "port_or_ip_literal",
            f"https://{HOST}./v1/models": "host_not_canonical",
            f"https://{HOST.upper()}/v1/models": "host_not_canonical",
            "https://localhost/v1/models": "host_not_canonical",
            "https://xn--80ak6aa92e.example.invalid/v1/models": "destination_not_allowlisted",
            f"https://{HOST}.evil.example.invalid/v1/models": "destination_not_allowlisted",
            f"https://evil-{HOST}/v1/models": "destination_not_allowlisted",
        }
        for url, code in cases.items():
            with self.subTest(url=url):
                self.refuse(url, code)
        self.refuse("https://аpi.synthetic-source.example.invalid/v1/models", "url_characters")

    def test_scheme_and_character_tricks_are_refused(self):
        for url in (f"http://{HOST}/v1/models", f"HTTPS://{HOST}/v1/models",
                    f"file:///etc/passwd", f"gopher://{HOST}/v1/models",
                    f"https:/{HOST}/v1/models", f" https://{HOST}/v1/models"):
            with self.subTest(url=url):
                self.refuse(url)
        for url in (f"https://{HOST}\\@evil.example.invalid/v1/models",
                    f"https://{HOST}/v1/models\r\nHost: evil.example.invalid",
                    f"https://{HOST}/v1/models\x00", f"https://{HOST}/v1/models\t"):
            with self.subTest(url=url):
                self.refuse(url, "url_characters")

    def test_path_traversal_is_refused(self):
        for path in ("/v1/models/../admin", "/v1/models/./x", "/v1/models/%2e%2e/admin",
                     "/v1/models/%2E%2E%2Fadmin", "/v1/models/%2fadmin", "/v1/models/%5cadmin",
                     "/v1/models/%00", "/v1/models//x", "/v1/modelsx", "/v1/model"):
            with self.subTest(path=path):
                self.refuse(f"https://{HOST}{path}")

    def test_length_and_type_limits(self):
        self.refuse(f"https://{HOST}/v1/models/" + "a" * 2048, "url_length")
        self.refuse(b"https://example.invalid/", "url_not_text")
        with self.assertRaises(ValueError):
            check_url(f"https://{HOST}/v1/models", ())
        with self.assertRaises(ValueError):
            check_url(f"https://{HOST}/v1/models", ({"host": HOST, "path_prefix": "/"},))

    def test_allowlist_entries_are_canonical(self):
        for host, prefix in (("127.0.0.1", "/"), ("Example.invalid", "/"), ("x", "/"),
                             (HOST, "v1"), (HOST, "/v1/../x"), (HOST, "/v1/%2e%2e")):
            with self.subTest(host=host, prefix=prefix):
                with self.assertRaises(ValueError):
                    Destination(host, prefix)

    def test_errors_never_echo_input(self):
        exc = self.refuse(f"https://{SENTINEL.lower()}.example.invalid/v1/models")
        self.assertNotIn(SENTINEL.lower(), str(exc))
        exc = self.refuse(f"https://{HOST}/v1/models/../{SENTINEL}")
        self.assertNotIn(SENTINEL, str(exc))


class RedirectTests(unittest.TestCase):
    def setUp(self):
        self.current = check_url(f"https://{HOST}/v1/models", ALLOW)

    def test_absolute_path_and_absolute_url_inside_allowlist_pass(self):
        self.assertEqual(check_redirect(self.current, "/v1/models/page-2", ALLOW).path,
                         "/v1/models/page-2")
        self.assertEqual(check_redirect(self.current, f"https://{HOST}/v1/models?p=3", ALLOW).url,
                         f"https://{HOST}/v1/models?p=3")

    def test_redirects_to_private_or_other_destinations_are_refused(self):
        for location in ("http://169.254.169.254/latest/meta-data/",
                         "https://169.254.169.254/latest/meta-data/",
                         "https://127.0.0.1/v1/models", "//evil.example.invalid/v1/models",
                         f"http://{HOST}/v1/models", "https://evil.example.invalid/v1/models",
                         "../admin", "page-2", "?page=2", "", "/v1/admin", "/\\evil.example.invalid",
                         "javascript:alert(1)", "/v1/models/%2e%2e/admin"):
            with self.subTest(location=location):
                with self.assertRaises(UnsafeDestinationError):
                    check_redirect(self.current, location, ALLOW)

    def test_redirect_needs_a_checked_current_url(self):
        with self.assertRaises(ValueError):
            check_redirect(f"https://{HOST}/v1/models", "/v1/models/x", ALLOW)
        with self.assertRaises(UnsafeDestinationError):
            check_redirect(self.current, None, ALLOW)


class ResolvedAddressTests(unittest.TestCase):
    PUBLIC = ("1.1.1.1", "2606:4700:4700::1111")

    def refuse(self, addresses, code="address_not_public"):
        with self.assertRaises(UnsafeDestinationError) as ctx:
            check_resolved_addresses(HOST, addresses)
        self.assertEqual(ctx.exception.code, code)

    def test_public_answers_pass_and_are_pinned(self):
        result = check_resolved_addresses(HOST, self.PUBLIC)
        self.assertEqual(result, tuple(ipaddress.ip_address(a) for a in self.PUBLIC))
        self.assertEqual(check_resolved_addresses(HOST, [ipaddress.ip_address("1.1.1.1")]),
                         (ipaddress.ip_address("1.1.1.1"),))

    def test_private_and_special_addresses_are_refused(self):
        for address in ("127.0.0.1", "127.255.255.254", "10.0.0.1", "172.16.0.1",
                        "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
                        "198.18.0.1", "192.0.2.1", "224.0.0.1", "255.255.255.255",
                        "240.0.0.1", "::", "::1", "fe80::1", "fc00::1", "fd00:ec2::254",
                        "ff02::1", "2001:db8::1", "fec0::1"):
            with self.subTest(address=address):
                self.refuse([address])

    def test_ipv6_wrappers_of_ipv4_are_refused(self):
        # IPv4-compatible, IPv4-mapped, IPv4-translated, NAT64 (Python 3.12.3
        # reports 64:ff9b::7f00:1 as global), 6to4 and Teredo all carry an IPv4
        # target inside an IPv6 address.
        for address in ("::127.0.0.1", "::169.254.169.254", "::10.0.0.1",
                        "::ffff:127.0.0.1", "::ffff:1.1.1.1",
                        "::ffff:0:127.0.0.1", "::ffff:0:169.254.169.254",
                        "64:ff9b::7f00:1", "64:ff9b::a9fe:a9fe", "64:ff9b:1::1",
                        "2002:7f00:1::1", "2001:0:4136:e378:8000:63bf:3fff:fdd2"):
            with self.subTest(address=address):
                self.refuse([address])

    def test_reserved_non_global_unicast_ipv6_is_refused(self):
        for address in ("1000::1", "5f00::1", "8000::1"):
            with self.subTest(address=address):
                self.refuse([address])

    def test_one_private_answer_refuses_the_whole_host(self):
        self.refuse(["1.1.1.1", "127.0.0.1"])
        self.refuse(["2606:4700:4700::1111", "::1"])

    def test_malformed_answers_are_refused(self):
        for addresses in ([], "1.1.1.1", b"1.1.1.1", None, ["fe80::1%eth0"], ["1.1.1"],
                          ["01.1.1.1"], ["1.1.1.1 "], [16843009], ["1.1.1.1"] * 33,
                          ["１.1.1.1"]):
            with self.subTest(addresses=addresses):
                self.refuse(addresses, "addresses_invalid")

    def test_host_must_be_canonical(self):
        with self.assertRaises(UnsafeDestinationError) as ctx:
            check_resolved_addresses("127.0.0.1", self.PUBLIC)
        self.assertEqual(ctx.exception.code, "host_not_canonical")


class TypeTests(unittest.TestCase):
    def test_checked_url_is_frozen(self):
        checked = check_url(f"https://{HOST}/v1/models", ALLOW)
        self.assertIsInstance(checked, CheckedURL)
        with self.assertRaises(AttributeError):
            checked.host = "evil.example.invalid"


if __name__ == "__main__":
    unittest.main()
