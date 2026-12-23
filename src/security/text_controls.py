"""Text-only display of untrusted source strings (CP-13.02 draft).

Source text is never rendered as markup. This module gives one way to show it:
reject text with hidden control or invisible format characters, then HTML-escape it for supported
display contexts:

- HTML element text content (excluding raw-text elements such as ``<script>``,
  ``<style>``, ``<textarea>``, and ``<title>``);
- Quoted inert text attributes (such as ``title="..."`` or ``alt="..."``).

HTML escaping protects text content and quoted inert attributes only; it does
not make values safe for every attribute context. Callers must never place the
output in unquoted attributes, inline event-handler attributes (``onclick``,
``onerror``, etc.), ``style`` attributes, ``srcdoc``, or URL-bearing active
attributes (``href``, ``src``, ``action``, ``formaction``, etc.). Active
attributes require separate context-specific validation (for example,
``network_controls.check_url`` for HTTPS allowlisted links) or must reject
untrusted strings altogether.

This is not an HTML sanitizer and it keeps no "safe" subset of markup. A
consumer that needs rich text needs a separate reviewed renderer (consumer UI
work is out of scope in this repository). Errors use fixed text only.
"""
from __future__ import annotations

import html
import unicodedata

DEFAULT_MAX_CHARS = 10_000
SUPPORTED_HTML_CONTEXTS = ("html_text", "quoted_inert_attribute")

# Bidirectional overrides and isolates can make shown text differ from the
# stored text (Trojan Source, CVE-2021-42574).
_BIDI_CONTROLS = frozenset(
    "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
# Invisible format characters (category Cf) are refused except ZWNJ and ZWJ,
# which scripts and emoji sequences need.
_ALLOWED_FORMAT = frozenset("\u200c\u200d")


class UnsafeTextError(ValueError):
    """Source text is refused for display. ``code`` is fixed; no input is echoed."""

    def __init__(self, code: str):
        super().__init__("Text refused: " + code)
        self.code = code


def check_display_text(value, *, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Return ``value`` escaped for HTML text content or a quoted inert text attribute.

    Refuse non-text, empty or too-long text, NUL and other control characters
    except tab and newline, bidirectional controls, unassigned and private-use
    code points and lone surrogates. The source value is not changed in storage;
    only the returned display form is escaped with ``html.escape(..., quote=True)``.

    This protects ``SUPPORTED_HTML_CONTEXTS`` only. It does not make values
    safe for unquoted attributes, raw-text elements, ``style``/``srcdoc``,
    event-handler attributes, or URL-bearing active attributes such as
    ``href``/``src`` (which require separate validation such as
    ``network_controls.check_url``).
    """
    if type(max_chars) is not int or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    if type(value) is not str:
        raise UnsafeTextError("not_text")
    if not 0 < len(value) <= max_chars:
        raise UnsafeTextError("length")
    for char in value:
        if char in "\t\n":
            continue
        if char in _BIDI_CONTROLS:
            raise UnsafeTextError("bidi_control")
        category = unicodedata.category(char)
        if category in ("Cc", "Cs", "Co", "Cn") or (
                category == "Cf" and char not in _ALLOWED_FORMAT):
            raise UnsafeTextError("control_or_unassigned")
    return html.escape(value, quote=True)
