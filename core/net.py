import ipaddress
import socket
from urllib.parse import urlparse

from core.errors import AppError

ALLOWED_SCHEMES = ("http", "https")


def is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global


def require_public_url(url: str) -> str:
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
