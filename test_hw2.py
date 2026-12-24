"""HW2 behavior: ConfigMap environment and a model that arrives on a PVC."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from fastapi.testclient import TestClient

import app as service

ROOT = Path(__file__).resolve().parent
REQUEST = json.loads((ROOT / "examples" / "request.json").read_text())


def test_missing_model_is_live_but_not_ready_then_recovers(tmp_path, monkeypatch):
    model_path = tmp_path / "volume" / "credit_scoring.onnx"
    monkeypatch.setattr(service, "MODEL_PATH", model_path)
    with TestClient(service.app) as client:
        assert client.get("/v2/health/live").status_code == 200
        assert client.get("/v2/health/ready").status_code == 503
        assert client.get("/v2/models/credit-scoring/ready").status_code == 503
        assert client.get("/v2/models/credit-scoring").status_code == 200
        assert client.post("/v2/models/credit-scoring/infer", json=REQUEST).status_code == 503

        # Simulate the downloader publishing a complete file atomically.
        model_path.parent.mkdir()
        temporary = model_path.with_suffix(".tmp")
        shutil.copyfile(ROOT / "models" / "credit_scoring.onnx", temporary)
        temporary.replace(model_path)
        deadline = time.monotonic() + 5
        while client.get("/v2/health/ready").status_code != 200:
            assert time.monotonic() < deadline, "Model never became ready"
            time.sleep(0.05)
        assert client.post("/v2/models/credit-scoring/infer", json=REQUEST).status_code == 200


def test_invalid_model_never_becomes_ready(tmp_path, monkeypatch):
    model_path = tmp_path / "invalid.onnx"
    model_path.write_bytes(b"not an ONNX file")
    monkeypatch.setattr(service, "MODEL_PATH", model_path)
    with TestClient(service.app) as client:
        assert client.get("/v2/health/live").status_code == 200
        assert client.get("/v2/health/ready").status_code == 503


def test_environment_controls_model_name_and_path(tmp_path):
    model_path = tmp_path / "custom-name.onnx"
    shutil.copyfile(ROOT / "models" / "credit_scoring.onnx", model_path)
    environment = os.environ.copy()
    environment.update(MODEL_NAME="renamed-credit-model", MODEL_PATH=str(model_path), MODEL_VERSION="1")
    script = '''
import json
from fastapi.testclient import TestClient
from app import app
body = json.load(open("examples/request.json"))
with TestClient(app) as client:
    assert client.get("/v2/models/credit-scoring").status_code == 404
    metadata = client.get("/v2/models/renamed-credit-model").json()
    assert metadata["name"] == "renamed-credit-model"
    result = client.post("/v2/models/renamed-credit-model/infer", json=body)
    assert result.status_code == 200, result.text
    assert result.json()["model_name"] == "renamed-credit-model"
'''
    subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=environment, check=True, timeout=20)
