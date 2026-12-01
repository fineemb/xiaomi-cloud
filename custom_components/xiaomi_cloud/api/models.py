"""Account credentials and normalized state contracts."""

from dataclasses import dataclass, field
from typing import Any, TypedDict


@dataclass(frozen=True)
class Credentials:
    service_token: str | None = field(default=None, repr=False)
    user_id: str | None = field(default=None, repr=False)
    cookies: str = field(default="", repr=False)


class DeviceState(TypedDict, total=False):
    imei: str
    fid: str
    model: str
    target_user_id: str
    version: str
    status: str | None
    device_phone: int
    address: str | None
    address_component: str
    source_type: str
    charging: bool
    lost_mode: str
    offline_find: str
    wipe: str
    share_location: bool
    support_sms: bool
    device_lat: float
    device_lon: float
    device_accuracy: float | None
    coordinate_type: str
    device_power: int
    device_location_update_time: str


class SharedState(DeviceState, total=False):
    member_id: str
    name: str
    authorized: bool
    revoked: bool
    available: bool
    updated_at: float


RawJSON = dict[str, Any]
