"""Constant-time credential comparisons for untrusted HTTP strings."""

import secrets


def credentials_equal(supplied: str, expected: str) -> bool:
    # compare_digest only accepts ASCII str values. HTTP headers are decoded as
    # Latin-1 and JSON can contain Unicode, so compare their UTF-8 bytes instead.
    try:
        return secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))
    except UnicodeEncodeError:
        return False  # Malformed JSON may contain an unpaired UTF-16 surrogate.
