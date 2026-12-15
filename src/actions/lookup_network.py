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
from pydantic import ConfigDict, field_validator
from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Param, Params

from ..asset import Asset
from ..client import search_network


MAX_COMMERCIAL_PAGE_SIZE = 1000


class LookupNetworkParams(Params):
    name: str = Param(description="SSID", primary=True, cef_types=["ssid"])
    max_results: int = Param(
        description="Max results per page (default 100, maximum 100 for standard API and 1000 for COMMAPI)",
        default=100,
        required=False,
    )
    page_token: str | None = Param(
        description="Page Token (Should be empty to get the 1st page)",
        primary=True,
        cef_types=["page token"],
        default=None,
    )

    @field_validator("page_token", mode="before")
    @classmethod
    def accept_legacy_numeric_cursor(cls, value: object) -> object:
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
        return value


class VendorOutput(ActionOutput):
    def model_dump(self, **kwargs):
        # The legacy app omits absent vendor fields rather than adding nulls.
        kwargs.setdefault("exclude_unset", True)
        return super().model_dump(**kwargs)


class LookupNetworkOutput(VendorOutput):
    model_config = ConfigDict(extra="allow")

    ssid: str = OutputField(
        cef_types=["ssid"], example_values=["foobar"], column_name="Ssid"
    )
    encryption: str = OutputField(example_values=["wpa2"], column_name="Encryption")
    city: str = OutputField(column_name="City")
    region: str = OutputField(
        example_values=["u041cu043eu0441u043au0432u0430"], column_name="Region"
    )
    country: str = OutputField(example_values=["RU"], column_name="Country")
    bcninterval: float = OutputField(example_values=[0])
    channel: float = OutputField(example_values=[1])
    comment: str
    dhcp: str = OutputField(example_values=["?"])
    firsttime: str = OutputField(example_values=["2013-12-13T11:00:00.000Z"])
    freenet: str = OutputField(example_values=["?"])
    housenumber: str
    postalcode: str = OutputField(example_values=["78758"])
    lasttime: str = OutputField(example_values=["2013-12-13T01:00:00.000Z"])
    lastupdt: str = OutputField(example_values=["2013-12-12T23:00:00.000Z"])
    name: str
    netid: str = OutputField(example_values=["14:DA:E9:80:F0:8C"])
    paynet: str = OutputField(example_values=["?"])
    qos: float = OutputField(example_values=[0])
    road: str
    transid: str = OutputField(example_values=["20131213-00000"])
    trilat: float = OutputField(example_values=[55.728405])
    trilong: float = OutputField(example_values=[37.41586685])
    type: str = OutputField(example_values=["infra"])
    userfound: bool = OutputField(example_values=[True, False])
    wep: str = OutputField(example_values=["2"])
    frequency: int | None = OutputField(example_values=[2412])
    rcois: str | None = OutputField(example_values=["506F9A"])


class LookupNetworkSummary(VendorOutput):
    first: float = OutputField(example_values=[1])
    last: float = OutputField(example_values=[5])
    next_page_token: str | None = OutputField(
        cef_types=["page token"], example_values=["85872166"]
    )
    result_count: float = OutputField(example_values=[5])
    total_results: float = OutputField(example_values=[5])


def failed_lookup(params: LookupNetworkParams, message: str) -> ActionResult:
    result = ActionResult(False, message, param=params.model_dump(exclude_none=True))
    result.set_summary({"total_results": 0})
    return result


def lookup_network(params: LookupNetworkParams, soar: SOARClient, asset: Asset):
    if not 1 <= params.max_results <= MAX_COMMERCIAL_PAGE_SIZE:
        return failed_lookup(
            params, f"max_results must be between 1 and {MAX_COMMERCIAL_PAGE_SIZE}"
        )

    query = {"ssid": params.name, "resultsPerPage": params.max_results}
    if params.page_token is not None:
        query["searchAfter"] = params.page_token
    try:
        response = search_network(asset, query)
    except ActionFailure as exc:
        return failed_lookup(params, exc.message)

    results = response.get("results", [])
    if not isinstance(results, list):
        return failed_lookup(
            params, "Invalid WiGLE response: results must be an array of objects"
        )

    summary = {"total_results": response.get("totalResults", 0)}
    cursor = response.get("searchAfter")
    if cursor is None:
        cursor = response.get("search_after")
    if cursor is not None:
        summary["next_page_token"] = str(cursor)
    for source, target in [
        ("first", "first"),
        ("last", "last"),
        ("resultCount", "result_count"),
    ]:
        if source in response:
            summary[target] = response[source]
    output = [
        LookupNetworkOutput.model_construct(**item)
        for item in results
        if isinstance(item, dict)
    ]
    if len(output) != len(results):
        result = failed_lookup(
            params, "Invalid WiGLE response: results must be an array of objects"
        )
        result.set_summary(summary)
        for item in output:
            result.add_data(item.model_dump(by_alias=True))
        return result

    soar.set_summary(LookupNetworkSummary.model_construct(**summary))
    soar.set_message(
        ", ".join(
            f"{key.replace('_', ' ').capitalize()}: {value}"
            for key, value in summary.items()
        )
    )
    return output
