"""Exercise a running server over real HTTP using only the standard library."""

import argparse
import copy
import json
import urllib.error
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--model-version", default="1")
    parser.add_argument("--feature-label", type=int, choices=[0, 1])
    args = parser.parse_args()
    base = args.url.rstrip("/")

    def call(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            return exc.code, json.load(exc)

    for path in ["/v2/health/live", "/v2/health/ready", "/v2", "/v2/models/credit-scoring/ready"]:
        status, result = call(path)
        assert status == 200, (path, status, result)
        print("OK", path)
    status, metadata = call("/v2/models/credit-scoring")
    assert status == 200
    assert metadata["versions"] == [args.model_version], metadata
    assert metadata["inputs"] == [{"name": "features", "datatype": "FP32", "shape": [-1, 8]}]
    print("OK model metadata")

    body = json.loads((Path(__file__).parent / "examples" / "request.json").read_text())
    path = "/v2/models/credit-scoring/infer"
    status, result = call(path, body)
    assert status == 200, result
    assert result["model_version"] == args.model_version, result
    assert result["id"] == body["id"]
    outputs = {item["name"]: item for item in result["outputs"]}
    p0, p1 = outputs["probabilities"]["data"]
    assert 0 <= p0 <= 1 and 0 <= p1 <= 1 and abs(p0 + p1 - 1) < 1e-6
    assert outputs["label"]["data"][0] in (0, 1)
    print("OK inference:", json.dumps(result))
    version_status, version_result = call(
        f"/v2/models/credit-scoring/versions/{args.model_version}/infer", body
    )
    assert version_status == 200 and version_result == result
    other_version = "1" if args.model_version != "1" else "2"
    assert call(f"/v2/models/credit-scoring/versions/{other_version}/infer", body)[0] == 404
    print("OK explicit model version")

    bad = copy.deepcopy(body)
    bad["inputs"][0]["shape"] = [1, 7]
    status, result = call(path, bad)
    assert status == 400 and "error" in result
    assert call(path, body)[0] == 200
    print("OK invalid request returns 400; next valid request succeeds")
    if args.feature_label is not None:
        feature_body = json.loads((Path(__file__).parent / "examples" / "feature-request.json").read_text())
        status, feature_result = call(path, feature_body)
        assert status == 200, feature_result
        assert feature_result["model_version"] == args.model_version
        labels = {item["name"]: item["data"] for item in feature_result["outputs"]}["label"]
        assert labels == [args.feature_label], feature_result
        print("OK Redis-backed inference: label", labels)
    print("All HTTP smoke checks passed.")


if __name__ == "__main__":
    main()
