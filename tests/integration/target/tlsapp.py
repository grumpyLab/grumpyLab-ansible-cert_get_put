#!/usr/bin/python3
"""A small TLS server for the tests. SIGHUP reloads the certificate; an unusable one ends the process.

It counts loads in /run/tlsapp/loads, and ignores a reload while /run/tlsapp/stuck exists.
"""

import os
import signal
import socket
import ssl

loads = 0


def load():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("/etc/tlsapp/fullchain.pem", "/etc/tlsapp/key.pem")
    global loads
    loads += 1
    with open("/run/tlsapp/loads", "a", encoding="utf-8") as handle:
        handle.write("load\n")
    return context


state = {"context": load()}


def reload(signum, frame):
    if not os.path.exists("/run/tlsapp/stuck"):
        state["context"] = load()


signal.signal(signal.SIGHUP, reload)
server = socket.create_server(("127.0.0.1", 8443))
with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
    notify.sendto(b"READY=1", os.environ["NOTIFY_SOCKET"].replace("@", "\0", 1))
while True:
    connection, peer = server.accept()
    try:
        with state["context"].wrap_socket(connection, server_side=True) as tls:
            tls.recv(1)
    except OSError:
        pass
