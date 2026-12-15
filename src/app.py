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
from soar_sdk.app import App

from .actions import lookup_network, make_request, test_connectivity
from .asset import Asset


app = App(
    name="WiGLE",
    app_type="information",
    logo="logo_wigle.svg",
    logo_dark="logo_wigle_dark.svg",
    product_vendor="WiGLE",
    product_name="WiGLE",
    publisher="Splunk",
    appid="41a0b155-215c-435f-987a-a14c3a1b698f",
    fips_compliant=True,
    asset_cls=Asset,
)


app.test_connectivity()(test_connectivity.test_connectivity)
app.action(
    name="lookup network",
    identifier="lookup_network",
    description="Get info about a WiFi SSID",
    action_type="investigate",
    read_only=True,
    render_as="table",
    summary_type=lookup_network.LookupNetworkSummary,
    output_class=lookup_network.LookupNetworkOutput,
)(lookup_network.lookup_network)
app.make_request()(make_request.make_request)


if __name__ == "__main__":
    app.cli()
