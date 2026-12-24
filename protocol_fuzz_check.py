"""A bounded metadata-driven HTTP check for the homework's FP32 model.

Uses only Python's standard library. It does not read app.py or examples.
This is a representative client check, not the teacher's unknown grader.
"""

import argparse
import copy
import json
import math
import random
import urllib.error
import urllib.parse
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8002")
    parser.add_argument("--model", default="credit-scoring")
    parser.add_argument("--cases", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if not 1 <= args.cases <= 10000:
        parser.error("--cases must be between 1 and 10000")
    base = args.url.rstrip("/")
    path = "/v2/models/" + urllib.parse.quote(args.model, safe="")
    rng = random.Random(args.seed)

    def call(endpoint, body=None):
        data = json.dumps(body, allow_nan=False).encode() if body is not None else None
        request = urllib.request.Request(
            base + endpoint, data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    for endpoint in ["/v2", "/v2/health/live", "/v2/health/ready", path + "/ready"]:
        code, result = call(endpoint)
        assert code == 200, (endpoint, code, result)
    code, metadata = call(path)
    assert code == 200, (code, metadata)
    assert metadata["name"] == args.model
    inputs = metadata["inputs"]
    outputs = metadata["outputs"]
    assert inputs and outputs
    assert all(t["datatype"] == "FP32" for t in inputs), "This bounded check generates FP32 inputs only"
    assert any(-1 in t["shape"] for t in inputs), "This check expects a dynamic dimension"
    print("Discovered input signature:", json.dumps(inputs))
    print("Discovered output signature:", json.dumps(outputs))

    def make_request(size, index, mode="random"):
        tensors = []
        for tensor in inputs:
            shape = [size if dim == -1 else dim for dim in tensor["shape"]]
            count = math.prod(shape)
            if mode == "zeros":
                values = [0.0] * count
            elif mode == "extreme":
                values = [3.4028234663852886e38 * (-1 if j % 2 else 1) for j in range(count)]
            else:
                values = [rng.uniform(-1, 1) * 10 ** rng.uniform(-30, 30) for _ in range(count)]
            tensors.append({"name": tensor["name"], "shape": shape, "datatype": tensor["datatype"], "data": values})
        return {"id": f"metadata-fuzz-{index}", "inputs": tensors}

    def validate_response(body, response):
        assert response["model_name"] == metadata["name"]
        assert response["id"] == body["id"]
        assert len(response["outputs"]) == len(outputs)
        expected = {t["name"]: t for t in outputs}
        assert {t["name"] for t in response["outputs"]} == set(expected)
        for tensor in response["outputs"]:
            spec = expected[tensor["name"]]
            assert tensor["datatype"] == spec["datatype"]
            assert len(tensor["shape"]) == len(spec["shape"])
            for actual, declared in zip(tensor["shape"], spec["shape"]):
                assert type(actual) is int and actual >= 0
                assert declared == -1 or declared == actual
            assert math.prod(tensor["shape"]) == len(tensor["data"])
            if tensor["datatype"] in ("FP32", "FP64"):
                assert all(type(v) in (int, float) and math.isfinite(v) for v in tensor["data"])
            elif tensor["datatype"] == "INT64":
                assert all(type(v) is int and -(2 ** 63) <= v < 2 ** 63 for v in tensor["data"])

    for index in range(args.cases):
        size = rng.choice([1, 2, 3, 8, 16, 64, 256])
        mode = "zeros" if index % 20 == 0 else "extreme" if index % 20 == 1 else "random"
        body = make_request(size, index, mode)
        code, response = call(path + "/infer", body)
        assert code == 200, (index, size, code, response)
        validate_response(body, response)
    print(f"PASS: {args.cases} generated valid requests, including finite FP32 extremes")

    good = make_request(1, "recovery")
    mutations = []
    for field, value in [("name", "unknown-input"), ("datatype", "BYTES"),
                         ("data", []), ("data", [None]), ("shape", [-1, 8])]:
        body = copy.deepcopy(good)
        body["inputs"][0][field] = value
        mutations.append(body)
    body = copy.deepcopy(good)
    body.pop("inputs")
    mutations.append(body)
    body = copy.deepcopy(good)
    body["inputs"][0]["data"].pop()
    mutations.append(body)
    body = copy.deepcopy(good)
    body["inputs"][0]["data"][0] = "not-a-number"
    mutations.append(body)
    body = copy.deepcopy(good)
    body["outputs"] = [{"name": "unknown-output"}]
    mutations.append(body)
    for body in mutations:
        code, response = call(path + "/infer", body)
        assert 400 <= code < 500 and isinstance(response.get("error"), str), (code, response)
        code, response = call(path + "/infer", good)
        assert code == 200, (code, response)
        validate_response(good, response)
    print(f"PASS: {len(mutations)} malformed requests returned 4xx; valid requests still succeed")

    # These sizes satisfy the advertised variable shape structurally, but the
    # metadata does not state whether zero or large batches are supported.
    for size in [0, 1025]:
        code, response = call(path + "/infer", make_request(size, "limit-probe", "zeros"))
        print(f"LIMIT PROBE: dynamic dimension {size} -> HTTP {code}")
        if code != 200:
            print("  Restriction not expressed in tensor metadata:", response.get("error", response))

    assert call("/v2/health/ready")[0] == 200
    print("Core metadata-driven checks passed. Limit probes are reported separately.")


if __name__ == "__main__":
    main()
