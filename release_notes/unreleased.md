**Unreleased**

* Converted the WiGLE app to the Splunk SOAR SDK.
* **Breaking change** — Requires Splunk SOAR 7.0.0 or later with Python 3.13 or 3.15. Python 3.9 is no longer supported.
* **Breaking change** — `lookup network` now returns `action_result.summary.next_page_token` as an opaque string. Pass it directly to `page_token` and update playbooks that treat it as a number.
* Added the `make request` (`make_request`) action for authenticated GET requests to supported WiGLE API endpoints.
* `lookup network` rejects `max_results` outside 1–1000 before sending a request.
* An empty HTTP 200 response now fails connectivity and lookup. A lookup page with malformed rows also reports failure and retains any valid rows and page metadata.
