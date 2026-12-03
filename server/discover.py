"""Recherche des amplis Denon / Marantz du réseau local par SSDP (UPnP), sans dépendance."""
import re
import socket
import time
import urllib.request
from urllib.parse import urlsplit

SSDP_ADDR = ("239.255.255.250", 1900)
TARGETS = ["urn:schemas-upnp-org:device:MediaRenderer:1", "upnp:rootdevice"]


def _tag(xml, name):
    m = re.search(rf"<{name}>([^<]*)</{name}>", xml)
    return m.group(1).strip() if m else ""


def discover(timeout=3.0):
    """Renvoie [{host, name, model, manufacturer}] des appareils Denon ou Marantz qui répondent."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    sock.settimeout(0.3)
    for st in TARGETS:
        msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
               f"MX: 2\r\nST: {st}\r\n\r\n").encode()
        sock.sendto(msg, SSDP_ADDR)
    locations = {}
    end = time.time() + timeout
    while time.time() < end:
        try:
            data, (ip, _) = sock.recvfrom(4096)
        except socket.timeout:
            continue
        m = re.search(rb"(?im)^location:\s*(\S+)", data)
        if m:
            locations.setdefault(ip, set()).add(m.group(1).decode(errors="replace"))
    sock.close()
    found = {}
    for ip, urls in locations.items():
        for url in sorted(urls):
            if urlsplit(url).hostname != ip:
                continue
            try:
                xml = urllib.request.urlopen(url, timeout=2).read(65536).decode("utf-8", "replace")
            except OSError:
                continue
            maker = _tag(xml, "manufacturer")
            if re.search(r"denon|marantz", maker, re.I):
                found[ip] = {"host": ip, "name": _tag(xml, "friendlyName"),
                             "model": _tag(xml, "modelName"), "manufacturer": maker}
                break
    return sorted(found.values(), key=lambda d: d["host"])


if __name__ == "__main__":
    for d in discover():
        print(d)
