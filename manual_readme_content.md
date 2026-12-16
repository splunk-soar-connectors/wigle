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
