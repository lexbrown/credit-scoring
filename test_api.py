"""Behavioral checks for the public OIP contract; no network required."""

import copy
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import MAX_BATCH, app

INFER = "/v2/models/credit-scoring/infer"
ROW = [2, 1, 0, 5000000, 10000000, 10, 750, 20000000]


def payload(rows=None, nested=False):
    rows = [ROW] if rows is None else rows
    return {"id": "test-id", "inputs": [{
        "name": "features", "datatype": "FP32", "shape": [len(rows), 8],
        "data": rows if nested else [v for row in rows for v in row],
    }]}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as instance:
        yield instance


@pytest.mark.parametrize("path", [
    "/v2", "/v2/health/live", "/v2/health/ready",
    "/v2/models/credit-scoring/ready", "/v2/models/credit-scoring/versions/1/ready",
    "/v2/models/credit-scoring", "/v2/models/credit-scoring/versions/1",
])
def test_discovery_and_health(client, path):
    assert client.get(path).status_code == 200
    metadata = client.get("/v2/models/credit-scoring").json()
    assert metadata["inputs"] == [{"name": "features", "datatype": "FP32", "shape": [-1, 8]}]


def test_flat_nested_batch_and_version_agree(client):
    rows = [ROW, [0, 0, 1, 2000000, 15000000, 20, 350, 1000000]]
    flat = client.post(INFER, json=payload(rows))
    nested = client.post(INFER, json=payload(rows, nested=True))
    version = client.post("/v2/models/credit-scoring/versions/1/infer", json=payload(rows))
    assert flat.status_code == nested.status_code == version.status_code == 200
    assert flat.json() == nested.json() == version.json()
    outputs = {x["name"]: x for x in flat.json()["outputs"]}
    p = np.array(outputs["probabilities"]["data"]).reshape(2, 2)
    assert flat.json()["id"] == "test-id"
    assert outputs["probabilities"]["shape"] == [2, 2]
    assert outputs["label"]["shape"] == [2, 1]
    assert ((p >= 0) & (p <= 1)).all()
    np.testing.assert_allclose(p.sum(axis=1), 1, atol=1e-7)
    for i, row in enumerate(rows):
        one = client.post(INFER, json=payload([row])).json()
        np.testing.assert_allclose(one["outputs"][0]["data"], p[i])
        assert one["outputs"][1]["data"] == [outputs["label"]["data"][i]]


@pytest.mark.parametrize("names", [["label"], ["probabilities"], ["label", "probabilities"], []])
def test_requested_outputs(client, names):
    body = payload()
    body["outputs"] = [{"name": n} for n in names]
    result = client.post(INFER, json=body)
    assert result.status_code == 200
    assert [x["name"] for x in result.json()["outputs"]] == names


@pytest.mark.parametrize("case", [
    "input-name", "datatype", "rank", "width", "zero-batch", "huge-batch",
    "negative-shape", "float-shape", "bool-shape", "short-data", "empty-data",
    "string-data", "bool-data", "null-data", "object-data", "overflow-data",
    "huge-int-data", "ragged-data", "mixed-data", "extra-input", "missing-input",
    "unknown-output", "duplicate-output", "non-string-id", "unknown-field",
])
def test_invalid_requests_are_errors_and_server_recovers(client, case):
    body = payload()
    tensor = body["inputs"][0]
    if case == "input-name": tensor["name"] = "bad"
    elif case == "datatype": tensor["datatype"] = "FP64"
    elif case == "rank": tensor["shape"] = [8]
    elif case == "width": tensor["shape"] = [1, 7]
    elif case == "zero-batch": tensor["shape"] = [0, 8]
    elif case == "huge-batch": tensor["shape"] = [MAX_BATCH + 1, 8]
    elif case == "negative-shape": tensor["shape"] = [-1, 8]
    elif case == "float-shape": tensor["shape"] = [1.0, 8]
    elif case == "bool-shape": tensor["shape"] = [True, 8]
    elif case == "short-data": tensor["data"] = ROW[:-1]
    elif case == "empty-data": tensor["data"] = []
    elif case == "string-data": tensor["data"][0] = "2"
    elif case == "bool-data": tensor["data"][0] = True
    elif case == "null-data": tensor["data"][0] = None
    elif case == "object-data": tensor["data"][0] = {}
    elif case == "overflow-data": tensor["data"][0] = 1e100
    elif case == "huge-int-data": tensor["data"][0] = 10 ** 400
    elif case == "ragged-data": tensor["data"] = [ROW[:-1]]
    elif case == "mixed-data": tensor["data"] = [ROW, 3]
    elif case == "extra-input": body["inputs"].append(copy.deepcopy(tensor))
    elif case == "missing-input": body.pop("inputs")
    elif case == "unknown-output": body["outputs"] = [{"name": "unknown"}]
    elif case == "duplicate-output": body["outputs"] = [{"name": "label"}] * 2
    elif case == "non-string-id": body["id"] = 123
    elif case == "unknown-field": body["unknown"] = 1
    response = client.post(INFER, json=body)
    assert response.status_code == 400, response.text
    assert isinstance(response.json()["error"], str)
    assert client.post(INFER, json=payload()).status_code == 200


@pytest.mark.parametrize("content", ["{broken", "[]", "null", '{"inputs": NaN}'])
def test_malformed_body(client, content):
    response = client.post(INFER, content=content, headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert "error" in response.json()


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_nonfinite_values(client, token):
    content = json.dumps(payload()).replace('"data": [2,', f'"data": [{token},')
    response = client.post(INFER, content=content, headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert "error" in response.json()


@pytest.mark.parametrize("path", [
    "/v2/models/unknown", "/v2/models/credit-scoring/versions/2",
    "/v2/models/unknown/ready", "/v2/models/credit-scoring/versions/2/ready",
])
def test_unknown_model(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert "error" in response.json()


def test_unknown_model_inference(client):
    assert client.post("/v2/models/unknown/infer", json=payload()).status_code == 404
    assert client.post("/v2/models/credit-scoring/versions/2/infer", json=payload()).status_code == 404


def test_largest_batch_and_extreme_finite_inputs(client):
    extremes = [float(np.finfo(np.float32).max), -float(np.finfo(np.float32).max)] * 4
    body = payload([extremes] * MAX_BATCH)
    response = client.post(INFER, json=body)
    assert response.status_code == 200
    assert np.isfinite(response.json()["outputs"][0]["data"]).all()


def test_concurrent_requests(client):
    def predict(_):
        response = client.post(INFER, json=payload())
        assert response.status_code == 200
        return response.json()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(predict, range(20)))
    assert all(result == results[0] for result in results)
