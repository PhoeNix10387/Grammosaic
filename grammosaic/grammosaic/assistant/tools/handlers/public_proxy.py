"""One CONNECT tunnel per validated public destination."""

import ssl
from base64 import b64encode
from contextlib import AsyncExitStack
from ipaddress import ip_address

import httpcore
import httpx

from grammosaic.assistant.retrieval_metrics import stage


def handshake_failure(error):
    """Classify the cause without inspecting vendor-specific messages."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, PublicSiteTLSFailure):
            break  # A previous attempt is not the cause of the new connection error.
        if isinstance(error, ssl.SSLCertVerificationError):
            return "certificate"
        if isinstance(error, (ssl.SSLEOFError, ConnectionResetError, ConnectionAbortedError)):
            return "interrupted"
        if isinstance(error, ssl.SSLError):
            return "tls"
        # AnyIO raises EndOfStream from None for SSLEOFError. The typed
        # SSL error is still available as its context.
        error = error.__cause__ or error.__context__
    return None


class PublicSiteTLSFailure(httpx.ConnectError):
    """The public site's TLS session could not be established inside the tunnel."""

    @property
    def interrupted(self):
        return handshake_failure(self.__cause__) == "interrupted"


def parse_project_proxy(address):
    """Use the same HTTP(S) endpoint for the TCP probe and CONNECT."""
    try:
        proxy = httpx.Proxy(address)
        url = proxy.url
        if url.scheme not in {"http", "https"} or not url.host:
            raise ValueError
        if url.port is not None and not 1 <= url.port <= 65535:
            raise ValueError
        return proxy
    except (ValueError, httpx.InvalidURL):
        raise httpx.ProxyError("Invalid project proxy configuration") from None


class PublicProxyTransport(httpx.AsyncBaseTransport):
    """Keep the pinned network address separate from the site's TLS identity.

    The standard HTTPX proxy transport would use the CONNECT host (an IP here)
    for certificate verification too. Tunnel both HTTP and HTTPS so that the
    proxy never has to resolve the site's Host header.
    """

    def __init__(self, address):
        self.proxy = parse_project_proxy(address)
        self.stack = AsyncExitStack()

    async def aclose(self):
        await self.stack.aclose()

    async def handle_async_request(self, request):
        url = request.url
        ip = ip_address(url.host)
        port = 443 if url.scheme == "https" else 80
        target = (f"[{ip}]:{port}" if ip.version == 6 else f"{ip}:{port}").encode("ascii")
        proxy = self.proxy.url
        connect = httpcore.URL(
            scheme=proxy.raw_scheme, host=proxy.raw_host, port=proxy.port, target=target
        )
        headers = [(b"Host", target)]
        if self.proxy.raw_auth is not None:
            encoded = b64encode(b":".join(self.proxy.raw_auth))
            headers.append((b"Proxy-Authorization", b"Basic " + encoded))
        timeouts = request.extensions["timeout"]
        tls = httpx.create_ssl_context(trust_env=False)
        hop = await self.stack.enter_async_context(
            httpcore.AsyncHTTPConnection(connect.origin, ssl_context=tls)
        )
        with stage("web_proxy_connect"):
            tunnel = await self.stack.enter_async_context(
                hop.stream("CONNECT", connect, headers=headers, extensions={"timeout": timeouts})
            )
        if not 200 <= tunnel.status < 300:
            raise httpx.ProxyError(f"Proxy refused CONNECT ({tunnel.status})")

        stream = tunnel.extensions["network_stream"]
        if url.scheme == "https":
            with stage("web_tls"):
                try:
                    stream = await stream.start_tls(
                        tls, server_hostname=request.extensions["sni_hostname"],
                        timeout=timeouts["connect"]
                    )
                except (httpcore.ConnectError, httpx.ConnectError) as error:
                    raise PublicSiteTLSFailure("Site TLS failed") from error
        destination = httpcore.URL(scheme=url.raw_scheme, host=url.raw_host, target=url.raw_path)
        site = await self.stack.enter_async_context(
            httpcore.AsyncHTTP11Connection(destination.origin, stream)
        )
        response = await self.stack.enter_async_context(
            site.stream(
                "GET", destination, headers=request.headers.raw, extensions={"timeout": timeouts}
            )
        )
        return httpx.Response(
            response.status, headers=response.headers, content=response.aiter_stream()
        )
