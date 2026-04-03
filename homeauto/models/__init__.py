"""Database models exposed for backward compatibility.

This package splits individual models into submodules (device, user, access,
message).  Importing from ``homeauto.models`` continues to work as before.
"""

from ..extensions import db

# Re-export device related models
from .device import (
    Interface,
    Device,
    Category,
    Setting,
    Timer,
    Lock,
    device_category,
)

# Re-export user models
from .user import Role, User

# Re-export access control models
from .access import (
    DeviceAccess,
    UserDeviceAccess,
    AccessSchedule,
    AccessLevel,
    accesslevel_device,
)

# Re-export message models
from .message import MessageTemplate, Message
from .ip_trigger import IpTrigger, Profile, IpTriggerProfileAction

__all__ = [
    'db',
    'Interface',
    'Device',
    'Category',
    'Setting',
    'Timer',
    'Lock',
    'device_category',
    'Role',
    'User',
    'DeviceAccess',
    'UserDeviceAccess',
    'AccessSchedule',
    'AccessLevel',
    'accesslevel_device',
    'MessageTemplate',
    'Message',
    'IpTrigger',
    'Profile',
    'IpTriggerProfileAction',
]
