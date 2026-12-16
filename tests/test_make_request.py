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
from email import policy
from email.parser import BytesParser
from unittest.mock import Mock
from urllib.parse import parse_qs

import httpx2
import pytest
from soar_sdk.models.vault_attachment import VaultAttachment

from src.actions import make_request
from src.app import app
from src.asset import Asset

make_request_action = app.actions_manager.get_action("make_request")


@pytest.fixture
def http(monkeypatch):
    monkeypatch.setattr(
        app,
        "_asset",
        Asset(api_name="name", api_token="token"),
        raising=False,
    )
    soar = Mock()
    handler = Mock(return_value=httpx2.Response(200, json={"success": True}))
    opened = []
    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:

        def stream(method, url, *, verify, **kwargs):
            assert verify is True
            opened.extend(value[1] for value in kwargs.get("files", {}).values())
            return client.stream(method, url, **kwargs)

        monkeypatch.setattr(make_request.httpx2, "stream", stream)
        yield soar, handler, opened


def invoke(http, *, method="POST", endpoint="/api/v3/upload", body=None, headers=None):
    params = make_request.WiGLERequestParams(
        http_method=method,
        endpoint=endpoint,
        **(
            {"body": json.dumps(body) if isinstance(body, (dict, list)) else body}
            if body is not None
            else {}
        ),
        **({"headers": json.dumps(headers)} if headers is not None else {}),
    )
    make_request_action(params, soar=http[0])
    return app.actions_manager.get_results()[-1]


@pytest.mark.parametrize("body", [{"allow": True}, [1, "value"], "null"])
@pytest.mark.parametrize(
    "content_type",
    [None, "application/json; charset=utf-8", "application/merge-patch+json"],
)
def test_json_write(http, body, content_type):
    headers = (
        {"Content-Type": content_type, "X-Request-ID": "test"} if content_type else None
    )
    result = invoke(
        http,
        method="PUT",
        endpoint="/api/v2/profile/allowCommercial",
        body=body,
        headers=headers,
    )
    assert result.get_status() is True
    request = http[1].call_args.args[0]
    assert request.method == "PUT"
    assert json.loads(request.content) == (None if body == "null" else body)
    assert request.headers["Content-Type"] == (content_type or "application/json")
    if headers:
        assert request.headers["X-Request-ID"] == "test"
    assert request.headers["Authorization"] == "Basic bmFtZTp0b2tlbg=="


@pytest.mark.parametrize(
    "body",
    [
        {
            "netid": "00:11:22:33:44:55",
            "comment": ["café & x+", "second"],
            "omit": None,
        },
        "netid=00%3A11%3A22%3A33%3A44%3A55&comment=caf%C3%A9+%26+x%2B&comment=second",
    ],
)
def test_form_write(http, body):
    result = invoke(
        http,
        endpoint="/api/v2/network/comment",
        body=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert result.get_status() is True
    request = http[1].call_args.args[0]
    assert request.method == "POST"
    assert parse_qs(request.content.decode()) == {
        "netid": ["00:11:22:33:44:55"],
        "comment": ["café & x+", "second"],
    }


@pytest.mark.parametrize("endpoint", ["/api/v3/upload", "/api/v2/file/upload"])
def test_vault_multipart_upload(http, tmp_path, endpoint):
    path = tmp_path / "scan.csv"
    content = b"WigleWifi-1.4\nSSID,MAC\ncafe,00:11:22:33:44:55\n\xff"
    path.write_bytes(content)
    attachment = VaultAttachment.model_construct(
        path=str(path), name="scan.csv", mime_type="text/csv"
    )
    http[0].vault.get_attachment.return_value = [attachment]
    result = invoke(
        http,
        endpoint=endpoint,
        body={
            "files": {"file": "a" * 40},
            "data": {"donate": True, "tag": ["one", "two"]},
        },
        headers={"Content-Type": "multipart/form-data; boundary=wrong"},
    )
    assert result.get_status() is True
    http[0].vault.get_attachment.assert_called_once_with(vault_id="a" * 40)
    request = http[1].call_args.args[0]
    assert "boundary=wrong" not in request.headers["Content-Type"]
    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode()
        + request.content
    )
    parts = list(message.iter_parts())
    assert [
        (p.get_param("name", header="content-disposition"), p.get_payload(decode=True))
        for p in parts
    ] == [
        ("donate", b"true"),
        ("tag", b"one"),
        ("tag", b"two"),
        ("file", content),
    ]
    assert parts[-1].get_filename() == "scan.csv"
    assert parts[-1].get_content_type() == "text/csv"
    assert len(http[2]) == 1
    assert http[2][0].closed


@pytest.mark.parametrize(
    "failure", ["missing", "lookup", "open", "later_file", "transport", "http"]
)
def test_upload_failures_close_files_and_return_safe_errors(http, tmp_path, failure):
    path = tmp_path / "file.bin"
    path.write_bytes(b"test")
    attachment = VaultAttachment.model_construct(
        path=str(path), name="file.bin", mime_type=None
    )
    vault = http[0].vault.get_attachment
    vault.return_value = [attachment]
    files = {"file": "a" * 40}
    if failure == "missing":
        vault.return_value = []
    elif failure == "lookup":
        vault.side_effect = RuntimeError("private-vault-error")
    elif failure == "open":
        path.unlink()
    elif failure == "later_file":
        files["second"] = "b" * 40
        vault.side_effect = [[attachment], []]
    elif failure == "transport":
        http[1].side_effect = httpx2.ReadTimeout("private-transport-error")
    elif failure == "http":
        http[1].return_value = httpx2.Response(403, text="private-vendor-error")
    opened = []
    original_open = VaultAttachment.open
    # Track even files opened before a later vault lookup fails.
    with pytest.MonkeyPatch.context() as patch:

        def tracked_open(self, mode="r"):
            file = original_open(self, mode)
            opened.append(file)
            return file

        patch.setattr(VaultAttachment, "open", tracked_open)
        result = invoke(
            http, body={"files": files}, headers={"Content-Type": "multipart/form-data"}
        )
    assert result.get_status() is False
    assert "Traceback" not in result.get_message()
    assert "private-" not in result.get_message()
    assert str(path) not in result.get_message()
    assert all(file.closed for file in opened)
    if failure in {"missing", "lookup", "open", "later_file"}:
        http[1].assert_not_called()
    if failure in {"later_file", "transport", "http"}:
        assert opened


@pytest.mark.parametrize(
    "body,headers,error",
    [
        ("{", {}, "valid JSON"),
        ('{"number":NaN}', {}, "valid JSON"),
        ('{"number":Infinity}', {}, "valid JSON"),
        (
            {"files": {}},
            {"Content-Type": "multipart/form-data"},
            "map field names to 40-character hexadecimal vault IDs",
        ),
        (
            {"files": {"file": {"path": "/tmp/not-a-vault-file"}}},
            {"Content-Type": "multipart/form-data"},
            "vault IDs",
        ),
        ({"files": {"file": ""}}, {"Content-Type": "multipart/form-data"}, "vault IDs"),
        (
            {"files": {"file": "invalid"}},
            {"Content-Type": "multipart/form-data"},
            "hexadecimal vault IDs",
        ),
        (
            {"files": {"file": "a" * 40}, "data": []},
            {"Content-Type": "multipart/form-data"},
            "data must be a JSON object",
        ),
        (
            {"files": {"file": "a" * 40}, "path": "/tmp/file"},
            {"Content-Type": "multipart/form-data"},
            "accepts files and optional data",
        ),
        (
            {"files": {"file": "a" * 40}, "data": {"nested": {}}},
            {"Content-Type": "multipart/form-data"},
            "scalars",
        ),
        (
            {"nested": {}},
            {"Content-Type": "application/x-www-form-urlencoded"},
            "scalars",
        ),
        ({}, {"Content-Type": 42}, "valid string values"),
        ({}, {"X-Header": "value\r\ninjected: value"}, "valid string values"),
    ],
)
def test_invalid_write_does_not_send_or_read_vault(http, body, headers, error):
    result = invoke(http, body=body, headers=headers)
    assert result.get_status() is False
    assert error in result.get_message()
    http[1].assert_not_called()
    http[0].vault.get_attachment.assert_not_called()


@pytest.mark.parametrize("failure", ["invalid_json", "too_large", "read_timeout"])
def test_write_preserves_acknowledgement_when_response_read_fails(
    http, monkeypatch, failure
):
    class UnreadableBody(httpx2.SyncByteStream):
        def __iter__(self):
            raise httpx2.ReadTimeout("private-read-error")

    if failure == "read_timeout":
        http[1].return_value = httpx2.Response(201, stream=UnreadableBody())
    else:
        if failure == "too_large":
            monkeypatch.setattr(make_request, "MAX_RESPONSE_BYTES", 2)
        http[1].return_value = httpx2.Response(
            201, content=b"bad body", headers={"Content-Type": "application/json"}
        )

    result = invoke(http, endpoint="/api/v2/network/comment", body={"comment": "test"})

    assert result.get_status() is False
    assert "HTTP 201" in result.get_message()
    assert (
        "Check WiGLE for the operation result before retrying" in result.get_message()
    )
    assert "private-read-error" not in result.get_message()
    http[1].assert_called_once()


@pytest.mark.parametrize(
    "header",
    ["Authorization", "aUtHoRiZaTiOn", "Host", "Content-Length", "Transfer-Encoding"],
)
def test_managed_headers_cannot_be_overridden(http, header):
    result = invoke(http, body={}, headers={header: "value"})
    assert result.get_status() is False
    assert "managed by the client" in result.get_message()
    http[1].assert_not_called()


@pytest.mark.parametrize(
    "method", ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
)
def test_generic_methods_and_empty_success(http, method):
    http[1].return_value = httpx2.Response(204)
    result = invoke(http, method=method, endpoint="/api/v2/group/groupMembers")
    assert result.get_status() is True
    assert result.get_data() == [{"status_code": 204, "response_body": ""}]
    assert http[1].call_args.args[0].method == method


@pytest.mark.parametrize(
    "content_type,text",
    [
        ("text/plain", "done"),
        ("application/vnd.google-earth.kml+xml", "<kml>café</kml>"),
    ],
)
def test_text_response(http, content_type, text):
    http[1].return_value = httpx2.Response(
        200, text=text, headers={"Content-Type": content_type}
    )
    result = invoke(http, method="GET", endpoint="/api/v2/file/kml/123")
    assert result.get_status() is True
    assert result.get_data()[0]["response_body"] == text


def test_raw_text_write(http):
    result = invoke(http, body="plain text", headers={"Content-Type": "text/plain"})
    assert result.get_status() is True
    assert http[1].call_args.args[0].content == b"plain text"


@pytest.mark.parametrize("headers", ["{", "[]"])
def test_invalid_header_json_does_not_send(http, headers):
    params = make_request.WiGLERequestParams(
        http_method="POST", endpoint="/api/v3/upload", headers=headers
    )
    assert make_request_action(params, soar=http[0]) is False
    result = app.actions_manager.get_results()[-1]
    assert "headers must be a JSON object" in result.get_message()
    http[1].assert_not_called()


def test_multiple_vault_files_without_extra_form_fields(http, tmp_path):
    attachments = []
    for name in ["first.csv", "second.csv"]:
        path = tmp_path / name
        path.write_text(name)
        attachments.append(
            [VaultAttachment.model_construct(path=str(path), name=name, mime_type=None)]
        )
    http[0].vault.get_attachment.side_effect = attachments
    result = invoke(
        http,
        body={"files": {"first": "a" * 40, "second": "b" * 40}},
        headers={"Content-Type": "multipart/form-data"},
    )
    assert result.get_status() is True
    request = http[1].call_args.args[0]
    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode()
        + request.content
    )
    parts = list(message.iter_parts())
    assert [part.get_filename() for part in parts] == ["first.csv", "second.csv"]
    assert [part.get_payload(decode=True) for part in parts] == [
        b"first.csv",
        b"second.csv",
    ]
    assert all(part.get_content_type() == "application/octet-stream" for part in parts)
    assert len(http[2]) == 2
    assert all(file.closed for file in http[2])
