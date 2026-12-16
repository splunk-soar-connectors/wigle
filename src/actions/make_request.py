# Copyright (c) 2026 Splunk Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
import json
import re
from contextlib import ExitStack
from typing import ClassVar, Self
from urllib.parse import unquote

import httpx2
from pydantic import ModelWrapValidatorHandler, PrivateAttr, model_validator
from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import MakeRequestOutput, OutputField
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import MakeRequestParams, Param


from ..asset import Asset
from ..client import WIGLE_API_ORIGIN, wigle_basic_auth, wigle_tls_verification


MAX_TIMEOUT = 120
MAX_RESPONSE_BYTES = 5 * 1024 * 1024

HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
VAULT_ID = re.compile(r"[0-9a-fA-F]{40}")
MANAGED_HEADERS = {
    "authorization",
    "proxy-authorization",
    "host",
    "content-length",
    "transfer-encoding",
}


def parse_query_parameters(value: str | None) -> httpx2.QueryParams | None:
    if not value:
        return None

    if not value.lstrip().startswith(("{", "[")):
        return httpx2.QueryParams(value.removeprefix("?"))

    try:
        query = json.loads(value)
    except (ValueError, RecursionError):
        raise ActionFailure(
            "query_parameters must be a JSON object or a URL query string"
        ) from None

    if not isinstance(query, dict):
        raise ActionFailure("query_parameters JSON must be an object")

    for key, item in query.items():
        values = item if isinstance(item, list) else [item]
        if any(isinstance(value, (dict, list)) for value in values):
            raise ActionFailure(
                "Query parameter values must be scalars or lists of scalars"
            )
        if isinstance(item, list):
            query[key] = [value for value in item if value is not None]
    return httpx2.QueryParams(
        {key: item for key, item in query.items() if item is not None}
    )


def read_response(response: httpx2.Response) -> str:
    body = bytearray()
    for chunk in response.iter_bytes(chunk_size=65536):
        body.extend(chunk)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ActionFailure("WiGLE response exceeds the 5 MiB limit")

    if not body:
        return ""
    if "json" not in response.headers.get("Content-Type", "").lower():
        return body.decode(response.encoding or "utf-8", errors="replace")
    try:
        payload = json.loads(body)
        response_body = json.dumps(payload, allow_nan=False)
    except (ValueError, RecursionError):
        raise ActionFailure("WiGLE did not return a valid JSON response") from None
    if isinstance(payload, dict) and payload.get("success") is False:
        raise ActionFailure("WiGLE reported an unsuccessful request")
    return response_body


def json_object(value: str, label: str) -> dict:
    try:
        result = json.loads(value)
    except (ValueError, RecursionError):
        raise ActionFailure(f"{label} must be a JSON object") from None
    if not isinstance(result, dict):
        raise ActionFailure(f"{label} must be a JSON object")
    return result


def request_headers(value: str | None) -> httpx2.Headers:
    headers = httpx2.Headers({"Accept": "application/json"})
    if value:
        supplied = json_object(value, "headers")
        if any(key.lower() in MANAGED_HEADERS for key in supplied):
            raise ActionFailure(
                "Authentication, Host and HTTP framing headers are managed by the client"
            )
        try:
            headers.update(supplied)
            if any("\r" in value or "\n" in value for value in headers.values()):
                raise ValueError
        except (TypeError, ValueError):
            raise ActionFailure("headers must contain valid string values") from None
    return headers


def reject_nonstandard_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def request_body(
    params: MakeRequestParams,
    headers: httpx2.Headers,
    soar: SOARClient,
    stack: ExitStack,
) -> dict:
    if not params.body:
        return {}
    if params.http_method.upper() in {"GET", "HEAD"}:
        raise ActionFailure("GET and HEAD requests do not accept a body")
    content_type = (
        headers.setdefault("Content-Type", "application/json")
        .split(";", 1)[0]
        .strip()
        .lower()
    )
    if content_type == "application/x-www-form-urlencoded":
        query = parse_query_parameters(params.body)
        return {"data": {key: query.get_list(key) for key in query}}
    if content_type == "multipart/form-data":
        body = json_object(params.body, "multipart body")
        if set(body) - {"files", "data"}:
            raise ActionFailure("multipart body accepts files and optional data")
        files = body.get("files")
        data = body.get("data", {})
        if (
            not isinstance(files, dict)
            or not files
            or not all(
                isinstance(v, str) and VAULT_ID.fullmatch(v) for v in files.values()
            )
        ):
            raise ActionFailure(
                "multipart files must map field names to 40-character hexadecimal vault IDs"
            )
        if not isinstance(data, dict):
            raise ActionFailure("multipart data must be a JSON object")
        query = parse_query_parameters(json.dumps(data))
        uploads = {}
        for field, vault_id in files.items():
            try:
                attachments = soar.vault.get_attachment(vault_id=vault_id)
            except Exception:
                raise ActionFailure(
                    f"Could not resolve the vault file for multipart field {field!r}"
                ) from None
            if not attachments:
                raise ActionFailure(
                    f"No vault file found for multipart field {field!r}"
                )
            attachment = attachments[0]
            try:
                file = stack.enter_context(attachment.open("rb"))
            except OSError:
                raise ActionFailure(
                    f"Could not open the vault file for multipart field {field!r}"
                ) from None
            uploads[field] = (
                attachment.name,
                file,
                attachment.mime_type or "application/octet-stream",
            )
        # HTTPX2 supplies the boundary that matches its encoded file parts.
        del headers["Content-Type"]
        return {"data": {key: query.get_list(key) for key in query}, "files": uploads}
    if content_type == "application/json" or content_type.endswith("+json"):
        try:
            json.loads(params.body, parse_constant=reject_nonstandard_json_constant)
        except (ValueError, RecursionError):
            raise ActionFailure("body must contain valid JSON") from None
    return {"content": params.body}


class WiGLERequestOutput(MakeRequestOutput):
    status_code: int = OutputField(example_values=[200, 201, 204])


def request_wigle(
    params: MakeRequestParams, auth: tuple[str, str], soar: SOARClient
) -> WiGLERequestOutput:
    method = params.http_method.upper()
    if method not in HTTP_METHODS:
        raise ActionFailure("Unsupported HTTP method")
    endpoint = params.endpoint
    decoded_endpoint = unquote(endpoint)
    if (
        not endpoint.startswith(("/api/v2/", "/api/v3/"))
        or any(char in decoded_endpoint for char in ("?", "#", "\\"))
        or any(not char.isprintable() for char in decoded_endpoint)
        or any(part in {".", ".."} for part in decoded_endpoint.split("/"))
    ):
        raise ActionFailure(
            "Use a relative WiGLE API path under /api/v2/ or /api/v3/; supply query parameters separately"
        )
    path_parts = [
        part.partition(";")[0].casefold()
        for part in decoded_endpoint.split("/")
        if part
    ]
    if path_parts[2:4] == ["profile", "apitoken"]:
        raise ActionFailure(
            "WiGLE API credential endpoints are unavailable to this action"
        )

    timeout = params.timeout if params.timeout is not None else 30
    if not 1 <= timeout <= MAX_TIMEOUT:
        raise ActionFailure(f"timeout must be between 1 and {MAX_TIMEOUT} seconds")
    headers = request_headers(params.headers)
    query = parse_query_parameters(params.query_parameters)
    request_auth = wigle_basic_auth(*auth)
    retry_message = (
        " Check WiGLE for the operation result before retrying."
        if method in WRITE_METHODS
        else ""
    )
    try:
        with ExitStack() as stack:
            body = request_body(params, headers, soar, stack)
            with httpx2.stream(
                method,
                WIGLE_API_ORIGIN + endpoint,
                auth=request_auth,
                headers=headers,
                params=query,
                timeout=timeout,
                follow_redirects=False,
                verify=wigle_tls_verification(),
                **body,
            ) as response:
                if not 200 <= response.status_code < 300:
                    retry_hint = retry_message if response.status_code >= 500 else ""
                    raise ActionFailure(
                        f"WiGLE returned HTTP {response.status_code}.{retry_hint}"
                    )
                try:
                    response_body = read_response(response)
                except ActionFailure as exc:
                    raise ActionFailure(
                        f"WiGLE returned HTTP {response.status_code}. {exc.message}{retry_message}"
                    ) from None
                except (httpx2.RequestError, OSError):
                    raise ActionFailure(
                        f"WiGLE returned HTTP {response.status_code}. The response body could not be read.{retry_message}"
                    ) from None
                return WiGLERequestOutput(
                    status_code=response.status_code,
                    response_body=response_body,
                )
    except (
        httpx2.ReadError,
        httpx2.ReadTimeout,
        httpx2.RemoteProtocolError,
        httpx2.WriteError,
        httpx2.WriteTimeout,
    ):
        raise ActionFailure(
            f"Could not complete the HTTPS request to WiGLE.{retry_message}"
        ) from None
    except (httpx2.RequestError, httpx2.InvalidURL, OSError):
        raise ActionFailure("Could not complete the HTTPS request to WiGLE") from None


class WiGLERequestParams(MakeRequestParams):
    endpoint: str = Param(
        description="Relative WiGLE API path under /api/v2/ or /api/v3/"
    )
    headers: str = Param(
        description="Optional HTTP headers as a JSON object",
        required=False,
    )
    body: str = Param(
        description="JSON, form data, or raw text. For multipart uploads, use files mapping field names to vault IDs and optional data fields.",
        required=False,
    )
    timeout: int = Param(
        description="Timeout in seconds, from 1 to 120 (default 30)", required=False
    )
    # Hide the inherited SDK input. WiGLE always verifies the server certificate.
    verify_ssl: ClassVar[bool] = True
    _requested_verify_ssl: object = PrivateAttr(default=True)

    @model_validator(mode="wrap")
    @classmethod
    def remember_requested_tls_verification(
        cls, data: object, handler: ModelWrapValidatorHandler[Self]
    ) -> Self:
        params = handler(data)
        # Preserve explicit requests through SDK parsing so the action can fail them.
        if isinstance(data, dict):
            params._requested_verify_ssl = data.get("verify_ssl", True)
        return params


def make_request(
    params: WiGLERequestParams, asset: Asset, soar: SOARClient
) -> WiGLERequestOutput:
    """Send an authenticated request to a WiGLE API endpoint, including vault file uploads."""
    if params._requested_verify_ssl is not True:
        raise ActionFailure("WiGLE requests require TLS certificate verification")
    return request_wigle(params, (asset.api_name, asset.api_token), soar)
