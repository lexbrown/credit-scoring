"""Small RESP2 adapter for AUTH, HGETALL and test-data HSET; standard library only."""

import math
import os
import socket
from contextlib import contextmanager


class StoreUnavailable(Exception):
    pass


class MissingCustomer(Exception):
    pass


class InvalidFeatures(Exception):
    pass


class RedisConnection:
    def __init__(self, connection):
        self.connection = connection
        self.reader = connection.makefile("rb")

    def close(self):
        self.reader.close()

    def _reply(self, depth=0):
        if depth > 3:
            raise StoreUnavailable("Invalid Redis reply")
        line = self.reader.readline(4096)
        if not line.endswith(b"\r\n"):
            raise StoreUnavailable("Incomplete Redis reply")
        kind, payload = line[:1], line[1:-2]
        if kind == b"+":
            return payload
        if kind == b"-":
            # Do not expose server/authentication details to an HTTP caller.
            raise StoreUnavailable("Redis command failed")
        if kind == b":":
            return int(payload)
        if kind == b"$":
            length = int(payload)
            if length == -1:
                return None
            if not 0 <= length <= 1_048_576:
                raise StoreUnavailable("Invalid Redis bulk length")
            data = self.reader.read(length + 2)
            if len(data) != length + 2 or not data.endswith(b"\r\n"):
                raise StoreUnavailable("Incomplete Redis bulk reply")
            return data[:-2]
        if kind == b"*":
            length = int(payload)
            if not 0 <= length <= 256:
                raise StoreUnavailable("Invalid Redis array length")
            return [self._reply(depth + 1) for _ in range(length)]
        raise StoreUnavailable("Unsupported Redis reply")

    def command(self, *arguments):
        encoded = [str(value).encode("utf-8") for value in arguments]
        request = b"*%d\r\n" % len(encoded)
        request += b"".join(b"$%d\r\n" % len(value) + value + b"\r\n" for value in encoded)
        self.connection.sendall(request)
        return self._reply()


@contextmanager
def connect():
    host = os.getenv("REDIS_HOST", "")
    password = os.getenv("REDIS_PASSWORD", "")
    if not host or not password:
        raise StoreUnavailable("Feature store is not configured")
    try:
        port = int(os.getenv("REDIS_PORT", "6379"))
        with socket.create_connection((host, port), timeout=2) as connection:
            client = RedisConnection(connection)
            try:
                client.command("AUTH", password)
                yield client
            finally:
                client.close()
    except (OSError, ValueError, UnicodeError) as exc:
        raise StoreUnavailable("Feature store is unavailable") from exc


def load_features(customer_ids, feature_order):
    rows = []
    with connect() as client:
        for customer_id in customer_ids:
            raw = client.command("HGETALL", "credit:" + customer_id)
            if raw == []:
                raise MissingCustomer(customer_id)
            if not isinstance(raw, list) or len(raw) % 2:
                raise InvalidFeatures("Invalid customer record")
            try:
                fields = dict(zip(raw[::2], raw[1::2]))
                row = [float(fields[name.encode("utf-8")]) for name in feature_order]
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise InvalidFeatures("Missing or invalid model features") from exc
            if not all(math.isfinite(value) for value in row):
                raise InvalidFeatures("Non-finite model features")
            rows.append(row)
    return rows
