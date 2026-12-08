#!/usr/bin/env python3
"""IVAR GAMING device companion for Windows, macOS and Linux.

The Ed25519 private key is stored by the operating system credential vault through
Python keyring. The HTTP API binds to loopback only and allows configured HTTPS
origins. It never exposes the private key.
"""
import base64
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import keyring
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

SERVICE = "IVAR-GAMING-DEVICE-v1"
USERNAME = "device-ed25519-private"
HOST = "127.0.0.1"
PORT = 38471
MAX_BODY = 8192


def b64e(value):
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def b64d(value):
    value = str(value or "")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def private_key():
    backend = keyring.get_keyring()
    if getattr(backend, "priority", 0) <= 0:
        raise RuntimeError("No secure OS credential vault is available. Install/configure Windows Credential Manager, macOS Keychain, or Linux Secret Service.")
    stored = keyring.get_password(SERVICE, USERNAME)
    if stored:
        raw = b64d(stored)
        if len(raw) != 32:
            raise RuntimeError("Stored device key is invalid; do not delete it without issuing a replacement license.")
        return Ed25519PrivateKey.from_private_bytes(raw)
    key = Ed25519PrivateKey.generate()
    raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    keyring.set_password(SERVICE, USERNAME, b64e(raw))
    return key


def public_key_bytes(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


class Handler(BaseHTTPRequestHandler):
    server_version = "IVARDeviceHelper/1"

    def _origin(self):
        origin = self.headers.get("Origin", "")
        allowed = {x.strip().rstrip("/") for x in os.environ.get("IVAR_DEVICE_ALLOWED_ORIGINS", "").split(",") if x.strip()}
        if not origin or origin not in allowed:
            self.send_error(403, "Origin is not allow-listed")
            return None
        host = self.headers.get("Host", "")
        if host not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            self.send_error(403, "Invalid local host")
            return None
        return origin

    def _headers(self, origin):
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")

    def _json(self, status, data, origin):
        raw = json.dumps(data, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._headers(origin)
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):
        origin = self._origin()
        if origin is None:
            return
        self.send_response(204)
        self._headers(origin)
        self.end_headers()

    def do_GET(self):
        origin = self._origin()
        if origin is None:
            return
        if self.path == "/v1/identity":
            try:
                key = private_key()
                return self._json(200, {"ok": True, "algorithm": "Ed25519", "public_key": b64e(public_key_bytes(key))}, origin)
            except Exception as exc:
                return self._json(503, {"ok": False, "error": str(exc)}, origin)
        if self.path == "/v1/health":
            return self._json(200, {"ok": True, "service": "IVAR Device Helper"}, origin)
        return self._json(404, {"error": "Not found"}, origin)

    def do_POST(self):
        origin = self._origin()
        if origin is None:
            return
        if self.path != "/v1/sign":
            return self._json(404, {"error": "Not found"}, origin)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_BODY:
                return self._json(413, {"error": "Invalid request size"}, origin)
            data = json.loads(self.rfile.read(length))
            message = b64d(data.get("message"))
            if not message or len(message) > 4096:
                return self._json(400, {"error": "Invalid signing message"}, origin)
            signature = private_key().sign(message)
            return self._json(200, {"ok": True, "signature": b64e(signature)}, origin)
        except Exception as exc:
            return self._json(400, {"ok": False, "error": str(exc)}, origin)

    def log_message(self, fmt, *args):
        print("[IVAR Device Helper] " + (fmt % args), flush=True)


def main():
    try:
        private_key()  # fail early if the OS secure vault is unavailable
    except Exception as exc:
        print("Cannot start IVAR Device Helper: " + str(exc), file=sys.stderr)
        raise SystemExit(2)
    allowed = os.environ.get("IVAR_DEVICE_ALLOWED_ORIGINS", "").strip()
    if not allowed:
        print("Set IVAR_DEVICE_ALLOWED_ORIGINS to the exact HTTPS origin of your IVAR server.", file=sys.stderr)
        raise SystemExit(2)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"IVAR Device Helper listening on http://{HOST}:{PORT}", flush=True)
    print("Allowed origins: " + allowed, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
