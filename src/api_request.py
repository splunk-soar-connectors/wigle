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
from urllib.parse import parse_qsl

import requests
from soar_sdk.action_results import MakeRequestOutput
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import MakeRequestParams


WIGLE_API_ORIGIN = "https://api.wigle.net"
MAX_TIMEOUT = 120
MAX_RESPONSE_BYTES = 5 * 1024 * 1024

READ_ENDPOINTS = frozenset(
    {
        "/api/v2/bluetooth/detail",
        "/api/v2/bluetooth/search",
        "/api/v2/cell/mccMnc",
        "/api/v2/cell/search",
        "/api/v2/network/detail",
        "/api/v2/network/geocode",
        "/api/v2/network/search",
        "/api/v2/stats/countries",
        "/api/v2/stats/general",
        "/api/v2/stats/regions",
        "/api/v2/stats/site",
        "/api/v3/density/wifi",
    }
)
READ_ENDPOINT_PATTERNS = (
    re.compile(r"/api/v3/cellChannel/(?:GSM|LTE|WCDMA|NR)"),
    re.compile(r"/api/v3/detail/(?:bt|wifi)/[A-Za-z0-9_:-]+"),
    re.compile(r"/api/v3/detail/cell/(?:GSM|LTE|WCDMA|NR|CDMA)/[0-9]+/[0-9]+/[0-9]+"),
)


def parse_query_parameters(value: str | None) -> dict | list[tuple[str, str]] | None:
    if not value:
        return None

    try:
        if not value.lstrip().startswith("{"):
            return parse_qsl(
                value.removeprefix("?"), keep_blank_values=True, strict_parsing=True
            )
        query = json.loads(value)
    except ValueError:
        raise ActionFailure(
            "query_parameters must be a JSON object or a URL query string"
        ) from None

    for item in query.values():
        values = item if isinstance(item, list) else [item]
        if any(
            value is not None and not isinstance(value, (str, int, float, bool))
            for value in values
        ):
            raise ActionFailure(
                "Query parameter values must be scalars or lists of scalars"
            )
    return query


def read_json_response(response: requests.Response) -> str:
    body = bytearray()
    for chunk in response.iter_content(chunk_size=65536):
        body.extend(chunk)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ActionFailure("WiGLE response exceeds the 5 MiB limit")

    try:
        payload = json.loads(body)
        response_body = json.dumps(payload, allow_nan=False)
    except (ValueError, RecursionError):
        raise ActionFailure("WiGLE did not return a valid JSON response") from None

    if isinstance(payload, dict) and payload.get("success") is False:
        raise ActionFailure("WiGLE reported an unsuccessful request")
    return response_body


def request_wigle(
    params: MakeRequestParams, auth: tuple[str, str]
) -> MakeRequestOutput:
    if params.http_method.upper() != "GET":
        raise ActionFailure("WiGLE make request supports GET only")
    endpoint = params.endpoint
    if endpoint not in READ_ENDPOINTS and not any(
        pattern.fullmatch(endpoint) for pattern in READ_ENDPOINT_PATTERNS
    ):
        raise ActionFailure("Use a supported relative WiGLE API path")
    if params.body:
        raise ActionFailure("WiGLE GET requests do not accept a body")
    if params.verify_ssl is False:
        raise ActionFailure("WiGLE requests require TLS certificate verification")
    timeout = params.timeout if params.timeout is not None else 30
    if not 1 <= timeout <= MAX_TIMEOUT:
        raise ActionFailure(f"timeout must be between 1 and {MAX_TIMEOUT} seconds")

    if params.headers:
        try:
            headers = json.loads(params.headers)
        except ValueError:
            raise ActionFailure("headers must be a JSON object") from None
        if not isinstance(headers, dict):
            raise ActionFailure("headers must be a JSON object")
        if any(
            key.lower() != "accept" or value != "application/json"
            for key, value in headers.items()
        ):
            raise ActionFailure("Only the Accept: application/json header is supported")

    query = parse_query_parameters(params.query_parameters)
    try:
        with requests.get(
            WIGLE_API_ORIGIN + endpoint,
            auth=auth,
            headers={"Accept": "application/json"},
            params=query,
            timeout=timeout,
            allow_redirects=False,
            stream=True,
        ) as response:
            if not 200 <= response.status_code < 300:
                raise ActionFailure(f"WiGLE returned HTTP {response.status_code}")
            return MakeRequestOutput(
                status_code=response.status_code,
                response_body=read_json_response(response),
            )
    except UnicodeEncodeError:
        raise ActionFailure(
            "The WiGLE credentials or query contain unsupported characters"
        ) from None
    except requests.RequestException:
        raise ActionFailure("Could not complete the HTTPS request to WiGLE") from None
