from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast

import pytest

from munich_transport import client as client_module
from munich_transport.client import MunichTransportClient
from munich_transport.directions import DirectionDataset
from munich_transport.exceptions import ApiError
from munich_transport.types import JsonValue

NO_TIMETABLE = DirectionDataset(feed_version="test", valid_until=None)
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def departure(
    minutes: float,
    *,
    label: str = "U6",
    destination: str = "Klinikum Großhadern",
    delay: float = 0,
) -> JsonValue:
    planned = NOW + timedelta(minutes=minutes)
    realtime = planned + timedelta(minutes=delay)
    return {
        "plannedDepartureTime": int(planned.timestamp() * 1000),
        "realtimeDepartureTime": int(realtime.timestamp() * 1000),
        "realtime": True,
        "transportType": "UBAHN",
        "label": label,
        "network": "swm",
        "destination": destination,
        "cancelled": False,
        "messages": [],
        "infos": [],
        "stationGlobalId": "de:09162:50",
        "stopPointGlobalId": "de:09162:50:1:1",
        "lineId": f"swm:{label}",
    }


def page(*minutes: float) -> list[JsonValue]:
    return [departure(minute) for minute in minutes]


class FakeTransport:
    """Answer each request with the next response, raising it if it is an error."""

    def __init__(self, *responses: object) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, str] | None] = []

    async def get_json(
        self, path: str, *, params: dict[str, str] | None = None
    ) -> JsonValue:
        self.calls.append(params)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return cast(JsonValue, response)


@pytest.fixture(autouse=True)
def frozen_now(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "_utcnow", lambda: NOW)


def offsets(transport: FakeTransport) -> list[str | None]:
    return [(params or {}).get("offsetInMinutes") for params in transport.calls]


async def test_one_request_when_the_first_page_reaches_far_enough() -> None:
    first = [*page(1, 3, 5, 20), departure(3, label="U3")]
    transport = FakeTransport(first)
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until("de:09162:50", NOW + timedelta(minutes=10))

    assert offsets(transport) == [None]
    assert list(window.departures) == await MunichTransportClient(
        FakeTransport(first), direction_dataset=NO_TIMETABLE
    ).departures("de:09162:50")
    assert window.complete_until == NOW + timedelta(minutes=18)
    assert window.error is None


async def test_pages_on_from_where_each_page_is_complete() -> None:
    transport = FakeTransport(
        page(1, 4, 8, 12),
        page(10, 12, 15, 19, 24),
        page(22, 24, 30, 35),
    )
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until("de:09162:50", NOW + timedelta(minutes=30))

    # Each page is complete to 2 minutes before its last departure, which
    # is where the next one starts, so the pages overlap.
    assert offsets(transport) == [None, "10", "22"]
    assert [d.planned_departure for d in window.departures] == [
        NOW + timedelta(minutes=m) for m in (1, 4, 8, 12, 10, 15, 19, 24, 22, 30, 35)
    ]
    assert window.complete_until == NOW + timedelta(minutes=33)


async def test_measures_reach_by_planned_time() -> None:
    late = departure(6, delay=30)
    transport = FakeTransport([*page(1, 3), late, *page(8)], page(6, 9, 14))
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until("de:09162:50", NOW + timedelta(minutes=10))

    # A delayed departure leaving at minute 36 says nothing about whether
    # on-time departures before then are included.
    assert offsets(transport) == [None, "6"]
    assert window.complete_until == NOW + timedelta(minutes=12)


async def test_ignores_departures_hours_past_the_rest() -> None:
    transport = FakeTransport(page(1, 5, 10, 190, 195), page(8, 12, 16))
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until("de:09162:50", NOW + timedelta(minutes=12))

    assert offsets(transport) == [None, "8"]
    assert window.complete_until == NOW + timedelta(minutes=14)


async def test_stops_at_the_request_limit() -> None:
    transport = FakeTransport(page(1, 6), page(4, 9), page(7, 12))
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until(
        "de:09162:50", NOW + timedelta(minutes=60), max_requests=3
    )

    assert offsets(transport) == [None, "4", "7"]
    assert window.complete_until == NOW + timedelta(minutes=10)


async def test_stops_when_a_page_reaches_no_further() -> None:
    transport = FakeTransport(page(1, 6), page(4, 5))
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until("de:09162:50", NOW + timedelta(minutes=60))

    assert offsets(transport) == [None, "4"]
    assert window.complete_until == NOW + timedelta(minutes=4)


async def test_stops_at_an_empty_page() -> None:
    transport = FakeTransport(page(1, 6), [])
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until("de:09162:50", NOW + timedelta(minutes=60))

    assert offsets(transport) == [None, "4"]
    assert len(window.departures) == 2
    assert window.complete_until == NOW + timedelta(minutes=4)


async def test_no_departures_at_all() -> None:
    transport = FakeTransport([])
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until("de:09162:50", NOW + timedelta(minutes=60))

    assert window.departures == ()
    assert window.complete_until is None


async def test_keeps_the_pages_it_has_when_a_later_request_fails() -> None:
    error = ApiError(429, "Too Many Requests", retry_after=30)
    transport = FakeTransport(page(1, 6), error)
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    window = await client.departures_until("de:09162:50", NOW + timedelta(minutes=60))

    assert len(window.departures) == 2
    assert window.complete_until == NOW + timedelta(minutes=4)
    assert window.error is error


async def test_raises_when_the_first_request_fails() -> None:
    transport = FakeTransport(ApiError(503, "Service Unavailable"))
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    with pytest.raises(ApiError):
        await client.departures_until("de:09162:50", NOW + timedelta(minutes=60))


async def test_passes_transport_types_to_every_page() -> None:
    transport = FakeTransport(page(1, 6), page(4, 30))
    client = MunichTransportClient(transport, direction_dataset=NO_TIMETABLE)

    await client.departures_until(
        "de:09162:50", NOW + timedelta(minutes=20), transport_types=("UBAHN",)
    )

    assert {(params or {})["transportTypes"] for params in transport.calls} == {"UBAHN"}
