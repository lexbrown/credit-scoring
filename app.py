"""Open Inference Protocol V2 HTTP/JSON service for one credit model."""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
import onnx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from onnx.reference import ReferenceEvaluator
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr
from starlette.exceptions import HTTPException as StarletteHTTPException

from feature_store import InvalidFeatures, MissingCustomer, StoreUnavailable, load_features

MODEL_NAME = os.getenv("MODEL_NAME", "credit-scoring")
MODEL_VERSION = os.getenv("MODEL_VERSION", "1")
MODEL_PATH = Path(os.getenv(
    "MODEL_PATH", str(Path(__file__).resolve().parent / "models" / "credit_scoring.onnx")
))
MAX_BATCH = 1024
PARAM_VALUE = StrictStr | StrictInt | StrictFloat | StrictBool
logger = logging.getLogger(__name__)


class ProtocolObject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parameters: dict[str, PARAM_VALUE] | None = None


class InputTensor(ProtocolObject):
    name: Literal["features"]
    shape: Annotated[list[StrictInt], Field(min_length=2, max_length=2)]
    datatype: Literal["FP32"]
    data: Annotated[list[Any], Field(min_length=1, max_length=MAX_BATCH * 8)]


class RequestedOutput(ProtocolObject):
    name: Literal["probabilities", "label"]


class CustomerIdTensor(ProtocolObject):
    name: Literal["customer_id"]
    shape: Annotated[list[StrictInt], Field(min_length=1, max_length=1)]
    datatype: Literal["BYTES"]
    data: Annotated[
        list[Annotated[StrictStr, Field(min_length=1, max_length=64)]],
        Field(min_length=1, max_length=MAX_BATCH),
    ]


class InferenceRequest(ProtocolObject):
    id: StrictStr | None = None
    inputs: Annotated[
        list[Annotated[InputTensor | CustomerIdTensor, Field(discriminator="name")]],
        Field(min_length=1, max_length=1),
    ]
    outputs: Annotated[list[RequestedOutput], Field(max_length=2)] | None = None


def load_model():
    model = onnx.load(MODEL_PATH)
    onnx.checker.check_model(model)
    feature_order = json.loads(
        {item.key: item.value for item in model.metadata_props}["feature_order"]
    )
    session = ReferenceEvaluator(model)
    session.run(None, {"features": np.zeros((1, 8), dtype=np.float32)})
    return session, feature_order


async def try_load_model(application):
    try:
        session, feature_order = await asyncio.to_thread(load_model)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        if application.state.load_error != message:
            logger.warning("Model is not ready at %s: %s", MODEL_PATH, message)
        application.state.load_error = message
        return False
    application.state.feature_order = feature_order
    application.state.load_error = None
    application.state.session = session
    logger.info("Loaded model %s from %s", MODEL_NAME, MODEL_PATH)
    return True


async def wait_for_model(application):
    while not await try_load_model(application):
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(application):
    application.state.session = None
    application.state.feature_order = None
    application.state.load_error = None
    task = None
    if not await try_load_model(application):
        # A PVC can be empty until model-download finishes. Keep health/live
        # available and readiness false while waiting for the real model file.
        task = asyncio.create_task(wait_for_model(application))
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        application.state.session = None


app = FastAPI(title="Credit scoring — OIP V2", version="1.0.0", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    message = "; ".join(
        f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in exc.errors()
    )
    return JSONResponse(status_code=400, content={"error": message})


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


@app.exception_handler(Exception)
async def internal_error(request, exc):
    logging.getLogger(__name__).error("Unhandled request error", exc_info=exc)
    return JSONResponse(status_code=500, content={"error": "Internal inference server error"})


def check_model_name(model_name, model_version=None):
    if model_name != MODEL_NAME or model_version not in (None, MODEL_VERSION):
        raise HTTPException(404, "Unknown model or model version")


def require_model(request, model_name, model_version=None):
    check_model_name(model_name, model_version)
    if getattr(request.app.state, "session", None) is None:
        raise HTTPException(503, "Model is not ready")


@app.get("/v2/health/live")
def live():
    return {"live": True}


@app.get("/v2/health/ready")
def ready(request: Request):
    require_model(request, MODEL_NAME)
    return {"live": True}


@app.get("/v2")
def server_metadata():
    return {"name": "hse-credit-scoring", "version": "1.0.0", "extensions": []}


@app.get("/v2/models/{model_name}/ready")
@app.get("/v2/models/{model_name}/versions/{model_version}/ready")
def model_ready(request: Request, model_name: str, model_version: str | None = None):
    require_model(request, model_name, model_version)
    return {"name": MODEL_NAME, "ready": True}


@app.get("/v2/models/{model_name}")
@app.get("/v2/models/{model_name}/versions/{model_version}")
def model_metadata(request: Request, model_name: str, model_version: str | None = None):
    check_model_name(model_name, model_version)
    return {
        "name": MODEL_NAME, "versions": [MODEL_VERSION], "platform": "onnx_onnxv1",
        "inputs": [{"name": "features", "datatype": "FP32", "shape": [-1, 8]}],
        "outputs": [
            {"name": "probabilities", "datatype": "FP32", "shape": [-1, 2]},
            {"name": "label", "datatype": "INT64", "shape": [-1, 1]},
        ],
    }


def parse_features(tensor):
    batch, columns = tensor.shape
    if columns != 8 or not 1 <= batch <= MAX_BATCH:
        raise HTTPException(400, f"Expected shape [N, 8], with 1 <= N <= {MAX_BATCH}")
    values = tensor.data
    if isinstance(values[0], list):
        if len(values) != batch or any(not isinstance(row, list) or len(row) != 8 for row in values):
            raise HTTPException(400, "Nested data does not match the declared shape")
        values = [value for row in values for value in row]
    elif len(values) != batch * 8:
        raise HTTPException(400, "Number of data elements does not match shape")
    if any(type(value) not in (int, float) for value in values):
        raise HTTPException(400, "FP32 data must contain JSON numbers, without strings or booleans")
    try:
        with np.errstate(over="ignore", invalid="ignore"):
            features = np.asarray(values, dtype=np.float32).reshape(batch, 8)
    except (ValueError, OverflowError, TypeError):
        raise HTTPException(400, "Data cannot be represented as FP32") from None
    if not np.isfinite(features).all():
        raise HTTPException(400, "Data must contain finite FP32 numbers")
    return features


@app.post("/v2/models/{model_name}/infer")
@app.post("/v2/models/{model_name}/versions/{model_version}/infer")
def infer(body: InferenceRequest, request: Request, model_name: str, model_version: str | None = None):
    require_model(request, model_name, model_version)
    tensor = body.inputs[0]
    if isinstance(tensor, CustomerIdTensor):
        batch = tensor.shape[0]
        if not 1 <= batch <= MAX_BATCH or len(tensor.data) != batch or any(not value.strip() for value in tensor.data):
            raise HTTPException(400, "Expected N customer IDs with shape [N]")
        try:
            rows = load_features(tensor.data, request.app.state.feature_order)
        except MissingCustomer:
            raise HTTPException(404, "Unknown customer ID") from None
        except InvalidFeatures:
            raise HTTPException(503, "Customer record has invalid model features") from None
        except StoreUnavailable:
            raise HTTPException(503, "Feature store is unavailable") from None
        try:
            features = parse_features(InputTensor(name="features", datatype="FP32", shape=[batch, 8], data=rows))
        except HTTPException:
            raise HTTPException(503, "Customer record has invalid FP32 features") from None
    else:
        features = parse_features(tensor)
    names = [item.name for item in body.outputs] if body.outputs is not None else ["probabilities", "label"]
    if len(set(names)) != len(names):
        raise HTTPException(400, "Requested output names must be unique")
    # ReferenceEvaluator's sigmoid uses np.where: both branches are computed,
    # so an unused branch can produce inf/inf for a valid, extreme FP32 input.
    with np.errstate(over="ignore", under="ignore", invalid="ignore"):
        probabilities, labels = request.app.state.session.run(None, {"features": features})
    if not np.isfinite(probabilities).all():
        raise HTTPException(500, "Model produced non-finite probabilities")
    values = {"probabilities": probabilities, "label": labels}
    response = {
        "model_name": MODEL_NAME, "model_version": MODEL_VERSION,
        "outputs": [
            {"name": name, "shape": list(values[name].shape),
             "datatype": "FP32" if name == "probabilities" else "INT64",
             "data": values[name].ravel().tolist()}
            for name in names
        ],
    }
    if body.id is not None:
        response["id"] = body.id
    return response
