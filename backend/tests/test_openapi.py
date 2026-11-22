"""The API contract is checked like code, because it is code's source of truth.

These tests do not validate the spec against the OpenAPI meta-schema (that
would need another dependency); they check the invariants this project relies
on, which are the ones that quietly rot:

* every operation documents itself;
* every `$ref` resolves;
* only the two intended endpoints are unauthenticated;
* the BLE tunnel and the app both need the same paths, so none may disappear
  silently within `/v1`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

SPEC_PATH = Path(__file__).resolve().parent.parent.parent / "api" / "openapi.yaml"

UNAUTHENTICATED = {"/v1/info", "/v1/pairing"}


@pytest.fixture(scope="module")
def spec() -> dict[str, Any]:
    with SPEC_PATH.open() as handle:
        return yaml.safe_load(handle)


def operations(spec: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (path, method, operation)
        for path, item in spec["paths"].items()
        for method, operation in item.items()
    ]


def walk_refs(node: Any) -> list[str]:
    if isinstance(node, dict):
        return [
            value if key == "$ref" else ref
            for key, value in node.items()
            for ref in ([] if key == "$ref" else walk_refs(value))
        ] + ([node["$ref"]] if "$ref" in node else [])
    if isinstance(node, list):
        return [ref for item in node for ref in walk_refs(item)]
    return []


def test_spec_is_versioned_and_stable(spec: dict[str, Any]) -> None:
    assert spec["openapi"].startswith("3.1")
    assert spec["info"]["version"].startswith("1.")
    assert "/v1/info" in spec["paths"]


def test_every_operation_is_documented(spec: dict[str, Any]) -> None:
    missing = [
        f"{method.upper()} {path}"
        for path, method, operation in operations(spec)
        if not operation.get("summary") or not operation.get("responses")
    ]
    assert not missing, f"operations without a summary or responses: {missing}"


def test_every_reference_resolves(spec: dict[str, Any]) -> None:
    components = spec["components"]
    known = (
        set(components["schemas"])
        | set(components["parameters"])
        | set(components["responses"])
        | set(components.get("securitySchemes", {}))
    )

    unresolved = [
        ref
        for ref in walk_refs(spec)
        if not ref.startswith("#/components/") or ref.split("/")[-1] not in known
    ]
    assert not unresolved, f"unresolved references: {unresolved}"


def test_only_identity_and_pairing_are_open(spec: dict[str, Any]) -> None:
    open_paths = {
        path for path, _method, operation in operations(spec) if operation.get("security") == []
    }
    assert open_paths == UNAUTHENTICATED


def test_everything_else_requires_a_bearer_token(spec: dict[str, Any]) -> None:
    assert spec["security"] == [{"bearer": []}]
    assert spec["components"]["securitySchemes"]["bearer"]["scheme"] == "bearer"


def test_errors_are_problem_details(spec: dict[str, Any]) -> None:
    problem = spec["components"]["responses"]["Problem"]["content"]
    assert "application/problem+json" in problem
    assert problem["application/problem+json"]["schema"]["$ref"].endswith("/Problem")


def test_photo_upload_takes_a_raw_image(spec: dict[str, Any]) -> None:
    """The same bytes go over BLE, so the body must not be multipart."""
    body = spec["paths"]["/v1/photos"]["post"]["requestBody"]["content"]
    assert not any("multipart" in content_type for content_type in body)
    assert "image/jpeg" in body


def test_the_versioned_paths_are_the_ones_we_document(spec: dict[str, Any]) -> None:
    expected = {
        "/v1/info",
        "/v1/pairing",
        "/v1/clients",
        "/v1/clients/{client_id}",
        "/v1/status",
        "/v1/photos",
        "/v1/photos/order",
        "/v1/photos/{photo_id}",
        "/v1/photos/{photo_id}/thumbnail",
        "/v1/photos/{photo_id}/preview",
        "/v1/display",
        "/v1/display/show",
        "/v1/display/next",
        "/v1/display/previous",
        "/v1/settings",
        "/v1/power/off",
        "/v1/power/keep-awake",
        "/v1/wifi",
        "/v1/wifi/networks",
        "/v1/time",
        "/v1/logs",
        "/v1/jobs/{job_id}",
    }
    # Additive-only within /v1: new paths may appear, none may vanish.
    assert expected <= set(spec["paths"])
