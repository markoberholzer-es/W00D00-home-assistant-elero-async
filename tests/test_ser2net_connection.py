"""Tests for raw TCP Ser2Net endpoint parsing."""

from __future__ import annotations

import pytest

from custom_components.elero.connection.ser2net_connection import Ser2NetConnection


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("tcp://example.local:20109", ("example.local", 20109)),
        ("example.local:20109", ("example.local", 20109)),
        (" 192.168.1.12:1234 ", ("192.168.1.12", 1234)),
        ("tcp://[2001:db8::1]:20109", ("2001:db8::1", 20109)),
        ("[2001:db8::1]:20109", ("2001:db8::1", 20109)),
    ],
)
def test_parse_supported_addresses(address: str, expected: tuple[str, int]) -> None:
    assert Ser2NetConnection.parse_address(address) == expected
    assert Ser2NetConnection.is_valid_url(address)


@pytest.mark.parametrize(
    "address",
    [
        "",
        "/dev/ttyUSB0",
        "example.local",
        "tcp://example.local",
        "tcp://example.local:0",
        "tcp://example.local:65536",
        "tcp://user@example.local:20109",
        "tcp://example.local:20109/path",
        "telnet://example.local:20109",
        "rfc2217://example.local:20109",
    ],
)
def test_reject_unsupported_addresses(address: str) -> None:
    assert not Ser2NetConnection.is_valid_url(address)
    with pytest.raises(ValueError):
        Ser2NetConnection.parse_address(address)


@pytest.mark.parametrize(
    ("address", "canonical"),
    [
        ("host.local:20109", "tcp://host.local:20109"),
        ("tcp://host.local:20109", "tcp://host.local:20109"),
        ("[2001:db8::1]:20109", "tcp://[2001:db8::1]:20109"),
    ],
)
def test_canonical_address(address: str, canonical: str) -> None:
    assert Ser2NetConnection.canonical_address(address) == canonical
