"""Validate the additional input mode and real authenticated Redis integration."""

import copy
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

from fastapi.testclient import TestClient
import pytest

import app as service
from feature_store import InvalidFeatures, MissingCustomer, StoreUnavailable, connect

ROOT = Path(__file__).resolve().parent
FEATURE_REQUEST = json.loads((ROOT / "examples" / "feature-request.json").read_text())
ORDINARY_REQUEST = json.loads((ROOT / "examples" / "request.json").read_text())
FIXTURE = json.loads((ROOT / "examples" / "feature-rows.json").read_text())
INFER = "/v2/models/credit-scoring/infer"


def label(response):
    assert response.status_code == 200, response.text
    return {item["name"]: item["data"] for item in response.json()["outputs"]}["label"]


def seed(state):
    subprocess.run(
        [sys.executable, "seed_features.py", "--state", state, "--wait-seconds", "2"],
        cwd=ROOT, env=os.environ.copy(), check=True, timeout=10,
    )


@pytest.fixture
def redis_database(tmp_path, monkeypatch):
    binary = os.getenv("REDIS_SERVER_BINARY") or shutil.which("redis-server")
    if not binary:
        pytest.skip("redis-server is absent; real Redis is also tested by Docker CI")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    password = "temporary-test-only-password"
    monkeypatch.setenv("REDIS_HOST", "127.0.0.1")
    monkeypatch.setenv("REDIS_PORT", str(port))
    monkeypatch.setenv("REDIS_PASSWORD", password)
    with (tmp_path / "redis.log").open("w") as log:
        process = subprocess.Popen(
            [binary, "--bind", "127.0.0.1", "--port", str(port), "--save", "",
             "--appendonly", "no", "--requirepass", password],
            stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 10
            while True:
                try:
                    with connect() as client:
                        assert client.command("PING") == b"PONG"
                    break
                except StoreUnavailable:
                    assert process.poll() is None, "Redis exited before becoming ready"
                    assert time.monotonic() < deadline, "Redis did not become ready"
                    time.sleep(0.05)
            yield password
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def test_ordinary_inference_does_not_depend_on_database(monkeypatch):
    monkeypatch.setenv("REDIS_HOST", "")
    with TestClient(service.app) as client:
        assert client.post(INFER, json=ORDINARY_REQUEST).status_code == 200
        assert client.post(INFER, json=FEATURE_REQUEST).status_code == 503
        assert client.get("/v2/health/ready").status_code == 200


@pytest.mark.parametrize("case", [
    "rank", "zero", "huge", "mismatch", "datatype", "name", "integer", "empty-data",
    "empty-id", "space-id", "long-id", "nested", "bool-shape",
])
def test_invalid_customer_inputs_are_rejected(case):
    body = copy.deepcopy(FEATURE_REQUEST)
    tensor = body["inputs"][0]
    if case == "rank": tensor["shape"] = [1, 1]
    elif case == "zero": tensor["shape"] = [0]
    elif case == "huge": tensor["shape"] = [1025]
    elif case == "mismatch": tensor["shape"] = [2]
    elif case == "datatype": tensor["datatype"] = "FP32"
    elif case == "name": tensor["name"] = "unknown_id"
    elif case == "integer": tensor["data"] = [1001]
    elif case == "empty-data": tensor["data"] = []
    elif case == "empty-id": tensor["data"] = [""]
    elif case == "space-id": tensor["data"] = ["   "]
    elif case == "long-id": tensor["data"] = ["x" * 65]
    elif case == "nested": tensor["data"] = [["1001"]]
    elif case == "bool-shape": tensor["shape"] = [True]
    with TestClient(service.app) as client:
        assert client.post(INFER, json=body).status_code == 400
        assert client.post(INFER, json=ORDINARY_REQUEST).status_code == 200


@pytest.mark.parametrize("error,status", [
    (MissingCustomer, 404), (InvalidFeatures, 503), (StoreUnavailable, 503),
])
def test_database_errors_do_not_leak_details(monkeypatch, error, status):
    def fail(*args):
        raise error("private-database-detail")
    monkeypatch.setattr(service, "load_features", fail)
    with TestClient(service.app) as client:
        result = client.post(INFER, json=FEATURE_REQUEST)
        assert result.status_code == status
        assert "private-database-detail" not in result.text
        assert client.get("/v2/health/ready").status_code == 200


def test_database_values_must_fit_fp32(monkeypatch):
    monkeypatch.setattr(service, "load_features", lambda *args: [[1e100] * 8])
    with TestClient(service.app) as client:
        assert client.post(INFER, json=FEATURE_REQUEST).status_code == 503


def test_real_redis_mutation_changes_actual_onnx_prediction(redis_database):
    seed("before")
    with TestClient(service.app) as client:
        assert label(client.post(INFER, json=FEATURE_REQUEST)) == [1]
        batch = copy.deepcopy(FEATURE_REQUEST)
        batch["inputs"][0].update(shape=[2], data=["1001", "1001"])
        assert label(client.post(INFER, json=batch)) == [1, 1]
        seed("after")
        result = client.post(INFER, json=FEATURE_REQUEST)
        assert label(result) == [0]
        assert label(client.post("/v2/models/credit-scoring/versions/1/infer", json=FEATURE_REQUEST)) == [0]
        direct = copy.deepcopy(ORDINARY_REQUEST)
        direct["inputs"][0]["data"] = FIXTURE["after"]
        assert label(client.post(INFER, json=direct)) == [0]


def test_real_redis_authentication_missing_records_and_bad_values(redis_database, monkeypatch):
    seed("before")
    with TestClient(service.app) as client:
        unknown = copy.deepcopy(FEATURE_REQUEST)
        unknown["inputs"][0]["data"] = ["not-found"]
        assert client.post(INFER, json=unknown).status_code == 404
        monkeypatch.setenv("REDIS_PASSWORD", "wrong-password")
        result = client.post(INFER, json=FEATURE_REQUEST)
        assert result.status_code == 503 and "wrong-password" not in result.text
        monkeypatch.setenv("REDIS_PASSWORD", redis_database)
        assert label(client.post(INFER, json=FEATURE_REQUEST)) == [1]
        with connect() as database:
            database.command("HSET", "credit:1001", "cibil_score", "NaN")
        assert client.post(INFER, json=FEATURE_REQUEST).status_code == 503
        assert client.post(INFER, json=ORDINARY_REQUEST).status_code == 200
