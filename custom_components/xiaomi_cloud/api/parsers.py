"""Pure response parsers and request builders."""

import json
import math
import time
from typing import Any

from .coordinates import select_location
from .exceptions import SharedMemberError
from .models import DeviceState, SharedState


def device_status_params(
    device: dict[str, Any], sync_mode: int, timestamp: int
) -> dict[str, Any]:
    """Build query parameters for a Find Device v3 status request."""
    return {
        "ts": timestamp,
        "targetUserId": device["userId"],
        "targetFid": device["fid"],
        "syncMode": sync_mode,
    }


def noise_command_params(
    device: dict[str, Any], identifier: str
) -> dict[str, Any] | None:
    """Build the current Find Device play-sound command for a component."""
    component = next(
        (
            item
            for item in device.get("componentList", [])
            if item.get("did") == identifier or device.get("fid") == identifier
        ),
        None,
    )
    if component is None or 6 not in component.get("supportCmds", []):
        return None
    return {
        "targetUserId": device["userId"],
        "targetFid": device["fid"],
        "targetComponentId": component["componentId"],
        "commandType": 6,
    }


def lost_command_params(
    device: dict[str, Any],
    identifier: str,
    *,
    phone: str,
    content: str,
    notify: bool,
) -> dict[str, Any] | None:
    """Build the current Find Device lost-mode command for a component."""
    component = next(
        (
            item
            for item in device.get("componentList", [])
            if item.get("did") == identifier or device.get("fid") == identifier
        ),
        None,
    )
    if component is None or 32 not in component.get("supportCmds", []):
        return None
    return {
        "targetUserId": device["userId"],
        "targetFid": device["fid"],
        "targetComponentId": component["componentId"],
        "commandType": 32,
        "lostPhone": phone,
        "lostContent": content,
        "foundNotify": "enable" if notify else "disable",
    }


def model_name(device: dict[str, Any]) -> str:
    """Return the localized model name from a v3 device record."""
    component_models = device.get("componentModelInfo", {})
    model_info = next(iter(component_models.values()), {})
    names = model_info.get("modelName", {})
    value = names.get("zhCN") or names.get("defaultName")
    if value:
        try:
            return json.loads(value)["modelName"]
        except KeyError, TypeError, json.JSONDecodeError:
            pass
    return device.get("deviceType", "Xiaomi device")


def component(device: dict[str, Any]) -> dict[str, Any] | None:
    """Return the first component that supports location."""
    components = device.get("componentList", [])
    return next(
        (item for item in components if item.get("locationList")),
        components[0] if components else None,
    )


def normalize_device(device: dict[str, Any]) -> dict[str, Any] | None:
    """Convert a v3 device record to the integration entity data contract."""
    device_component = component(device)
    if not device_component:
        return None

    locations = device_component.get("locationList", [])
    if not locations:
        return None

    location = locations[0]
    transformed = location.get("gpsInfoTransformed", [])
    if not transformed:
        return None

    return {
        "fid": device["fid"],
        "target_user_id": device["userId"],
        "imei": device_component.get("did", device["fid"]),
        "model": model_name(device),
        "version": "",
        "status": device.get("status"),
        "locations": transformed,
        "power": device_component.get("batteryInfo", {}).get("level", 0),
        "phone": 0,
        "updated_at": location.get("clientUpdateTime", 0),
        "is_locating": device.get("isLocating", False),
    }


def entity_data(device: dict[str, Any], coordinate_type: str) -> DeviceState | None:
    """Convert normalized v3 data into the tracker entity contract."""
    normalized = normalize_device(device)
    if not normalized:
        return None

    location = select_location(normalized["locations"], coordinate_type)
    if location is None:
        return None
    latitude, longitude = location["latitude"], location["longitude"]
    reported_type = location["coordinateType"]

    device_component = component(device)
    battery_info = device_component.get("batteryInfo", {}) if device_component else {}
    lost_mode_info = device.get("lostModeInfo", {}) or {}
    offline_find_info = device.get("offlineFindInfo", {}) or {}
    wipe_info = device.get("wipeInfo", {}) or {}

    return {
        "device_lat": latitude,
        "device_accuracy": int(location.get("accuracy", 0)),
        "device_lon": longitude,
        "coordinate_type": reported_type,
        "device_power": normalized["power"],
        "device_phone": normalized["phone"],
        "address": location.get("address", ""),
        "address_component": location.get("addressComponent", ""),
        "source_type": location.get("sourceType", ""),
        "charging": battery_info.get("charging", False),
        "device_location_update_time": time.strftime(
            "%Y-%m-%d %H:%M:%S",
            time.localtime(normalized["updated_at"] / 1000),
        ),
        "imei": normalized["imei"],
        "fid": normalized["fid"],
        "target_user_id": normalized["target_user_id"],
        "model": normalized["model"],
        "version": normalized["version"],
        "status": normalized["status"],
        "lost_mode": lost_mode_info.get("status", "disable"),
        "offline_find": offline_find_info.get("status", "disable"),
        "wipe": wipe_info.get("status", "disable"),
        "share_location": device.get("shareLocation", False),
        "support_sms": device.get("supportSms", False),
    }


def shared_list_params(token, timestamp: int) -> dict[str, Any]:
    """Build a shared-member page request (the initial token is zero)."""
    return {"ts": timestamp, "token": token}


def shared_status_params(member_id: str, sync_mode: int, timestamp: int):
    """Build a member request without introducing an IMEI or FID."""
    return {"ts": timestamp, "targetUserId": member_id, "syncMode": sync_mode}


def shared_response(response: Any, *, listing: bool = False) -> dict:
    """Unwrap Xiaomi's business envelope, accepting only expected bare data."""
    if not isinstance(response, dict):
        raise SharedMemberError("Invalid shared-member response")
    if "code" in response:
        if type(response["code"]) is not int or response["code"] != 0:
            raise SharedMemberError("Shared-member request rejected", response["code"])
        data = response.get("data")
    else:
        data = response
    if not isinstance(data, dict):
        raise SharedMemberError("Missing shared-member data")
    if listing:
        if not isinstance(data.get("userList"), list) or not isinstance(
            data.get("hasMore"), bool
        ):
            raise SharedMemberError("Invalid shared-member page")
        if data["hasMore"] and not isinstance(data.get("nextToken"), (str, int)):
            raise SharedMemberError("Missing shared-member cursor")
        for member in data["userList"]:
            _validate_shared_member(member)
    else:
        _validate_shared_member(data)
    return data


def _validate_shared_member(member):
    """Missing permissions must not turn a malformed response into withdrawal."""
    shared_member_id(member)
    permission = member.get("sharePermission")
    if not isinstance(permission, dict) or not isinstance(
        permission.get("statusFromOther"), str
    ):
        raise SharedMemberError("Missing shared-member permission")
    if "locationList" in member and not isinstance(member["locationList"], list):
        raise SharedMemberError("Invalid shared-member locations")


def shared_member_id(member: Any) -> str:
    """Require the stable identity in userInfo, never nickname or account ID."""
    info = member.get("userInfo") if isinstance(member, dict) else None
    identity = info.get("userId") if isinstance(info, dict) else None
    if (
        isinstance(identity, bool)
        or not isinstance(identity, (str, int))
        or not str(identity)
    ):
        raise SharedMemberError("Missing shared-member identity")
    return str(identity)


def shared_entity_data(member: dict, coordinate_type: str) -> SharedState:
    """Normalize shared data with explicit permissions and declared coordinates."""
    permission = member.get("sharePermission")
    if not isinstance(permission, dict):
        permission = {}
    status = permission.get("statusFromOther")
    result = {
        "member_id": shared_member_id(member),
        "name": member["userInfo"].get("nickname") or "Xiaomi shared member",
        "authorized": status == "on",
        "revoked": status == "off",
        "available": status == "on",
    }
    if status != "on":
        return result
    candidates = []
    locations = member.get("locationList")
    if not isinstance(locations, list):
        locations = []
    for item in locations:
        if not isinstance(item, dict):
            continue
        transformed = item.get("gpsInfoTransformed")
        if not isinstance(transformed, list):
            continue
        for location in transformed:
            if not isinstance(location, dict):
                continue
            candidates.append((location, item.get("clientUpdateTime")))
    location = select_location([loc for loc, _ in candidates], coordinate_type)
    if location is None:
        return result
    # 查找原始候选的时间戳；坐标转换后的副本不会改变接口数据。
    original = select_location_with_timestamp(candidates, coordinate_type)
    timestamp = original[1]
    latitude, longitude = location["latitude"], location["longitude"]
    reported = location["coordinateType"]
    accuracy = location.get("accuracy")
    if (
        isinstance(accuracy, bool)
        or not isinstance(accuracy, (int, float))
        or not math.isfinite(accuracy)
        or accuracy < 0
    ):
        accuracy = None
    result.update(
        device_lat=latitude,
        device_lon=longitude,
        coordinate_type=reported,
        device_accuracy=accuracy,
        address=location.get("address"),
    )
    if (
        isinstance(timestamp, (int, float))
        and not isinstance(timestamp, bool)
        and math.isfinite(timestamp)
        and timestamp >= 0
    ):
        result["updated_at"] = timestamp
        try:
            result["device_location_update_time"] = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(timestamp / 1000)
            )
        except OverflowError, OSError, ValueError:
            pass
    return result


def select_location_with_timestamp(candidates, coordinate_type):
    for loc, timestamp in candidates:
        selected = select_location([loc], coordinate_type)
        preferred = select_location([item for item, _ in candidates], coordinate_type)
        if selected == preferred and selected is not None:
            return loc, timestamp
    return None, None


def todo_records(records):
    """Index valid nondeleted raw records without losing rich content or ETags."""
    if not isinstance(records, list):
        raise ValueError("Invalid todo records")
    result = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Invalid todo record")
        if record.get("status") == "deleted":
            continue
        entity = (record.get("contentJson") or {}).get("entity") or {}
        uid = str(record.get("id") or entity.get("syncId") or "")
        if uid and (entity.get("plainText") or entity.get("content")):
            result[uid] = record
    return result
