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
from unittest.mock import Mock

import pytest
import requests
from soar_sdk import logging as sdk_logging
from soar_sdk.exceptions import ActionFailure

from src import api_request
from src import app as module


@pytest.fixture
def asset():
    return module.Asset(api_name="example-name", api_token="example-token")


@pytest.fixture
def request_mock(monkeypatch):
    request = Mock()
    monkeypatch.setattr(module.requests, "get", request)
    return request


def response(body, status=200, content_type="application/json"):
    result = requests.Response()
    result.status_code = status
    result.headers["Content-Type"] = content_type
    result._content = (
        json.dumps(body) if content_type == "application/json" else body
    ).encode()
    return result


def test_lookup_page_and_summary(asset, request_mock):
    row = {"ssid": "Example", "netid": "00:11:22:33:44:55", "vendor_extra": [1]}
    request_mock.return_value = response(
        {
            "success": True,
            "results": [row],
            "totalResults": 5,
            "search_after": 123,
            "first": 1,
            "last": 1,
            "resultCount": 1,
        }
    )
    soar = Mock()
    output = module.lookup_network.__wrapped__(
        module.LookupNetworkParams(name="Example", page_token="previous"), soar, asset
    )
    request_mock.assert_called_once_with(
        "https://api.wigle.net/api/v2/network/search",
        auth=("example-name", "example-token"),
        params={"ssid": "Example", "resultsPerPage": 100, "searchAfter": "previous"},
        timeout=30,
    )
    assert [item.model_dump() for item in output] == [row]
    assert soar.set_summary.call_args.args[0].model_dump() == {
        "total_results": 5,
        "next_page_token": "123",
        "first": 1,
        "last": 1,
        "result_count": 1,
    }


@pytest.mark.parametrize("extra_cursor", [{}, {"search_after": 123}])
def test_lookup_replays_documented_cursor(
    asset, request_mock, monkeypatch, extra_cursor
):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    cursor = "opaque+/="
    first_row = {"ssid": "Example", "netid": "00:11:22:33:44:01"}
    request_mock.return_value = response(
        {"results": [first_row], "searchAfter": cursor, **extra_cursor}
    )
    assert module.lookup_network(module.LookupNetworkParams(name="Example")) is True
    result = module.app.actions_manager.get_results()[-1]
    next_token = result.get_summary()["next_page_token"]
    assert next_token == cursor
    assert result.get_data() == [first_row]

    second_row = {"ssid": "Example", "netid": "00:11:22:33:44:02"}
    request_mock.return_value = response({"results": [second_row]})
    assert (
        module.lookup_network(
            module.LookupNetworkParams(name="Example", page_token=next_token)
        )
        is True
    )
    assert request_mock.call_args.kwargs["params"]["searchAfter"] == cursor
    result = module.app.actions_manager.get_results()[-1]
    assert result.get_data() == [second_row]
    assert "next_page_token" not in result.get_summary()


def test_lookup_accepts_legacy_numeric_cursor(asset, request_mock):
    request_mock.return_value = response({"results": []})
    params = module.LookupNetworkParams.model_validate(
        {"name": "Example", "page_token": 66141758487}
    )
    module.lookup_network.__wrapped__(params, Mock(), asset)
    assert request_mock.call_args.kwargs["params"]["searchAfter"] == "66141758487"


def test_first_page_empty_result(asset, request_mock):
    request_mock.return_value = response({"success": True})
    soar = Mock()
    assert (
        module.lookup_network.__wrapped__(
            module.LookupNetworkParams(name="Example", max_results=25), soar, asset
        )
        == []
    )
    assert request_mock.call_args.kwargs["params"] == {
        "ssid": "Example",
        "resultsPerPage": 25,
    }
    assert soar.set_summary.call_args.args[0].model_dump() == {"total_results": 0}


def test_connectivity_random_query(asset, request_mock, monkeypatch):
    monkeypatch.setattr(module, "info", Mock())
    request_mock.return_value = response({"success": True})
    module.test_connectivity.__wrapped__(Mock(), asset)
    query = request_mock.call_args.kwargs["params"]
    assert query["resultsPerPage"] == 1
    assert len(query["ssid"]) == 8


@pytest.mark.parametrize(
    "body,status,content_type,error",
    [
        (
            {"success": False, "message": "denied"},
            200,
            "application/json",
            "Server returned Failure",
        ),
        ({"message": "bad credentials"}, 401, "application/json", "Status Code: 401"),
        ([], 200, "application/json", "expected an object"),
        ("invalid", 200, "application/json-broken", "Unable to parse JSON"),
        (
            "<html><script>hidden</script><p>Denied</p></html>",
            403,
            "text/html",
            "Denied",
        ),
        ("", 204, "text/plain", "Empty response"),
        ("oops", 500, "text/plain", "Can't process response"),
    ],
)
def test_response_failures(asset, request_mock, body, status, content_type, error):
    request_mock.return_value = response(body, status, content_type)
    with pytest.raises(ActionFailure, match=error):
        module.search_network(asset, {})


def test_html_error_parsing_fallback(asset, request_mock, monkeypatch):
    request_mock.return_value = response("<html>Unavailable</html>", 502, "text/html")
    monkeypatch.setattr(
        module, "BeautifulSoup", Mock(side_effect=ValueError("parse error"))
    )
    with pytest.raises(
        ActionFailure, match=r"(?s)Status Code: 502.*Cannot parse error details"
    ):
        module.search_network(asset, {})


def test_invalid_json(asset, request_mock):
    request_mock.return_value = response("not json", 200, "text/plain")
    request_mock.return_value.headers["Content-Type"] = "application/json"
    with pytest.raises(ActionFailure, match="Unable to parse JSON"):
        module.search_network(asset, {})


def test_empty_response_fails_actions(asset, request_mock, monkeypatch):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    progress = Mock()
    monkeypatch.setattr(module, "info", progress)
    request_mock.return_value = response("", 200, "text/plain")

    assert module.test_connectivity({}) is False
    assert progress.call_args.args == ("Test Connectivity Failed",)
    connectivity = module.app.actions_manager.get_results()[-1]
    assert "HTTP 200 without a network search response" in connectivity.get_message()

    assert module.lookup_network(module.LookupNetworkParams(name="Example")) is False
    lookup = module.app.actions_manager.get_results()[-1]
    assert "HTTP 200 without a network search response" in lookup.get_message()
    assert lookup.get_summary() == {"total_results": 0}


def test_transport_failure(asset, request_mock):
    request_mock.side_effect = requests.Timeout("timed out")
    with pytest.raises(ActionFailure, match="Error Connecting to server"):
        module.search_network(asset, {})


@pytest.mark.parametrize("credential_field", ["api_name", "api_token"])
def test_invalid_basic_auth_credentials_fail_without_traceback(
    asset, monkeypatch, credential_field
):
    setattr(asset, credential_field, "mock-credential\u200b")
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    progress = Mock()
    monkeypatch.setattr(module, "info", progress)
    send = Mock(side_effect=AssertionError("Invalid credentials must not be sent"))
    monkeypatch.setattr(requests.Session, "send", send)

    assert module.test_connectivity({}) is False
    assert progress.call_args.args == ("Test Connectivity Failed",)
    connectivity = module.app.actions_manager.get_results()[-1]
    assert (
        "characters unsupported by HTTP Basic authentication"
        in connectivity.get_message()
    )
    assert "mock-credential" not in connectivity.get_message()
    assert "Traceback" not in connectivity.get_message()

    assert module.lookup_network(module.LookupNetworkParams(name="Example")) is False
    lookup = module.app.actions_manager.get_results()[-1]
    assert "characters unsupported by HTTP Basic authentication" in lookup.get_message()
    assert "mock-credential" not in lookup.get_message()
    assert "Traceback" not in lookup.get_message()
    assert lookup.get_param() == {"name": "Example", "max_results": 100}
    assert lookup.get_summary() == {"total_results": 0}
    send.assert_not_called()


@pytest.mark.parametrize(
    "radio_fields",
    [{}, {"frequency": 2412, "rcois": "506F9A"}, {"frequency": None, "rcois": None}],
)
def test_sdk_decorated_lookup(asset, request_mock, monkeypatch, radio_fields):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    row = {"ssid": "Example", **radio_fields}
    request_mock.return_value = response({"results": [row], "resultCount": 1})
    assert module.lookup_network(module.LookupNetworkParams(name="Example")) is True
    result = module.app.actions_manager.get_results()[-1]
    assert result.get_data() == [row]
    assert result.get_summary() == {"total_results": 0, "result_count": 1}


@pytest.mark.parametrize("success,event", [(True, "Passed"), (False, "Failed")])
def test_sdk_connectivity_persists_progress(
    asset, request_mock, monkeypatch, success, event
):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    monkeypatch.setattr(sdk_logging, "get_product_version", lambda: "7.0.0")
    ipc = Mock()
    monkeypatch.setattr(sdk_logging, "ph_ipc", ipc)
    request_mock.return_value = response({"success": success, "message": "denied"})
    assert module.test_connectivity({}) is success
    status_calls = [call.args for call in ipc.sendstatus.call_args_list]
    assert len(status_calls) == 2
    assert all(
        args[0] == ipc.PH_STATUS_PROGRESS and args[2] is True for args in status_calls
    )
    assert "Querying a randomly generated SSID" in status_calls[0][1]
    assert f"Test Connectivity {event}" in status_calls[1][1]
    if not success:
        assert "denied" in module.app.actions_manager.get_results()[-1].get_message()


def test_output_preserves_explicit_null_and_extra_fields():
    output = module.LookupNetworkOutput.model_construct(ssid=None, vendor_field="value")
    assert output.model_dump() == {"ssid": None, "vendor_field": "value"}


@pytest.mark.parametrize("maximum", [1, 25, 100, 101, 1000])
def test_explicit_page_size_uses_integer_wire_value(asset, request_mock, maximum):
    request_mock.return_value = response({"results": []})
    module.lookup_network.__wrapped__(
        module.LookupNetworkParams(name="Example", max_results=maximum), Mock(), asset
    )
    query = request_mock.call_args.kwargs["params"]
    prepared = requests.Request(
        "GET", request_mock.call_args.args[0], params=query
    ).prepare()
    assert prepared.url.endswith(f"resultsPerPage={maximum}")
    assert isinstance(query["resultsPerPage"], int)


@pytest.mark.parametrize("page_size", [-1, 0, 1001])
def test_lookup_rejects_invalid_page_sizes(asset, request_mock, page_size):
    result = module.lookup_network.__wrapped__(
        module.LookupNetworkParams(name="Example", max_results=page_size), Mock(), asset
    )
    assert result.get_status() is False
    assert "max_results must be between 1 and 1000" in result.get_message()
    request_mock.assert_not_called()


@pytest.mark.parametrize("results", [{"ssid": "Example"}, None])
def test_lookup_fails_on_malformed_results(asset, request_mock, monkeypatch, results):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    request_mock.return_value = response({"results": results})
    params = module.LookupNetworkParams(name="Example", max_results=10)
    assert module.lookup_network(params) is False
    result = module.app.actions_manager.get_results()[-1]
    assert (
        result.get_message()
        == "Invalid WiGLE response: results must be an array of objects"
    )
    assert result.get_data() == []
    assert result.get_param() == {"name": "Example", "max_results": 10}
    assert result.get_summary() == {"total_results": 0}


def test_lookup_keeps_usable_rows_and_summary_on_partial_failure(
    asset, request_mock, monkeypatch
):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    first = {"ssid": "Example", "vendor_extra": [1]}
    last = {"ssid": "Example", "city": None}
    request_mock.return_value = response(
        {"results": [first, "bad", last], "totalResults": 7, "searchAfter": "opaque+/="}
    )
    params = module.LookupNetworkParams(name="Example", max_results=3)

    assert module.lookup_network(params) is False
    result = module.app.actions_manager.get_results()[-1]
    assert (
        result.get_message()
        == "Invalid WiGLE response: results must be an array of objects"
    )
    assert result.get_data() == [first, last]
    assert result.get_param() == {"name": "Example", "max_results": 3}
    assert result.get_summary() == {"total_results": 7, "next_page_token": "opaque+/="}
    request_mock.assert_called_once()


def test_sdk_failed_lookup_keeps_legacy_summary(asset, request_mock, monkeypatch):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    request_mock.return_value = response({"success": False, "message": "denied"})
    assert module.lookup_network(module.LookupNetworkParams(name="Example")) is False
    result = module.app.actions_manager.get_results()[-1]
    assert result.get_summary() == {"total_results": 0}
    assert result.get_param() == {"name": "Example", "max_results": 100}
    assert result.get_message() == "Server returned Failure. Message: denied"


@pytest.mark.parametrize(
    "endpoint, query, expected_query",
    [
        (
            "/api/v2/network/detail",
            '{"netid":"00:11:22:33:44:55"}',
            {"netid": "00:11:22:33:44:55"},
        ),
        (
            "/api/v2/bluetooth/search",
            "?ssid=a%2Bb&ssid=z&resultsPerPage=1",
            [("ssid", "a+b"), ("ssid", "z"), ("resultsPerPage", "1")],
        ),
        ("/api/v3/detail/wifi/00:11:22:33:44:55", None, None),
    ],
)
def test_sdk_make_request(
    asset, request_mock, monkeypatch, endpoint, query, expected_query
):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    body = {"results": [{"netid": "00:11:22:33:44:55"}]}
    vendor_response = response(body)
    vendor_response._content_consumed = True
    request_mock.return_value = vendor_response
    params = module.WiGLERequestParams(
        endpoint=endpoint,
        http_method="GET",
        headers='{"accept":"application/json"}',
        timeout=12,
        **({"query_parameters": query} if query is not None else {}),
    )

    assert module.make_request(params) is True
    result = module.app.actions_manager.get_results()[-1]
    assert result.get_data() == [
        {"status_code": 200, "response_body": json.dumps(body)}
    ]
    request_mock.assert_called_once_with(
        "https://api.wigle.net" + endpoint,
        auth=("example-name", "example-token"),
        headers={"Accept": "application/json"},
        params=expected_query,
        timeout=12,
        allow_redirects=False,
        stream=True,
    )


@pytest.mark.parametrize(
    "overrides, message",
    [
        (
            {"endpoint": "https://api.wigle.net/api/v2/network/detail"},
            "relative WiGLE API path",
        ),
        (
            {"endpoint": "//other.example/api/v2/network/detail"},
            "relative WiGLE API path",
        ),
        ({"endpoint": "/api/v3/detail/wifi/%2e%2e"}, "relative WiGLE API path"),
        ({"endpoint": "/api/v2/profile/apiToken"}, "relative WiGLE API path"),
        ({"http_method": "POST"}, "supports GET only"),
        ({"body": "{}"}, "do not accept a body"),
        ({"verify_ssl": False}, "require TLS"),
        ({"headers": '{"Authorization":"masked"}'}, "Only the Accept"),
        ({"timeout": 0}, "timeout must be"),
        ({"query_parameters": '{"ssid":{"value":"Example"}}'}, "lists of scalars"),
    ],
)
def test_make_request_rejects_unsupported_inputs(
    asset, request_mock, overrides, message
):
    params = module.WiGLERequestParams(
        **({"endpoint": "/api/v2/network/search", "http_method": "GET"} | overrides)
    )
    with pytest.raises(ActionFailure, match=message):
        module.make_request.__wrapped__(params, asset)
    request_mock.assert_not_called()


@pytest.mark.parametrize(
    "body, status, content_type, message",
    [
        ("redirect", 302, "text/plain", "returned HTTP 302"),
        (
            {"message": "vendor-private-detail"},
            429,
            "application/json",
            "returned HTTP 429",
        ),
        (
            {"success": False, "message": "vendor-private-detail"},
            200,
            "application/json",
            "unsuccessful request",
        ),
        ("not JSON", 200, "text/html", "valid JSON"),
    ],
)
def test_make_request_reports_vendor_failure(
    asset, request_mock, monkeypatch, body, status, content_type, message
):
    monkeypatch.setattr(module.app, "_asset", asset, raising=False)
    vendor_response = response(body, status=status, content_type=content_type)
    vendor_response._content_consumed = True
    request_mock.return_value = vendor_response
    params = module.WiGLERequestParams(
        endpoint="/api/v2/network/search", http_method="GET"
    )

    assert module.make_request(params) is False
    result = module.app.actions_manager.get_results()[-1]
    assert message in result.get_message()
    assert "vendor-private-detail" not in result.get_message()


def test_make_request_limits_response_body(asset, request_mock, monkeypatch):
    monkeypatch.setattr(api_request, "MAX_RESPONSE_BYTES", 8)
    vendor_response = response({"results": []})
    vendor_response._content_consumed = True
    request_mock.return_value = vendor_response
    params = module.WiGLERequestParams(
        endpoint="/api/v2/network/search", http_method="GET"
    )
    with pytest.raises(ActionFailure, match="response exceeds"):
        module.make_request.__wrapped__(params, asset)
