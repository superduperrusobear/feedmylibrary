import ipaddress
import socket
from urllib.parse import urlparse, urlunparse

from core.errors import AppError

ALLOWED_SCHEMES = ("http", "https")
HOST_ALIASES = {
    "fxtwitter.com": "x.com",
    "www.fxtwitter.com": "x.com",
    "vxtwitter.com": "x.com",
    "www.vxtwitter.com": "x.com",
    "fixupx.com": "x.com",
    "www.fixupx.com": "x.com",
    "fixvx.com": "x.com",
    "www.fixvx.com": "x.com",
    "twittpr.com": "x.com",
    "ddinstagram.com": "www.instagram.com",
    "www.ddinstagram.com": "www.instagram.com",
}


def normalize_url(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower()
    replacement = HOST_ALIASES.get(host)
    if not replacement:
        return url
    netloc = f"{replacement}:{parsed.port}" if parsed.port else replacement
    return urlunparse(parsed._replace(netloc=netloc))


def is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global


def require_public_url(url: str) -> str:
    url = normalize_url(url)
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if parsed.scheme not in ALLOWED_SCHEMES or not host:
        raise AppError("unsupported link")
    try:
        if not is_public_ip(host):
            raise AppError("link host is not allowed")
        return url
    except ValueError:
        pass
    if host == "localhost" or "." not in host:
        raise AppError("link host is not allowed")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise AppError("could not resolve link host")
    if not infos:
        raise AppError("could not resolve link host")
    for _, _, _, _, sockaddr in infos:
        if not is_public_ip(sockaddr[0]):
            raise AppError("link host is not allowed")
    return url
