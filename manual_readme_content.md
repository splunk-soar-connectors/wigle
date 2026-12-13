### Make request

Use this action to make authenticated GET requests against the supported WiGLE API endpoints with the asset's API Name and API Token. Supply the relative API path in `endpoint` and the query separately in `query_parameters` as a JSON object or a URL query string. For example, use `/api/v2/network/search` with `{"ssid":"Example","resultsPerPage":1}`. The action returns the HTTP status and JSON response body.

Supported paths include:

- Network searches, details, and geocoding under `/api/v2/network`.
- Bluetooth search and detail under `/api/v2/bluetooth`.
- Cellular search and MCC/MNC codes under `/api/v2/cell`.
- Country, region, site, and general statistics under `/api/v2/stats`.
- `/api/v3/density/wifi`, `/api/v3/cellChannel/{type}`, and Wi-Fi, Bluetooth, and cellular detail paths under `/api/v3/detail`.

Replace path placeholders with actual values. TLS verification is always enabled. Leave the request body empty. The action sets `Accept: application/json` and uses the asset credentials. The default timeout is 30 seconds and accepts values from 1 to 120 seconds. Successful response bodies are limited to 5 MiB.
