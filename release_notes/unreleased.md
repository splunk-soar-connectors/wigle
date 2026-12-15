**Unreleased**

* Converted the WiGLE app to the Splunk SOAR SDK.
* **Breaking change** — Requires Splunk SOAR 7.0.0 or later with Python 3.13 or 3.15. Python 3.9 is no longer supported.
* **Breaking change** — The `lookup network` output `action_result.summary.next_page_token` changes from numeric to string. Map it directly to the next `lookup network` action's `page_token` input. Remove numeric conversions or comparisons on the token. Previously saved integer tokens are still accepted as inputs.
* Added the `make request` (`make_request`) action for authenticated WiGLE API requests, including JSON and form writes, multipart uploads from SOAR vault IDs, and JSON, text, or empty responses.
* `lookup network` rejects `max_results` outside 1–1000 before sending a request.
* An empty HTTP 200 response now fails connectivity and lookup. A lookup page with malformed rows also reports failure and retains any valid rows and page metadata.
