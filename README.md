# WiGLE

Publisher: Splunk <br>
Connector Version: 2.0.10 <br>
Product Vendor: WiGLE <br>
Product Name: WiGLE <br>
Minimum Product Version: 7.0.0

This app integrates with the WiGLE service to implement investigative actions

### Make request

Use this action to call WiGLE API paths under `/api/v2/` or `/api/v3/` with the asset's API Name and API Token. Supply the relative path in `endpoint` and the query separately in `query_parameters`. The supported methods are GET, POST, PUT, PATCH, DELETE, HEAD, and OPTIONS; WiGLE determines which methods each endpoint accepts.

The action returns `status_code` and `response_body` on success. Successful JSON, text (including KML), and empty responses are supported. HTTP errors and JSON responses with `success: false` fail the action. If a write fails while reading its response, check the operation in WiGLE before retrying.

#### Query parameters

Supply a JSON object or a URL query string, for example `{"ssid":"Example","resultsPerPage":1}` or `?ssid=Example&resultsPerPage=1`. JSON values can be strings, numbers, booleans, or lists of those values. Lists produce repeated parameters, and JSON null values are omitted. Values cannot contain nested objects or nested lists. Query strings preserve repeated parameters and empty values.

#### JSON writes

The default body content type is `application/json`. Set `http_method` to PUT, `endpoint` to `/api/v2/profile/allowCommercial`, and `body` to:

```json
{"allow": true}
```

JSON objects, arrays, and scalar values are accepted. GET and HEAD requests must leave `body` empty.

#### Form writes

Set `headers` to `{"Content-Type":"application/x-www-form-urlencoded"}`. The body accepts a JSON object or URL-encoded form string. For example, POST to `/api/v2/network/comment` with:

```json
{"netid":"00:11:22:33:44:55","comment":"Investigated network"}
```

Lists produce repeated form fields, and null values are omitted. For other content types, the body is sent as text.

#### Upload a vault file

Set `http_method` to POST, `endpoint` to `/api/v3/upload` (or `/api/v2/file/upload`), and `headers` to `{"Content-Type":"multipart/form-data"}`. Supply this structure in `body`:

```json
{"files":{"file":"<vault_id>"},"data":{"donate":"true"}}
```

`files` maps multipart field names to existing 40-character hexadecimal SOAR vault IDs. WiGLE expects the file in a field named `file`. The example's `donate` field applies to `/api/v2/file/upload`; omit `data` when no extra fields are needed. Each file uses its vault filename and MIME type, falling back to `application/octet-stream` when the MIME type is absent. Multiple file fields are supported by the action when the target endpoint accepts them. The client generates the multipart boundary and closes opened files after the request.

TLS certificate verification is always enabled, and the action rejects redirects and account credential endpoints. Headers are supplied as a JSON object; `Accept` defaults to `application/json` and can be overridden. Authentication, Host, Content-Length, and Transfer-Encoding headers are managed by the client. The default timeout is 30 seconds, with an allowed range of 1–120 seconds. Successful response bodies are limited to 5 MiB.

### Configuration variables

This table lists the configuration variables required to operate WiGLE. These variables are specified when configuring a WiGLE asset in Splunk SOAR.

VARIABLE | REQUIRED | TYPE | DESCRIPTION
-------- | -------- | ---- | -----------
**api_name** | required | string | API Name |
**api_token** | required | password | API Token |

### Supported Actions

[test connectivity](#action-test-connectivity) - test connectivity <br>
[lookup network](#action-lookup-network) - Get info about a WiFi SSID <br>
[make request](#action-make-request) - Send an authenticated request to a WiGLE API endpoint, including vault file uploads.

## action: 'test connectivity'

test connectivity

Type: **test** <br>
Read only: **True**

Basic test for app.

#### Action Parameters

No parameters are required for this action

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'lookup network'

Get info about a WiFi SSID

Type: **investigate** <br>
Read only: **True**

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**name** | required | SSID | string | `ssid` |
**max_results** | optional | Max results per page (default 100, maximum 100 for standard API and 1000 for COMMAPI) | numeric | |
**page_token** | optional | Page Token (Should be empty to get the 1st page) | string | `page token` |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.name | string | `ssid` | |
action_result.parameter.max_results | numeric | | |
action_result.parameter.page_token | string | `page token` | |
action_result.data.\*.ssid | string | `ssid` | foobar |
action_result.data.\*.encryption | string | | wpa2 |
action_result.data.\*.city | string | | |
action_result.data.\*.region | string | | u041cu043eu0441u043au0432u0430 |
action_result.data.\*.country | string | | RU |
action_result.data.\*.bcninterval | numeric | | 0 |
action_result.data.\*.channel | numeric | | 1 |
action_result.data.\*.comment | string | | |
action_result.data.\*.dhcp | string | | ? |
action_result.data.\*.firsttime | string | | 2013-12-13T11:00:00.000Z |
action_result.data.\*.freenet | string | | ? |
action_result.data.\*.housenumber | string | | |
action_result.data.\*.postalcode | string | | 78758 |
action_result.data.\*.lasttime | string | | 2013-12-13T01:00:00.000Z |
action_result.data.\*.lastupdt | string | | 2013-12-12T23:00:00.000Z |
action_result.data.\*.name | string | | |
action_result.data.\*.netid | string | | 14:DA:E9:80:F0:8C |
action_result.data.\*.paynet | string | | ? |
action_result.data.\*.qos | numeric | | 0 |
action_result.data.\*.road | string | | |
action_result.data.\*.transid | string | | 20131213-00000 |
action_result.data.\*.trilat | numeric | | 55.728405 |
action_result.data.\*.trilong | numeric | | 37.41586685 |
action_result.data.\*.type | string | | infra |
action_result.data.\*.userfound | boolean | | True False |
action_result.data.\*.wep | string | | 2 |
action_result.data.\*.frequency | numeric | | 2412 |
action_result.data.\*.rcois | string | | 506F9A |
action_result.summary.first | numeric | | 1 |
action_result.summary.last | numeric | | 5 |
action_result.summary.next_page_token | string | `page token` | 85872166 |
action_result.summary.result_count | numeric | | 5 |
action_result.summary.total_results | numeric | | 5 |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'make request'

Send an authenticated request to a WiGLE API endpoint, including vault file uploads.

Type: **generic** <br>
Read only: **False**

'make request' action for the app. Used to handle arbitrary HTTP requests with the app's asset

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**http_method** | required | The HTTP method to use for the request. | string | |
**endpoint** | required | Relative WiGLE API path under /api/v2/ or /api/v3/ | string | |
**headers** | optional | Optional HTTP headers as a JSON object | string | |
**query_parameters** | optional | Parameters to append to the URL (JSON object or query string). An example is ?key=value&key2=value2 | string | |
**body** | optional | JSON, form data, or raw text. For multipart uploads, use files mapping field names to vault IDs and optional data fields. | string | |
**timeout** | optional | Timeout in seconds, from 1 to 120 (default 30) | numeric | |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.http_method | string | | |
action_result.parameter.endpoint | string | | |
action_result.parameter.headers | string | | |
action_result.parameter.query_parameters | string | | |
action_result.parameter.body | string | | |
action_result.parameter.timeout | numeric | | |
action_result.data.\*.status_code | numeric | | 200 201 204 |
action_result.data.\*.response_body | string | | {"key": "value"} |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

______________________________________________________________________

Auto-generated Splunk SOAR Connector documentation.

Copyright 2026 Splunk Inc.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and limitations under the License.
