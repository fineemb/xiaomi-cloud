'''
Author        : fineemb
Github        : https://github.com/fineemb
Description   : 
Date          : 2020-09-12 20:46:33
LastEditors   : fineemb
LastEditTime  : 2020-09-22 22:49:23
'''


"""Const file for Xiaomi Cloud."""
CONF_WAKE_ON_START = "enable_wake_on_start"
DOMAIN = "xiaomi_cloud"
COORDINATOR = "coordinator"
DATA_LISTENER = "listener"
UNDO_UPDATE_LISTENER = "undo_update_listener"
DEFAULT_SCAN_INTERVAL = 660
DEFAULT_WAKE_ON_START = False
MIN_SCAN_INTERVAL = 60
SIGNAL_STATE_UPDATED = f"{DOMAIN}.updated"
CONF_COORDINATE_TYPE = "coordinate_type"
CONF_COORDINATE_TYPE_BAIDU = "baidu"
CONF_COORDINATE_TYPE_ORIGINAL = "original"
CONF_COORDINATE_TYPE_GOOGLE = "google"
CONF_LOST_CONTENT = "lost_content"
CONF_LOST_PHONE = "lost_phone"
CONF_LOST_NOTIFY = "lost_notify"


SHARED_COORDINATOR = "shared_coordinator"
