"""Exercise the actual HTTP protocol without contacting a site or the operator's proxy."""

import socket
import ssl

import httpcore
import pytest

from grammosaic.assistant.tools.handlers import public_text
from grammosaic.assistant.tools.types import ToolFailure

PROXY = "GRAMMOSAIC_CODEX_PROXY_URL"
RETRY = "GRAMMOSAIC_WEB_TLS_RETRY"
SITE = "https://paper.example/full?q=1"
IP = "93.184.216.34"
TUNNEL = b"HTTP/1.1 200 Connection Established\r\n\r\n"
PAGE = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 11\r\n\r\n<p>Text</p>"


class Wire(httpcore.AsyncMockStream):
    def __init__(self, *responses):
        super().__init__(list(responses))
        self.sent = bytearray()
        self.names = []
        self.closed = False

    async def write(self, buffer, timeout=None):
        self.sent.extend(buffer)

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        assert ssl_context.check_hostname
        assert ssl_context.verify_mode == ssl.CERT_REQUIRED
        self.names.append(server_hostname)
        return self

    async def aclose(self):
        self.closed = True
        await super().aclose()


@pytest.fixture
def network(monkeypatch):
    monkeypatch.setenv(RETRY, "direct")
    monkeypatch.setenv(PROXY, "http://reader:secret@127.0.0.1:7890")
    monkeypatch.setenv("HTTPS_PROXY", "http://unrelated.example:7777")
    monkeypatch.setenv("NO_PROXY", "*")

    def arrange(addresses, *streams):
        calls = []
        results = iter(addresses)
        replies = iter(streams)

        def lookup(host, port, **kwargs):
            return [(None, None, None, None, (ip, port)) for ip in next(results)]

        async def connect(self, host, port, **kwargs):
            calls.append((host, port))
            return next(replies)

        monkeypatch.setattr(socket, "getaddrinfo", lookup)
        monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
        return calls

    return arrange


def test_project_proxy_pins_each_hop_and_isolates_host_tls_and_auth(network):
    first = Wire(
        TUNNEL,
        (
            b"HTTP/1.1 302 Found\r\nLocation: https://other.example/article\r\n"
            b"Set-Cookie: first=private\r\nContent-Length: 0\r\n\r\n"
        ),
    )
    second = Wire(TUNNEL, PAGE)
    calls = network([[IP], [IP]], first, second)
    page = public_text.acquire(SITE)["value"]
    assert page["url"] == SITE and page["final_url"] == "https://other.example/article"
    assert page["passages"] == ["Text\n"]
    assert calls == [("127.0.0.1", 7890)] * 2
    for stream, name in ((first, "paper.example"), (second, "other.example")):
        connect, request = stream.sent.split(b"\r\n\r\n", 1)
        assert connect.startswith(b"CONNECT 93.184.216.34:443 HTTP/1.1\r\n")
        assert b"Host: 93.184.216.34:443" in connect
        assert b"Proxy-Authorization: Basic " in connect
        assert name.encode() not in connect
        assert b"Host: " + name.encode() in request
        assert b"authorization" not in request.lower() and b"cookie:" not in request.lower()
        assert stream.names == [name] and stream.closed
    assert b"GET /full?q=1 HTTP/1.1" in first.sent


def test_visual_pdf_reopen_checks_authorization_before_transfer_at_redirect_and_on_return(network):
    import hashlib

    payload = b"%PDF-placeholder"
    saved = {"tool": "web.fetch", "status": "ok", "data": {"value": {
        "format": "pdf", "url": SITE, "sha256": hashlib.sha256(payload).hexdigest(),
    }}}
    for changes, grant, error in [
        ({"status": "error"}, True, "invalid_reference"),
        ({"tool": "literature.web"}, True, "invalid_reference"),
        ({"data": {"value": {"url": SITE, "format": "pdf"}}}, True, "invalid_reference"),
        ({}, False, "invalid_authorization"),
    ]:
        calls = network([])
        with pytest.raises(ToolFailure) as failure:
            public_text.saved_pdf_bytes({**saved, **changes}, allowed=lambda grant=grant: grant)
        assert failure.value.code == error and not calls

    for data in (
        b"HTTP/1.1 302 Found\r\nLocation: https://other.example/a\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(payload) + payload,
    ):
        wire = Wire(TUNNEL, data)
        calls = network([[IP]], wire)
        with pytest.raises(ToolFailure) as failure:
            public_text.saved_pdf_bytes(saved, allowed=lambda calls=calls: not calls)
        assert failure.value.code == "invalid_authorization"
        assert calls == [("127.0.0.1", 7890)] and wire.closed


class BrokenTLS(Wire):
    def __init__(self, error):
        super().__init__(TUNNEL)
        self.error = error

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.names.append(server_hostname)
        try:
            try:
                raise self.error
            except ssl.SSLEOFError:
                # AnyIO translates this to an end-of-stream signal from None.
                raise EOFError from None
        except (OSError, EOFError) as error:
            raise httpcore.ConnectError("TLS failed") from error


@pytest.mark.parametrize("error", [ssl.SSLEOFError(), ConnectionResetError()])
def test_interrupted_site_handshake_reuses_ip_sni_and_checks_next_redirect(network, error):
    broken = BrokenTLS(error)
    direct = Wire(
        b"HTTP/1.1 302 Found\r\nLocation: https://other.example/page\r\nContent-Length: 0\r\n\r\n"
    )
    last = Wire(TUNNEL, PAGE)
    calls = network([[IP], [IP]], broken, direct, last)
    assert public_text.acquire(SITE)["value"]["passages"] == ["Text\n"]
    assert calls == [("127.0.0.1", 7890), (IP, 443), ("127.0.0.1", 7890)]
    assert all(s.closed for s in (broken, direct, last))
    assert broken.names == direct.names == ["paper.example"]
    assert last.names == ["other.example"]
    assert b"GET " not in broken.sent
    assert direct.sent.startswith(b"GET /full?q=1 HTTP/1.1")
    assert b"Host: paper.example" in direct.sent
    assert b"authorization" not in direct.sent.lower()


@pytest.mark.parametrize("policy", [None, "false", "*"])
def test_retry_requires_explicit_operator_policy(network, monkeypatch, policy):
    if policy is None:
        monkeypatch.delenv(RETRY)
    else:
        monkeypatch.setenv(RETRY, policy)
    wire = BrokenTLS(ssl.SSLEOFError())
    calls = network([[IP]], wire)
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.download(SITE)
    assert exc.value.reason == "site_tls" and wire.closed
    assert calls == [("127.0.0.1", 7890)]


@pytest.mark.parametrize("error", [ssl.SSLCertVerificationError(), ssl.SSLError(), OSError()])
def test_other_handshake_failures_never_change_route(network, error):
    wire = BrokenTLS(error)
    calls = network([[IP]], wire)
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.download(SITE)
    kind = "site_certificate" if isinstance(error, ssl.SSLCertVerificationError) else "site_tls"
    assert exc.value.reason == kind and wire.closed
    assert calls == [("127.0.0.1", 7890)]


def test_direct_retry_stops_on_redirect_to_private_address(network):
    direct = Wire(b"HTTP/1.1 302 Found\r\nLocation: https://private.example/\r\n\r\n")
    calls = network([[IP], ["192.168.0.1"]], BrokenTLS(ssl.SSLEOFError()), direct)
    with pytest.raises(ToolFailure) as exc:
        public_text.download(SITE)
    assert exc.value.code == "invalid_input" and direct.closed
    assert calls == [("127.0.0.1", 7890), (IP, 443)]


def test_dataset_never_follows_http_downgrade_even_after_recovery(network):
    direct = Wire(b"HTTP/1.1 302 Found\r\nLocation: http://other.example/data.csv\r\n\r\n")
    calls = network([[IP]], BrokenTLS(ConnectionAbortedError()), direct)
    with pytest.raises(ToolFailure) as exc:
        public_text.download(SITE, require_https=True)
    assert exc.value.code == "invalid_input" and direct.closed
    assert calls == [("127.0.0.1", 7890), (IP, 443)]


def test_cancel_between_paths_prevents_the_direct_connection(network):
    import threading

    cancelled = threading.Event()

    class StoppedTunnel(BrokenTLS):
        async def aclose(self):
            cancelled.set()
            await super().aclose()

    tunnel = StoppedTunnel(ssl.SSLEOFError())
    calls = network([[IP]], tunnel)
    with pytest.raises(ToolFailure) as exc:
        public_text.download(SITE, cancelled=cancelled)
    assert exc.value.code == "cancelled" and tunnel.closed
    assert calls == [("127.0.0.1", 7890)]


def test_second_handshake_failure_never_retries_and_does_not_skip_certificate_checks(network):
    direct = BrokenTLS(ssl.SSLCertVerificationError())
    calls = network([[IP]], BrokenTLS(ssl.SSLEOFError()), direct)
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.download(SITE)
    assert exc.value.reason == "site_certificate"
    assert calls == [("127.0.0.1", 7890), (IP, 443)]
    assert b"GET " not in direct.sent


def test_server_denial_after_get_does_not_change_route(network):
    wire = Wire(TUNNEL, b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
    calls = network([[IP]], wire)
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.download(SITE)
    assert exc.value.reason == "http_403" and wire.closed
    assert calls == [("127.0.0.1", 7890)]


def test_http_site_via_https_proxy_uses_pinned_ipv6(network, monkeypatch):
    monkeypatch.setenv(PROXY, "https://gateway.example")
    wire = Wire(TUNNEL, PAGE)
    calls = network([["2606:4700:4700::1111"]], wire)
    public_text.download("http://paper.example/")
    assert calls == [("gateway.example", 443)]
    assert wire.names == ["gateway.example"]
    assert wire.sent.startswith(b"CONNECT [2606:4700:4700::1111]:80 HTTP/1.1")
    assert b"GET / HTTP/1.1\r\nHost: paper.example" in wire.sent


@pytest.mark.parametrize(
    "unsafe",
    [
        "127.0.0.1",
        "10.1.2.3",
        "169.254.169.254",
        "::1",
        "fe80::1",
        "::ffff:127.0.0.1",
    ],
)
def test_mixed_public_and_private_dns_rejected_before_proxy(network, unsafe):
    calls = network([[IP, unsafe]])
    with pytest.raises(ToolFailure) as exc:
        public_text.download(SITE)
    assert exc.value.code == "invalid_input" and not calls


@pytest.mark.parametrize(
    "location",
    [
        "/moved",
        "http://127.0.0.1/",
        "https://private.example/",
        "http://paper.example:8000/",
        "http://paper.example:0/",
        "http://site.internal./",
        "http://user:pass@paper.example/",
    ],
)
def test_redirect_rechecks_dns_and_target_before_next_connect(network, location):
    redirect = f"HTTP/1.1 302 Found\r\nLocation: {location}\r\n\r\n".encode()
    wire = Wire(TUNNEL, redirect)
    calls = network([[IP], ["192.168.0.1"]], wire)
    with pytest.raises(ToolFailure) as exc:
        public_text.download(SITE)
    assert exc.value.code == "invalid_input"
    assert calls == [("127.0.0.1", 7890)] and wire.closed


def test_refused_proxy_never_falls_back_to_direct_or_returns_proxy_text(network):
    wire = Wire(b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n<p>private</p>")
    calls = network([[IP]], wire)
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.acquire(SITE)
    assert exc.value.reason == "proxy" and "secret" not in str(exc.value)
    assert calls == [("127.0.0.1", 7890)] and wire.closed
    assert b"GET " not in wire.sent


def test_bad_proxy_configuration_does_not_fall_back_or_expose_credentials(network, monkeypatch):
    monkeypatch.setenv(PROXY, "invalid://reader:secret@proxy.example")
    calls = network([[IP]])
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.acquire(SITE)
    assert exc.value.reason == "proxy"
    assert "secret" not in str(exc.value) and not calls


def test_tls_failure_closes_tunnel_before_request(network, monkeypatch):
    async def reject(*args, **kwargs):
        raise httpcore.ConnectError("certificate mismatch")

    monkeypatch.setattr(Wire, "start_tls", reject)
    wire = Wire(TUNNEL, PAGE)
    calls = network([[IP]], wire)
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.acquire(SITE)
    assert exc.value.reason == "site_tls"
    assert calls == [("127.0.0.1", 7890)] and wire.closed
    assert b"GET " not in wire.sent


def test_proxied_body_respects_actual_size_even_without_content_length(network, monkeypatch):
    monkeypatch.setattr(public_text, "_MAX_BYTES", 10)
    wire = Wire(TUNNEL, b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n", b"<p>Text</p>")
    network([[IP]], wire)
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.acquire(SITE)
    assert exc.value.reason == "transfer_limit" and wire.closed


def test_unset_project_proxy_stays_direct_despite_shell_proxy(network, monkeypatch):
    monkeypatch.delenv(PROXY)
    monkeypatch.delenv("NO_PROXY")
    wire = Wire(PAGE)
    calls = network([[IP]], wire)
    assert public_text.acquire(SITE)["value"]["passages"] == ["Text\n"]
    assert calls == [(IP, 443)] and wire.names == ["paper.example"]
    assert wire.sent.startswith(b"GET /full?q=1 HTTP/1.1")


def test_total_deadline_advances_by_received_bytes_not_claimed_length(network, monkeypatch):
    import asyncio

    class Deadline:
        def __init__(self):
            self.advances = []

        def when(self):
            return 100

        def expired(self):
            return False

        def reschedule(self, when):
            self.advances.append(when - 100)

    part = public_text._BYTES_PER_EXTRA_SECOND
    header = b"HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\nContent-Length: %d\r\n\r\n"
    stream = Wire(TUNNEL, header % (part * 3), b"x" * (part - 1), b"y", b"z" * (part * 2))
    network([[IP]], stream)
    deadline = Deadline()
    _, _, data = asyncio.run(public_text._transfer(SITE, None, deadline))
    assert len(data) == part * 3
    assert deadline.advances == [1, 3]
    assert stream.closed

    # A server can announce a large file and disconnect immediately.
    broken = Wire(TUNNEL, header % (part * 10), b"x")
    network([[IP]], broken)
    deadline = Deadline()
    with pytest.raises(httpcore.RemoteProtocolError):
        asyncio.run(public_text._transfer(SITE, None, deadline))
    assert deadline.advances == [] and broken.closed


@pytest.mark.parametrize("address", [
    "socks5://user:secret@proxy.example:1080",
    "http://proxy.example:0",
    "https://proxy.example:-1",
    "http://proxy.example:65536",
    "http://proxy.example:invalid",
    "http://:8080",
])
def test_invalid_project_proxy_is_rejected_before_connect(monkeypatch, address):
    import httpx

    from scripts.ops.serve_workspace import check_proxy

    monkeypatch.setenv(PROXY, address)
    monkeypatch.setattr(socket, "create_connection", lambda *_a, **_kw: pytest.fail("TCP"))
    with pytest.raises(httpx.ProxyError, match="^Invalid project proxy configuration$"):
        public_text.PublicProxyTransport(address)
    with pytest.raises(RuntimeError, match="^Invalid project proxy configuration$"):
        check_proxy()


@pytest.mark.parametrize(("address", "endpoint"), [
    ("http://proxy.example", ("proxy.example", 80)),
    ("https://user:secret@proxy.example", ("proxy.example", 443)),
    ("https://[::1]:8080", ("::1", 8080)),
])
def test_proxy_probe_uses_transport_endpoint(monkeypatch, address, endpoint):
    from unittest.mock import patch

    from scripts.ops.serve_workspace import check_proxy

    monkeypatch.setenv(PROXY, address)
    public_text.PublicProxyTransport(address)
    with patch.object(socket, "create_connection") as connect:
        assert check_proxy()
    connect.assert_called_once_with(endpoint, timeout=3)
