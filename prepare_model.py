"""Download pinned HF artifacts and export scaler + binary logistic regression.

Run once in the preparation environment. The HTTP service never loads pickle.
"""

import hashlib
import io
import json
import pickle
import urllib.request
import warnings
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
from onnx.reference import ReferenceEvaluator
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "models"
REPO = "waelGabsi01/loan-approval-prediction"
REVISION = "5def80b27b37c41a74a58cce82b2012b2d849684"
HASHES = {
    "model.pkl": "85628033ae0e18b37957089bd58b6c40ea8d778b16294982723b5c885b6366c7",
    "scaler.pkl": "6bede0f19402c1f116629cde037369daaef0a208da8a0ba69c7752984a995bfb",
}
FEATURES = [
    "no_of_dependents", "education", "self_employed", "income_annum",
    "loan_amount", "loan_term", "cibil_score", "Assets",
]


class ModelUnpickler(pickle.Unpickler):
    """Only resolve the classes used by these two inspected, hash-pinned files."""

    def find_class(self, module, name):
        allowed = {
            ("sklearn.linear_model._logistic", "LogisticRegression"): LogisticRegression,
            ("sklearn.preprocessing._data", "StandardScaler"): StandardScaler,
            ("numpy", "ndarray"): np.ndarray,
            ("numpy", "dtype"): np.dtype,
            ("numpy._core.multiarray", "_reconstruct"): np._core.multiarray._reconstruct,
            ("numpy._core.multiarray", "scalar"): np._core.multiarray.scalar,
        }
        if (module, name) not in allowed:
            raise pickle.UnpicklingError(f"Unexpected class: {module}.{name}")
        return allowed[(module, name)]


def download(filename):
    path = MODEL_DIR / filename
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[filename]:
        print(f"Using verified local file: {filename}")
        return path.read_bytes()
    url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{filename}"
    print(f"Downloading {filename} from {REPO}@{REVISION}")
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read(1_000_001)
    if hashlib.sha256(data).hexdigest() != HASHES[filename]:
        raise RuntimeError(f"SHA256 mismatch: {filename}")
    path.write_bytes(data)
    return data


def main():
    MODEL_DIR.mkdir(exist_ok=True)
    model = ModelUnpickler(io.BytesIO(download("model.pkl"))).load()
    scaler = ModelUnpickler(io.BytesIO(download("scaler.pkl"))).load()
    assert type(model) is LogisticRegression and type(scaler) is StandardScaler
    assert model.n_features_in_ == scaler.n_features_in_ == 8
    assert scaler.feature_names_in_.tolist() == FEATURES
    np.testing.assert_array_equal(model.classes_, [0, 1])
    assert model.coef_.shape == (1, 8) and scaler.with_mean and scaler.with_std

    # Use float64 internally to preserve the original sklearn calculation.
    constants = {
        "mean": scaler.mean_, "scale": scaler.scale_,
        "weights": model.coef_.T, "bias": model.intercept_,
        "one": np.array([1.0]), "zero": np.array([0.0]),
    }
    nodes = [
        helper.make_node("Cast", ["features"], ["x64"], to=TensorProto.DOUBLE),
        helper.make_node("Sub", ["x64", "mean"], ["centered"]),
        helper.make_node("Div", ["centered", "scale"], ["scaled"]),
        helper.make_node("MatMul", ["scaled", "weights"], ["linear"]),
        helper.make_node("Add", ["linear", "bias"], ["logits"]),
        helper.make_node("Sigmoid", ["logits"], ["p1"]),
        helper.make_node("Sub", ["one", "p1"], ["p0"]),
        helper.make_node("Concat", ["p0", "p1"], ["p64"], axis=1),
        helper.make_node("Cast", ["p64"], ["probabilities"], to=TensorProto.FLOAT),
        helper.make_node("Greater", ["logits", "zero"], ["positive"]),
        helper.make_node("Cast", ["positive"], ["label"], to=TensorProto.INT64),
    ]
    graph = helper.make_graph(
        nodes, "credit_scoring",
        [helper.make_tensor_value_info("features", TensorProto.FLOAT, ["N", 8])],
        [
            helper.make_tensor_value_info("probabilities", TensorProto.FLOAT, ["N", 2]),
            helper.make_tensor_value_info("label", TensorProto.INT64, ["N", 1]),
        ],
        [numpy_helper.from_array(np.asarray(value, dtype=np.float64), name)
         for name, value in constants.items()],
    )
    exported = helper.make_model(
        graph, producer_name="hse-credit-scoring", opset_imports=[helper.make_opsetid("", 17)],
    )
    exported.ir_version = 8
    helper.set_model_props(exported, {
        "source_repo": REPO, "source_revision": REVISION,
        "feature_order": json.dumps(FEATURES),
        "class_mapping": "0=rejected,1=approved (according to the source model card)",
    })
    onnx.checker.check_model(exported)
    session = ReferenceEvaluator(exported)

    # Compare actual sklearn predictions against the export, including batches.
    rng = np.random.default_rng(42)
    x = (scaler.mean_ + rng.normal(size=(2000, 8)) * scaler.scale_).astype(np.float32)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="X does not have valid feature names")
        expected_p = model.predict_proba(scaler.transform(x.astype(np.float64)))
        expected_y = model.predict(scaler.transform(x.astype(np.float64)))
    actual_p, actual_y = session.run(None, {"features": x})
    np.testing.assert_allclose(actual_p, expected_p, atol=1e-7, rtol=1e-6)
    np.testing.assert_array_equal(actual_y.ravel(), expected_y)
    path = MODEL_DIR / "credit_scoring.onnx"
    onnx.save(exported, path)
    report = {
        "source_repo": REPO, "revision": REVISION, "source_sha256": HASHES,
        "feature_order": FEATURES, "original_sklearn_version": "1.9.1",
        "onnx_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "comparison_rows": len(x),
        "max_probability_absolute_error": float(np.max(np.abs(actual_p - expected_p))),
        "labels_match": True,
    }
    (MODEL_DIR / "provenance.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    print(f"Saved {path.name}: {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
