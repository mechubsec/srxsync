"""A throwaway NETCONF-over-SSH server on loopback that records the RPCs it gets.

It stands in for a device in unit tests: it answers every RPC with <ok/> (or an
empty configuration), so it shows what a transport sends, not what Junos does.
"""

from __future__ import annotations

import contextlib
import re
import socket
import threading

import paramiko
from lxml import etree

_END = b"]]>]]>"
_NS = "urn:ietf:params:xml:ns:netconf:base:1.0"
_HELLO = f"""<hello xmlns="{_NS}"><capabilities>
<capability>urn:ietf:params:netconf:base:1.0</capability>
<capability>urn:ietf:params:netconf:capability:candidate:1.0</capability>
<capability>urn:ietf:params:netconf:capability:confirmed-commit:1.0</capability>
<capability>http://xml.juniper.net/netconf/junos/1.0</capability>
</capabilities><session-id>1</session-id></hello>"""


class _Server(paramiko.ServerInterface):
    def __init__(self) -> None:
        self.subsystem = threading.Event()

    def get_allowed_auths(self, username: str) -> str:
        return "password"

    def check_auth_password(self, username: str, password: str) -> int:
        return paramiko.AUTH_SUCCESSFUL

    def check_channel_request(self, kind: str, chanid: int) -> int:
        return paramiko.OPEN_SUCCEEDED

    def check_channel_subsystem_request(self, channel: paramiko.Channel, name: str) -> bool:
        self.subsystem.set()
        return name == "netconf"


def _describe(rpc: etree._Element) -> str:
    """One line per RPC: element names and attributes, in document order."""
    parts = []
    for element in rpc.iter(etree.Element):
        if element is rpc:
            continue
        attrs = "".join(f" {k}={v}" for k, v in sorted(element.attrib.items()))
        text = (element.text or "").strip()
        name = etree.QName(element).localname
        parts.append(name + attrs + (f"={text}" if text else ""))
    return "/".join(parts)


class FakeNetconf:
    def __init__(self, *, fail: str | None = None, cluster: bool = False) -> None:
        """`fail` is a substring of an RPC line to answer with an rpc-error."""
        self.fail = fail
        self.cluster = cluster
        self.key = paramiko.ECDSAKey.generate()
        self.rpcs: list[str] = []
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def known_hosts_line(self, key: paramiko.PKey | None = None) -> str:
        key = key or self.key
        return f"[127.0.0.1]:{self.port} {key.get_name()} {key.get_base64()}\n"

    def close(self) -> None:
        self._listener.close()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._listener.accept()
            except OSError:
                return
            # A client that rejects our host key just drops the connection.
            with contextlib.suppress(paramiko.SSHException, EOFError, OSError):
                self._session(conn)

    def _session(self, conn: socket.socket) -> None:
        transport = paramiko.Transport(conn)
        transport.add_server_key(self.key)
        server = _Server()
        transport.start_server(server=server)
        channel = transport.accept(5)
        if channel is None or not server.subsystem.wait(5):
            transport.close()
            return
        channel.sendall(_HELLO.encode() + _END)
        buffer = b""
        while chunk := channel.recv(65536):
            buffer += chunk
            while _END in buffer:
                message, buffer = buffer.split(_END, 1)
                self._reply(channel, message.strip())
        transport.close()

    def _reply(self, channel: paramiko.Channel, message: bytes) -> None:
        root = etree.fromstring(re.sub(rb"^<\?xml[^>]*\?>", b"", message).strip())
        if etree.QName(root).localname == "hello":
            return
        self.rpcs.append(_describe(root))
        name = etree.QName(root[0]).localname
        body = "<ok/>"
        if self.fail and self.rpcs[-1].startswith(self.fail):
            body = (
                "<rpc-error><error-severity>error</error-severity>"
                "<error-message>SECRET-DEVICE-TEXT</error-message></rpc-error>"
            )
        elif name == "get-system-information" and self.cluster:
            body = (
                "<multi-routing-engine-results><multi-routing-engine-item/>"
                "</multi-routing-engine-results>"
            )
        elif name == "get-config":
            body = "<data><configuration><system><ntp/></system></configuration></data>"
        elif name == "get-configuration":
            body = "<configuration><system><ntp/></system></configuration>"
        reply = f'<rpc-reply xmlns="{_NS}" message-id="{root.get("message-id")}">{body}</rpc-reply>'
        channel.sendall(reply.encode() + _END)
        if name == "close-session":
            channel.close()
