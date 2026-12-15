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
import uuid

from soar_sdk.abstract import SOARClient
from soar_sdk.exceptions import ActionFailure
from soar_sdk.logging import info

from ..asset import Asset
from ..client import search_network


__test__ = False


def test_connectivity(soar: SOARClient, asset: Asset) -> None:
    ssid = str(uuid.uuid4())[:8]
    # The SDK writes info-level progress to persistent SOAR action history.
    info(f"Querying a randomly generated SSID name: {ssid} to test connectivity")
    try:
        search_network(asset, {"ssid": ssid, "resultsPerPage": 1})
    except ActionFailure:
        info("Test Connectivity Failed")
        raise
    info("Test Connectivity Passed")
