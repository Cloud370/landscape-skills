"""Forward selected localhost ports into a Docker benchmark container."""

from contextlib import ExitStack, contextmanager
from pathlib import Path
from select import select
import shutil
import socket
from socketserver import BaseRequestHandler, ThreadingTCPServer
import subprocess
import sys
from threading import Thread


def transfer(left, right):
    peers = {left: right, right: left}
    while peers:
        ready, _, _ = select(peers, [], [])
        for source in ready:
            target = peers[source]
            data = source.recv(65536)
            if data:
                target.sendall(data)
            else:
                del peers[source]
                target.shutdown(socket.SHUT_WR)


def bridge(family, address):
    class StreamBridge(BaseRequestHandler):
        def handle(self):
            with socket.socket(family, socket.SOCK_STREAM) as target:
                try:
                    target.connect(address)
                    transfer(self.request, target)
                except OSError:
                    pass

    return StreamBridge


@contextmanager
def serve(server):
    with server:
        server.daemon_threads = True
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()


def socket_path(port):
    return Path(__file__).with_name(f"loopback-{port}.sock")


@contextmanager
def forward_ports(runtime, ports):
    from socketserver import ThreadingUnixStreamServer

    script = runtime / "docker_loopback.py"
    shutil.copyfile(__file__, script)
    with ExitStack() as stack:
        for port in ports:
            path = runtime / socket_path(port).name
            stack.enter_context(serve(ThreadingUnixStreamServer(str(path), bridge(socket.AF_INET, ("127.0.0.1", port)))))
        yield ["python3", str(script), ",".join(map(str, ports))]


def main(ports, command):
    with ExitStack() as stack:
        for port in ports:
            handler = bridge(socket.AF_UNIX, str(socket_path(port)))
            stack.enter_context(serve(ThreadingTCPServer(("127.0.0.1", port), handler)))
        return subprocess.run(command).returncode


if __name__ == "__main__":
    sys.exit(main([int(port) for port in sys.argv[1].split(",")], sys.argv[2:]))
