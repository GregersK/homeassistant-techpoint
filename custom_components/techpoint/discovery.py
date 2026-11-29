"""Find TechPoint controllers on the LAN with the vendor's UDP broadcast search.

The TechSolutions tool broadcasts an "InitialBroadcast" message to UDP port 7020
and every controller answers with an "InitialBroadcastResponse" to port 7020.
Packets are a 7-byte little-endian header (marker, CRC-16/ARC of the content,
content length) followed by UTF-8 XML with a BOM.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

_LOGGER = logging.getLogger(__name__)

DISCOVERY_PORT = 7020
DISCOVERY_TIMEOUT = 6.0

_MARKER_PLAIN = 0x5F
_HEADER = struct.Struct("<BHI")  # marker, CRC-16/ARC of content, content length
_BOM = b"\xef\xbb\xbf"
_MAX_CONTENT = 64 * 1024

# The request must carry an RSA public key, which the controller uses to wrap a
# session key for the vendor tool's later encrypted traffic. Discovery only reads
# the plaintext fields of the reply, so a fixed key whose private half was
# discarded is enough.
_PUBLIC_KEY_PEM = (
    "-----BEGIN PUBLIC KEY-----\r\n"
    "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAtSEd9s2QbOroFscJ+NBw\r\n"
    "hDOZqJA4Mv40dhH2uoZGaRjP8BHrtyBlRgDQIjt93oiueOLe81WeGWMWMbz2uyCP\r\n"
    "vXiI2TDInJve8d06/K+ZCh7xoC9I7kP76iyANYF6dHx7p0NzbTbIuF7//1WvIFRI\r\n"
    "2YZvFmd23xs0TMSoPRP4UEVWgjoJ1Nzeqnc/wXe9flm7caGka7IJpavdTdj0cABV\r\n"
    "P0+HIPPFbXWoNaLaYXX22x3HAv2PWoWH1NB31Jo4he6R/ho3ZJ9HEwA2XR5jIHE+\r\n"
    "MPfh3rdN9hRoqH113hvI0iE9dgD+e9v+TKNPxO7qXlZH7jNvBml+HvsVaY2iQjTS\r\n"
    "CwIDAQAB\r\n"
    "-----END PUBLIC KEY-----\r\n"
)


@dataclass(frozen=True)
class DiscoveredController:
    """A controller that answered the broadcast search."""

    host: str
    mac: Optional[str] = None
    name: Optional[str] = None
    product: Optional[str] = None
    vendor: Optional[str] = None
    version: Optional[str] = None
    # Every attribute of the reply (minus the wrapped session key), for diagnostics.
    attributes: dict = field(default_factory=dict, compare=False, repr=False)


def crc16_arc(data: bytes) -> int:
    """CRC-16/ARC (reflected poly 0x8005, init 0, no final xor)."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _frame(content: bytes) -> bytes:
    return _HEADER.pack(_MARKER_PLAIN, crc16_arc(content), len(content)) + content


def build_request() -> bytes:
    """Return the InitialBroadcast search packet."""
    key = _PUBLIC_KEY_PEM.replace("\r", "&#xD;").replace("\n", "&#xA;")
    xml = (
        '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\r\n'
        f'<message type="InitialBroadcast" id="1" publicKey="{key}" />'
    )
    return _frame(_BOM + xml.encode("utf-8"))


def normalize_mac(mac: Optional[str]) -> Optional[str]:
    if not mac:
        return None
    digits = "".join(c for c in mac.lower() if c in "0123456789abcdef")
    if len(digits) != 12:
        return None
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def parse_response(packet: bytes, sender_ip: str) -> Optional[DiscoveredController]:
    """Parse an InitialBroadcastResponse; return None for anything else."""
    if len(packet) < _HEADER.size:
        return None
    marker, crc, length = _HEADER.unpack_from(packet)
    if marker != _MARKER_PLAIN or length > _MAX_CONTENT:
        return None
    content = packet[_HEADER.size : _HEADER.size + length]
    if len(content) != length:
        return None
    if crc16_arc(content) != crc:
        # The packet format was reconstructed from the vendor tool, not a spec;
        # don't drop an otherwise valid reply over it, just note it.
        _LOGGER.debug("TechPoint discovery: CRC mismatch in reply from %s", sender_ip)
    if content.startswith(_BOM):
        content = content[len(_BOM) :]
    # Replies come from any host on the LAN: refuse DTDs (entity expansion).
    if b"<!DOCTYPE" in content or b"<!ENTITY" in content:
        return None
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return None
    if root.tag != "message" or root.get("type") != "InitialBroadcastResponse":
        return None
    ipv4 = root.find("ipv4")
    attributes = {k: v for k, v in root.attrib.items() if k != "encryptionKey"}
    if ipv4 is not None:
        attributes.update({f"ipv4.{k}": v for k, v in ipv4.attrib.items()})
    return DiscoveredController(
        # The address it answered from is the one HA can reach it on.
        host=sender_ip,
        mac=normalize_mac(ipv4.get("mac") if ipv4 is not None else None),
        name=root.get("name") or None,
        product=root.get("product") or None,
        vendor=root.get("vendor") or None,
        version=root.get("version") or None,
        attributes=attributes,
    )


def system_members(techpoints: Iterable[dict[str, Any]]) -> set[str]:
    """IP addresses and MACs of every controller in a system, from GET /techpoints.

    In a multi-TechPoint system only the master is normally added; its slaves
    answer the search too and must not be offered again.
    """
    members: set[str] = set()
    for tp in techpoints:
        if ip := str(tp.get("ipAddress") or "").strip():
            members.add(ip)
        if mac := normalize_mac(tp.get("macAddress")):
            members.add(mac)
    return members


class _SearchProtocol(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.found: dict[str, DiscoveredController] = {}

    def datagram_received(self, data: bytes, addr) -> None:
        controller = parse_response(data, addr[0])
        if controller is not None:
            self.found.setdefault(controller.host, controller)


async def async_search(
    targets: Iterable[str],
    *,
    listen_port: int = DISCOVERY_PORT,
    target_port: int = DISCOVERY_PORT,
    timeout: float = DISCOVERY_TIMEOUT,
) -> list[DiscoveredController]:
    """Broadcast the search to each target address and collect replies.

    Controllers answer to port 7020 rather than to the request's source port, so
    the request is sent from a socket bound to that port.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", listen_port))
        sock.setblocking(False)
    except OSError:
        sock.close()
        raise
    loop = asyncio.get_running_loop()
    transport, protocol = await loop.create_datagram_endpoint(_SearchProtocol, sock=sock)
    try:
        request = build_request()
        for target in targets:
            try:
                transport.sendto(request, (target, target_port))
            except OSError as err:
                _LOGGER.debug("TechPoint discovery: cannot send to %s: %s", target, err)
        await asyncio.sleep(timeout)
    finally:
        transport.close()
    return sorted(protocol.found.values(), key=lambda c: ipaddress.ip_address(c.host))


_LOCK_KEY = "techpoint_discovery_lock"


async def async_discover_controllers(hass) -> list[DiscoveredController]:
    """Search every enabled IPv4 network Home Assistant is on; one search at a time."""
    from homeassistant.components import network

    lock = hass.data.setdefault(_LOCK_KEY, asyncio.Lock())
    async with lock:
        targets = [str(addr) for addr in await network.async_get_ipv4_broadcast_addresses(hass)]
        try:
            return await async_search(targets)
        except OSError as err:
            _LOGGER.debug("TechPoint discovery: cannot listen on UDP %s: %s", DISCOVERY_PORT, err)
            return []


if __name__ == "__main__":
    # Manual check from any machine on the controllers' LAN (close the vendor tool
    # first, it uses the same port):  python3 discovery.py
    found = asyncio.run(async_search(["255.255.255.255"]))
    for controller in found:
        print(controller)
        for key, value in controller.attributes.items():
            print(f"    {key} = {value}")
    print(f"{len(found)} controller(s) found")
