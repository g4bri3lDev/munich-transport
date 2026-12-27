from __future__ import annotations

from munich_transport.models import StationDirectionOption
from munich_transport.schedules import departure_transport_types
from munich_transport.types import DEFAULT_DEPARTURE_TRANSPORT_TYPES


def option(schedule_kind: str, line_label: str = "X") -> StationDirectionOption:
    return StationDirectionOption(
        id=f"{schedule_kind}:{line_label}:H",
        schedule_kind=schedule_kind,
        line_label=line_label,
        direction_key="H",
        directions=("Somewhere",),
        raw_directions=(),
        schedule_codes=(),
    )


def test_catalog_kinds_map_to_transport_types() -> None:
    assert departure_transport_types([option("SUBWAY", "U3")]) == ("UBAHN", "BUS")


def test_rail_and_tram_lines_add_buses_for_replacement_services() -> None:
    # MVG lists replacement services as buses with the replaced line's label.
    assert departure_transport_types([option("TRAM", "19")]) == ("TRAM", "BUS")
    assert departure_transport_types([option("SBAHN", "S2")]) == ("SBAHN", "BUS")
    assert departure_transport_types([option("BAHN", "RB48")]) == ("BUS", "BAHN")


def test_bus_lines_request_types_used_by_mvg() -> None:
    assert departure_transport_types([option("BUS", "52")]) == ("BUS",)
    assert departure_transport_types([option("REGIONAL_BUS", "X206")]) == (
        "BUS",
        "REGIONAL_BUS",
    )
    assert departure_transport_types([option("REGIONAL_BUS", "X900")]) == (
        "BUS",
        "REGIONAL_BUS",
    )
    assert departure_transport_types(
        [option("BUS", "52"), option("REGIONAL_BUS", "X900")]
    ) == ("BUS", "REGIONAL_BUS")


def test_night_lines_are_buses_or_trams() -> None:
    assert departure_transport_types([option("NIGHT_LINE", "N19")]) == (
        "TRAM",
        "BUS",
    )


def test_replacement_service_options_are_buses() -> None:
    assert departure_transport_types([option("SEV", "SEV S2")]) == ("BUS",)


def test_types_follow_mvg_order_once_each() -> None:
    assert departure_transport_types(
        [option("BUS"), option("SBAHN"), option("UBAHN"), option("SUBWAY")]
    ) == ("UBAHN", "SBAHN", "BUS")


def test_unknown_kind_or_no_options_requests_every_type() -> None:
    assert (
        departure_transport_types([option("UBAHN"), option("FERRY")])
        == DEFAULT_DEPARTURE_TRANSPORT_TYPES
    )
    assert departure_transport_types([]) == DEFAULT_DEPARTURE_TRANSPORT_TYPES
