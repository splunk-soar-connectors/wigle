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
import base64
import json
from contextlib import nullcontext
from unittest.mock import ANY, Mock

import httpx2
import pytest
from soar_sdk import logging as sdk_logging
from soar_sdk.exceptions import ActionFailure

from src import client as wigle_client
from src.actions import lookup_network, make_request
from src.actions import test_connectivity as connectivity_module
from src.app import app
from src.asset import Asset

lookup_action = app.actions_manager.get_action("lookup_network")
connectivity_action = app.actions_manager.get_action("test_connectivity")
make_request_action = app.actions_manager.get_action("make_request")


@pytest.fixture
def asset():
    return Asset(api_name="example-name", api_token="example-token")


@pytest.fixture
def request_mock(monkeypatch):
    request = Mock()
    monkeypatch.setattr(wigle_client.httpx2, "get", request)
    return request


@pytest.fixture
def stream_mock(monkeypatch):
    stream = Mock()
    monkeypatch.setattr(make_request.httpx2, "stream", stream)
    return stream


def response(body, status=200, content_type="application/json"):
    content = json.dumps(body) if content_type == "application/json" else body
    return httpx2.Response(status, headers={"Content-Type": content_type}, text=content)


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
    output = lookup_network.lookup_network(
        lookup_network.LookupNetworkParams(name="Example", page_token="previous"),
        soar,
        asset,
    )
    request_mock.assert_called_once_with(
        "https://api.wigle.net/api/v2/network/search",
        auth=ANY,
        params={"ssid": "Example", "resultsPerPage": 100, "searchAfter": "previous"},
        timeout=30,
        follow_redirects=True,
        verify=True,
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
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    cursor = "opaque+/="
    first_row = {"ssid": "Example", "netid": "00:11:22:33:44:01"}
    request_mock.return_value = response(
        {"results": [first_row], "searchAfter": cursor, **extra_cursor}
    )
    assert lookup_action(lookup_network.LookupNetworkParams(name="Example")) is True
    result = app.actions_manager.get_results()[-1]
    next_token = result.get_summary()["next_page_token"]
    assert next_token == cursor
    assert result.get_data() == [first_row]

    second_row = {"ssid": "Example", "netid": "00:11:22:33:44:02"}
    request_mock.return_value = response({"results": [second_row]})
    assert (
        lookup_action(
            lookup_network.LookupNetworkParams(name="Example", page_token=next_token)
        )
        is True
    )
    assert request_mock.call_args.kwargs["params"]["searchAfter"] == cursor
    result = app.actions_manager.get_results()[-1]
    assert result.get_data() == [second_row]
    assert "next_page_token" not in result.get_summary()


def test_lookup_accepts_legacy_numeric_cursor(asset, request_mock):
    request_mock.return_value = response({"results": []})
    params = lookup_network.LookupNetworkParams.model_validate(
        {"name": "Example", "page_token": 66141758487}
    )
    lookup_network.lookup_network(params, Mock(), asset)
    assert request_mock.call_args.kwargs["params"]["searchAfter"] == "66141758487"


def test_first_page_empty_result(asset, request_mock):
    request_mock.return_value = response({"success": True})
    soar = Mock()
    assert (
        lookup_network.lookup_network(
            lookup_network.LookupNetworkParams(name="Example", max_results=25),
            soar,
            asset,
        )
        == []
    )
    assert request_mock.call_args.kwargs["params"] == {
        "ssid": "Example",
        "resultsPerPage": 25,
    }
    assert soar.set_summary.call_args.args[0].model_dump() == {"total_results": 0}


def test_connectivity_random_query(asset, request_mock, monkeypatch):
    monkeypatch.setattr(connectivity_module, "info", Mock())
    request_mock.return_value = response({"success": True})
    connectivity_module.test_connectivity(Mock(), asset)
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
        wigle_client.search_network(asset, {})


def test_html_error_parsing_fallback(asset, request_mock, monkeypatch):
    request_mock.return_value = response("<html>Unavailable</html>", 502, "text/html")
    monkeypatch.setattr(
        wigle_client, "BeautifulSoup", Mock(side_effect=ValueError("parse error"))
    )
    with pytest.raises(
        ActionFailure, match=r"(?s)Status Code: 502.*Cannot parse error details"
    ):
        wigle_client.search_network(asset, {})


def test_invalid_json(asset, request_mock):
    request_mock.return_value = response("not json", 200, "text/plain")
    request_mock.return_value.headers["Content-Type"] = "application/json"
    with pytest.raises(ActionFailure, match="Unable to parse JSON"):
        wigle_client.search_network(asset, {})


def test_empty_response_fails_actions(asset, request_mock, monkeypatch):
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    progress = Mock()
    monkeypatch.setattr(connectivity_module, "info", progress)
    request_mock.return_value = response("", 200, "text/plain")

    assert connectivity_action({}) is False
    assert progress.call_args.args == ("Test Connectivity Failed",)
    connectivity = app.actions_manager.get_results()[-1]
    assert "HTTP 200 without a network search response" in connectivity.get_message()

    assert lookup_action(lookup_network.LookupNetworkParams(name="Example")) is False
    lookup = app.actions_manager.get_results()[-1]
    assert "HTTP 200 without a network search response" in lookup.get_message()
    assert lookup.get_summary() == {"total_results": 0}


def test_transport_failure(asset, request_mock):
    request_mock.side_effect = httpx2.ReadTimeout("timed out")
    with pytest.raises(ActionFailure, match="Error Connecting to server"):
        wigle_client.search_network(asset, {})


@pytest.mark.parametrize("action", ["connectivity", "lookup", "make_request"])
@pytest.mark.parametrize("non_ascii", [False, True])
def test_actions_preserve_legacy_basic_auth(asset, monkeypatch, action, non_ascii):
    if non_ascii:
        asset.api_name = "example-name-é"
        asset.api_token = "example-token-ñ"
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    handler = Mock(return_value=httpx2.Response(200, json={"results": []}))

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:

        def get(url, *, auth, verify, **kwargs):
            assert isinstance(auth, httpx2.BasicAuth)
            assert verify is True
            return client.get(url, auth=auth, **kwargs)

        def stream(method, url, *, auth, verify, **kwargs):
            assert isinstance(auth, httpx2.BasicAuth)
            assert verify is True
            return client.stream(method, url, auth=auth, **kwargs)

        monkeypatch.setattr(wigle_client.httpx2, "get", get)
        monkeypatch.setattr(make_request.httpx2, "stream", stream)
        if action == "connectivity":
            assert connectivity_action({}) is True
        elif action == "lookup":
            assert (
                lookup_action(lookup_network.LookupNetworkParams(name="Example"))
                is True
            )
        else:
            params = make_request.WiGLERequestParams(
                endpoint="/api/v2/network/search", http_method="GET"
            )
            assert make_request_action(params) is True

    handler.assert_called_once()
    sent = handler.call_args.args[0]
    expected = base64.b64encode(
        f"{asset.api_name}:{asset.api_token}".encode("latin-1")
    ).decode("ascii")
    assert sent.headers["Authorization"] == f"Basic {expected}"


def test_invalid_credentials_fail_before_legacy_action_request(
    asset, request_mock, monkeypatch
):
    asset.api_token = "synthetic-密"
    monkeypatch.setattr(app, "_asset", asset, raising=False)

    assert connectivity_action({}) is False
    assert lookup_action(lookup_network.LookupNetworkParams(name="Example")) is False
    for result in app.actions_manager.get_results()[-2:]:
        assert "unsupported by HTTP Basic authentication" in result.get_message()
        assert "synthetic" not in result.get_message()
    request_mock.assert_not_called()


@pytest.mark.parametrize(
    "radio_fields",
    [{}, {"frequency": 2412, "rcois": "506F9A"}, {"frequency": None, "rcois": None}],
)
def test_sdk_decorated_lookup(asset, request_mock, monkeypatch, radio_fields):
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    row = {"ssid": "Example", **radio_fields}
    request_mock.return_value = response({"results": [row], "resultCount": 1})
    assert lookup_action(lookup_network.LookupNetworkParams(name="Example")) is True
    result = app.actions_manager.get_results()[-1]
    assert result.get_data() == [row]
    assert result.get_summary() == {"total_results": 0, "result_count": 1}


@pytest.mark.parametrize("success,event", [(True, "Passed"), (False, "Failed")])
def test_sdk_connectivity_persists_progress(
    asset, request_mock, monkeypatch, success, event
):
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    monkeypatch.setattr(sdk_logging, "get_product_version", lambda: "7.0.0")
    ipc = Mock()
    monkeypatch.setattr(sdk_logging, "ph_ipc", ipc)
    request_mock.return_value = response({"success": success, "message": "denied"})
    assert connectivity_action({}) is success
    status_calls = [call.args for call in ipc.sendstatus.call_args_list]
    assert len(status_calls) == 2
    assert all(
        args[0] == ipc.PH_STATUS_PROGRESS and args[2] is True for args in status_calls
    )
    assert "Querying a randomly generated SSID" in status_calls[0][1]
    assert f"Test Connectivity {event}" in status_calls[1][1]
    if not success:
        assert "denied" in app.actions_manager.get_results()[-1].get_message()


def test_output_preserves_explicit_null_and_extra_fields():
    output = lookup_network.LookupNetworkOutput.model_construct(
        ssid=None, vendor_field="value"
    )
    assert output.model_dump() == {"ssid": None, "vendor_field": "value"}


@pytest.mark.parametrize("maximum", [1, 25, 100, 101, 1000])
def test_explicit_page_size_uses_integer_wire_value(asset, request_mock, maximum):
    request_mock.return_value = response({"results": []})
    lookup_network.lookup_network(
        lookup_network.LookupNetworkParams(name="Example", max_results=maximum),
        Mock(),
        asset,
    )
    query = request_mock.call_args.kwargs["params"]
    prepared = httpx2.Request("GET", request_mock.call_args.args[0], params=query)
    assert prepared.url.params["resultsPerPage"] == str(maximum)
    assert isinstance(query["resultsPerPage"], int)


@pytest.mark.parametrize("page_size", [-1, 0, 1001])
def test_lookup_rejects_invalid_page_sizes(asset, request_mock, page_size):
    result = lookup_network.lookup_network(
        lookup_network.LookupNetworkParams(name="Example", max_results=page_size),
        Mock(),
        asset,
    )
    assert result.get_status() is False
    assert "max_results must be between 1 and 1000" in result.get_message()
    request_mock.assert_not_called()


@pytest.mark.parametrize("results", [{"ssid": "Example"}, None])
def test_lookup_fails_on_malformed_results(asset, request_mock, monkeypatch, results):
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    request_mock.return_value = response({"results": results})
    params = lookup_network.LookupNetworkParams(name="Example", max_results=10)
    assert lookup_action(params) is False
    result = app.actions_manager.get_results()[-1]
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
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    first = {"ssid": "Example", "vendor_extra": [1]}
    last = {"ssid": "Example", "city": None}
    request_mock.return_value = response(
        {"results": [first, "bad", last], "totalResults": 7, "searchAfter": "opaque+/="}
    )
    params = lookup_network.LookupNetworkParams(name="Example", max_results=3)

    assert lookup_action(params) is False
    result = app.actions_manager.get_results()[-1]
    assert (
        result.get_message()
        == "Invalid WiGLE response: results must be an array of objects"
    )
    assert result.get_data() == [first, last]
    assert result.get_param() == {"name": "Example", "max_results": 3}
    assert result.get_summary() == {"total_results": 7, "next_page_token": "opaque+/="}
    request_mock.assert_called_once()


def test_sdk_failed_lookup_keeps_legacy_summary(asset, request_mock, monkeypatch):
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    request_mock.return_value = response({"success": False, "message": "denied"})
    assert lookup_action(lookup_network.LookupNetworkParams(name="Example")) is False
    result = app.actions_manager.get_results()[-1]
    assert result.get_summary() == {"total_results": 0}
    assert result.get_param() == {"name": "Example", "max_results": 100}
    assert result.get_message() == "Server returned Failure. Message: denied"


@pytest.mark.parametrize(
    "endpoint, query, expected_query",
    [
        (
            "/api/v2/network/detail",
            '{"netid":"00:11:22:33:44:55"}',
            [("netid", "00:11:22:33:44:55")],
        ),
        (
            "/api/v2/bluetooth/search",
            "?ssid=a%2Bb&ssid=z&resultsPerPage=1",
            [("ssid", "a+b"), ("ssid", "z"), ("resultsPerPage", "1")],
        ),
        (
            "/api/v2/network/search",
            '{"onlymine":true,"country":null,"resultsPerPage":1}',
            [("onlymine", "true"), ("resultsPerPage", "1")],
        ),
        (
            "/api/v2/network/search",
            '{"freenet":false,"ssid":["a+b",null,"z"],"city":"","latrange1":1.5}',
            [
                ("freenet", "false"),
                ("ssid", "a+b"),
                ("ssid", "z"),
                ("city", ""),
                ("latrange1", "1.5"),
            ],
        ),
        (
            "/api/v2/network/search",
            "?ssid=a%2Bb&ssid=z&city=&onlymine",
            [("ssid", "a+b"), ("ssid", "z"), ("city", ""), ("onlymine", "")],
        ),
        ("/api/v3/detail/wifi/00:11:22:33:44:55", None, None),
    ],
)
def test_sdk_make_request(
    asset, stream_mock, monkeypatch, endpoint, query, expected_query
):
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    body = {"results": [{"netid": "00:11:22:33:44:55"}]}
    stream_mock.return_value = nullcontext(httpx2.Response(200, json=body))
    params = make_request.WiGLERequestParams(
        endpoint=endpoint,
        http_method="GET",
        headers='{"accept":"application/json"}',
        timeout=12,
        **({"query_parameters": query} if query is not None else {}),
    )

    assert make_request_action(params) is True
    result = app.actions_manager.get_results()[-1]
    assert result.get_data() == [
        {"status_code": 200, "response_body": json.dumps(body)}
    ]
    stream_mock.assert_called_once_with(
        "GET",
        "https://api.wigle.net" + endpoint,
        auth=ANY,
        headers={"Accept": "application/json"},
        params=ANY,
        timeout=12,
        follow_redirects=False,
        verify=True,
    )
    sent_query = stream_mock.call_args.kwargs["params"]
    if expected_query is None:
        assert sent_query is None
    else:
        request = httpx2.Request(
            "GET", "https://api.wigle.net" + endpoint, params=sent_query
        )
        assert request.url.params.multi_items() == expected_query
        if ("ssid", "a+b") in expected_query:
            assert "ssid=a%2Bb" in str(request.url)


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
        ({"endpoint": "/api/v2/profile/apiToken"}, "credential endpoints"),
        ({"http_method": "TRACE"}, "Unsupported HTTP method"),
        ({"verify_ssl": False}, "require TLS certificate verification"),
        ({"body": "{}"}, "do not accept a body"),
        ({"headers": '{"Authorization":"masked"}'}, "managed by the client"),
        ({"timeout": 0}, "timeout must be"),
        ({"query_parameters": '{"ssid":'}, "JSON object or a URL query string"),
        ({"query_parameters": '["Example"]'}, "JSON must be an object"),
        ({"query_parameters": '{"ssid":{"value":"Example"}}'}, "lists of scalars"),
        ({"query_parameters": '{"ssid":[["Example"]]}'}, "lists of scalars"),
    ],
)
def test_make_request_rejects_unsupported_inputs(
    asset, stream_mock, monkeypatch, overrides, message
):
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    manager = app.actions_manager
    monkeypatch.setattr(manager, "get_action_identifier", lambda: "make_request")
    result_count = len(manager.get_results())

    manager.handle_action(
        {"endpoint": "/api/v2/network/search", "http_method": "GET"} | overrides
    )

    results = manager.get_results()
    assert len(results) == result_count + 1
    assert results[-1].get_status() is False
    assert message in results[-1].get_message()
    stream_mock.assert_not_called()


@pytest.mark.parametrize(
    "body, status, message",
    [
        (
            {"message": "vendor-private-detail"},
            429,
            "returned HTTP 429",
        ),
        (
            {"success": False, "message": "vendor-private-detail"},
            200,
            "unsuccessful request",
        ),
        ("not JSON", 200, "valid JSON"),
    ],
)
def test_make_request_reports_vendor_failure(
    asset, stream_mock, monkeypatch, body, status, message
):
    monkeypatch.setattr(app, "_asset", asset, raising=False)
    content = json.dumps(body) if isinstance(body, dict) else body
    stream_mock.return_value = nullcontext(
        httpx2.Response(
            status, text=content, headers={"Content-Type": "application/json"}
        )
    )
    params = make_request.WiGLERequestParams(
        endpoint="/api/v2/network/search", http_method="GET"
    )

    assert make_request_action(params) is False
    result = app.actions_manager.get_results()[-1]
    assert message in result.get_message()
    assert "vendor-private-detail" not in result.get_message()


def test_make_request_limits_response_body(asset, stream_mock, monkeypatch):
    monkeypatch.setattr(make_request, "MAX_RESPONSE_BYTES", 8)
    stream_mock.return_value = nullcontext(httpx2.Response(200, json={"results": []}))
    params = make_request.WiGLERequestParams(
        endpoint="/api/v2/network/search", http_method="GET"
    )
    with pytest.raises(ActionFailure, match="response exceeds"):
        make_request.make_request(params, asset, Mock())


def test_make_request_redirect_closes_without_reading_body(asset, monkeypatch):
    class UnreadBody(httpx2.SyncByteStream):
        def __iter__(self):
            pytest.fail("A rejected response body was read")

    redirect = httpx2.Response(
        302,
        headers={"Location": "/api/v2/network/detail"},
        stream=UnreadBody(),
    )
    handler = Mock(return_value=redirect)

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:

        def stream(method, url, *, verify, **kwargs):
            assert verify is True
            return client.stream(method, url, **kwargs)

        monkeypatch.setattr(make_request.httpx2, "stream", stream)
        params = make_request.WiGLERequestParams(
            endpoint="/api/v2/network/search", http_method="GET"
        )
        with pytest.raises(ActionFailure, match="returned HTTP 302"):
            make_request.make_request(params, asset, Mock())

    handler.assert_called_once()
    assert redirect.is_closed


def test_make_request_does_not_expose_tls_verification():
    assert "verify_ssl" not in make_request.WiGLERequestParams._to_json_schema()


@pytest.mark.parametrize("requests_bundle", [True, False])
def test_lookup_honors_custom_ca_bundle(
    asset, request_mock, monkeypatch, requests_bundle
):
    monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
    monkeypatch.setenv("CURL_CA_BUNDLE", "/tmp/curl-ca.pem")
    expected_bundle = "/tmp/curl-ca.pem"
    if requests_bundle:
        expected_bundle = "/tmp/requests-ca.pem"
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", expected_bundle)

    create_context = Mock()
    monkeypatch.setattr(wigle_client.ssl, "create_default_context", create_context)
    request_mock.return_value = response({"results": []})

    assert wigle_client.search_network(asset, {}) == {"results": []}
    create_context.assert_called_once_with(cafile=expected_bundle)
    assert request_mock.call_args.kwargs["verify"] is create_context.return_value
