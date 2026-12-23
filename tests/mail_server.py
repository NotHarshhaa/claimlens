"""A small real SMTP server for the tests: it speaks the protocol over a socket and can misbehave on request."""
import base64
import email
import socketserver
import ssl
import threading
from email import policy


class MailServer:
    """`fail` picks what goes wrong: rcpt550, rcpt451, sender550, data554, greeting, or drop (takes the email, then hangs up)."""

    def __init__(self, tls: ssl.SSLContext | None = None, login: tuple[str, str] | None = None):
        self.tls, self.login = tls, login
        self.fail: str | None = None
        self.inbox: list = []       # every email it accepted, parsed
        self.recipients: list = []  # who each one was really delivered to
        self.connections = 0
        server = self

        class Handler(socketserver.StreamRequestHandler):
            def say(self, line: str) -> None:
                self.wfile.write(line.encode() + b"\r\n")

            def handle(self):
                server.connections += 1
                if server.fail == "greeting":
                    return
                self.say("220 test ready")
                to, secure, signed_in = [], False, False
                while line := self.rfile.readline():
                    word = line.split(b" ")[0].strip().upper().decode()
                    if word == "EHLO":
                        self.say("250-test")
                        if server.tls and not secure:
                            self.say("250-STARTTLS")
                        if server.login and (secure or not server.tls):
                            self.say("250-AUTH PLAIN")
                        self.say("250 8BITMIME")
                    elif word == "STARTTLS" and server.tls:
                        self.say("220 go ahead")
                        try:
                            self.connection = server.tls.wrap_socket(self.connection, server_side=True)
                        except (ssl.SSLError, OSError):
                            return
                        self.rfile, self.wfile, secure = self.connection.makefile("rb"), self.connection.makefile("wb", 0), True
                    elif word == "AUTH":
                        got = base64.b64decode(line.split()[2]).decode().split("\0")[1:]
                        signed_in = tuple(got) == server.login
                        self.say("235 ok" if signed_in else "535 bad user name or password")
                    elif word == "MAIL":
                        self.say("530 sign in first" if server.login and not signed_in else "550 not your address" if server.fail == "sender550" else "250 ok")
                    elif word == "RCPT":
                        if server.fail in ("rcpt550", "rcpt451"):
                            self.say("550 no such user" if server.fail == "rcpt550" else "451 try later")
                            continue
                        to.append(line.decode().split("<")[1].split(">")[0])
                        self.say("250 ok")
                    elif word == "DATA":
                        self.say("354 send it")
                        lines = []
                        while (part := self.rfile.readline()) not in (b".\r\n", b""):
                            lines.append(part[1:] if part.startswith(b"..") else part)
                        if server.fail == "data554":
                            self.say("554 looks like spam")
                            continue
                        server.inbox.append(email.message_from_bytes(b"".join(lines), policy=policy.default))
                        server.recipients.append(to)
                        if server.fail == "drop":
                            return
                        self.say("250 queued")
                    elif word == "QUIT":
                        self.say("221 bye")
                        return
                    else:
                        self.say("250 ok" if word in ("HELO", "RSET", "NOOP") else "502 unknown")

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = daemon_threads = True

            def handle_error(self, *_):  # a client that hangs up is part of the tests
                pass

        self._server = Server(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
