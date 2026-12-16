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
import ssl
from os import getenv
from pathlib import Path

import httpx2
from bs4 import BeautifulSoup
from soar_sdk.exceptions import ActionFailure

from .asset import Asset


WIGLE_API_ORIGIN = "https://api.wigle.net"


def wigle_basic_auth(api_name: str, api_token: str) -> httpx2.BasicAuth:
    # Preserve the Basic authentication bytes used by the legacy connector.
    try:
        return httpx2.BasicAuth(api_name.encode("latin-1"), api_token.encode("latin-1"))
    except UnicodeEncodeError:
        raise ActionFailure(
            "WiGLE API Name or API Token contains characters unsupported by HTTP Basic authentication. "
            "Copy the original credentials from WiGLE and update the asset."
        ) from None


def wigle_tls_verification() -> ssl.SSLContext | bool:
    # Continue to honor the custom CA settings supported by Requests.
    bundle = getenv("REQUESTS_CA_BUNDLE") or getenv("CURL_CA_BUNDLE")
    if not bundle:
        return True
    if Path(bundle).is_dir():
        return ssl.create_default_context(capath=bundle)
    return ssl.create_default_context(cafile=bundle)


def search_network(asset: Asset, params: dict) -> dict:
    try:
        response = httpx2.get(
            f"{WIGLE_API_ORIGIN}/api/v2/network/search",
            auth=wigle_basic_auth(asset.api_name, asset.api_token),
            params=params,
            timeout=30,
            follow_redirects=True,
            verify=wigle_tls_verification(),
        )
    except (httpx2.RequestError, httpx2.InvalidURL, OSError) as exc:
        raise ActionFailure(f"Error Connecting to server. Details: {exc!s}") from exc

    content_type = response.headers.get("Content-Type", "")
    if "json" in content_type:
        if response.status_code >= 400:
            raise ActionFailure(
                f"Error from server. Status Code: {response.status_code} Data from server: {response.text}"
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise ActionFailure(
                f"Unable to parse JSON response. Error: {exc!s}"
            ) from exc
        if not isinstance(data, dict):
            raise ActionFailure(
                f"Unexpected JSON response from server: expected an object, got {type(data).__name__}"
            )
        if not data.get("success", True):
            raise ActionFailure(
                f"Server returned Failure. Message: {data.get('message', 'None')}"
            )
        if 200 <= response.status_code < 399:
            return data
        raise ActionFailure(
            f"Error from server. Status Code: {response.status_code} Data from server: {response.text}"
        )
    if "html" in content_type:
        try:
            soup = BeautifulSoup(response.text, "html.parser")
            for element in soup(["script", "style", "footer", "nav"]):
                element.extract()
            error_text = "\n".join(
                line.strip() for line in soup.text.split("\n") if line.strip()
            )
        except Exception:
            error_text = "Cannot parse error details"
        raise ActionFailure(
            f"Status Code: {response.status_code}. Data from server:\n{error_text}\n"
        )
    if not response.text:
        if response.status_code == 200:
            raise ActionFailure(
                "WiGLE returned HTTP 200 without a network search response"
            )
        raise ActionFailure("Empty response and no information in the header")
    raise ActionFailure(
        f"Can't process response from server. Status Code: {response.status_code} Data from server: {response.text}"
    )
