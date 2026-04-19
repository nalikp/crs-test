"""Plausible fake payloads for the three ticket types."""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone

DEBRIS_CLASSES = ["vegetative", "c_and_d", "mixed", "white_goods", "electronics"]
HAZARD_TYPES = ["leaner", "hanger", "uprooted_stump"]
LOCATION_TYPES = ["public_row", "private_property"]
ZONES = [f"Zone {c}" for c in "ABCDEF"]


def iso_now() -> str:
    return datetime.now(tz=timezone.utc).isoformat().replace("+00:00", "Z")


def device_ticket_number(prefix: str, counter: int) -> str:
    return f"{prefix}-DEV-{counter:04d}"


def gps_near(lat: float = 27.3, lon: float = -82.5) -> tuple[float, float]:
    return (
        lat + random.uniform(-0.25, 0.25),
        lon + random.uniform(-0.25, 0.25),
    )


def make_load_ticket(counter: int, truck_id: str | None = None) -> dict:
    lat, lon = gps_near()
    return {
        "clientId": str(uuid.uuid4()),
        "operation": "create_ticket",
        "type": "load",
        "data": {
            "deviceTicketNumber": device_ticket_number("LD", counter),
            "truckId": truck_id,
            "debrisClassification": random.choice(DEBRIS_CLASSES),
            "zone": random.choice(ZONES),
            "gpsLatitude": lat,
            "gpsLongitude": lon,
            "status": "in_transit",
        },
        "createdAtDevice": iso_now(),
    }


def make_disposal_ticket(counter: int, truck_id: str | None, load_ticket_id: str | None) -> dict:
    lat, lon = gps_near()
    return {
        "clientId": str(uuid.uuid4()),
        "operation": "create_ticket",
        "type": "disposal",
        "data": {
            "deviceTicketNumber": device_ticket_number("DS", counter),
            "truckId": truck_id,
            "loadTicketId": load_ticket_id,
            "calloutPercentage": random.choice([70, 75, 80, 85, 90, 95, 100]),
            "calloutUnit": "percent",
            "gpsLatitude": lat,
            "gpsLongitude": lon,
            "isLostReceipt": False,
        },
        "createdAtDevice": iso_now(),
    }


def make_lhs_ticket(counter: int) -> dict:
    lat, lon = gps_near()
    return {
        "clientId": str(uuid.uuid4()),
        "operation": "create_ticket",
        "type": "lhs",
        "data": {
            "deviceTicketNumber": device_ticket_number("LH", counter),
            "hazardType": random.choice(HAZARD_TYPES),
            "locationType": random.choice(LOCATION_TYPES),
            "diameterInches": round(random.uniform(4, 36), 1),
            "leanAngleDegrees": random.randint(15, 75),
            "posesImmediateThreat": random.random() < 0.3,
            "leaningGreaterThan30": random.random() < 0.5,
            "zone": random.choice(ZONES),
            "gpsLatitude": lat,
            "gpsLongitude": lon,
        },
        "createdAtDevice": iso_now(),
    }
