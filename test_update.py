"""Check real model-version behavior used by update/rollback validation."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parent


@pytest.mark.parametrize("version", ["1", "2"])
def test_configured_version_controls_metadata_and_inference(version):
    environment = os.environ.copy()
    environment.update(
        MODEL_NAME="credit-scoring", MODEL_VERSION=version,
        MODEL_PATH=str(ROOT / "models" / "credit_scoring.onnx"),
    )
    script = '''
import json
import os
from fastapi.testclient import TestClient
from app import app
version = os.environ["MODEL_VERSION"]
other = "2" if version == "1" else "1"
with open("examples/request.json", encoding="utf-8") as source:
    body = json.load(source)
base = "/v2/models/credit-scoring"
with TestClient(app) as client:
    metadata = client.get(base).json()
    assert metadata["versions"] == [version], metadata
    assert client.get(base + "/versions/" + version + "/ready").status_code == 200
    assert client.get(base + "/versions/" + other).status_code == 404
    result = client.post(base + "/infer", json=body)
    assert result.status_code == 200, result.text
    assert result.json()["model_version"] == version
    explicit = client.post(base + "/versions/" + version + "/infer", json=body)
    assert explicit.status_code == 200 and explicit.json() == result.json()
    assert client.post(base + "/versions/" + other + "/infer", json=body).status_code == 404
'''
    subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, env=environment,
        check=True, timeout=30,
    )
