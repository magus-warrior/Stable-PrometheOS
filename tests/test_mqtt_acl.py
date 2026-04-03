from homeauto.core.mqtt_topics import build_device_acl, is_topic_allowed


def test_device_acl_allows_publish_for_own_topic():
    acl = build_device_acl('esp1')
    assert is_topic_allowed(acl, action='publish', topic='devices/esp1/telemetry') is True


def test_device_acl_denies_cross_device_subscribe_by_default():
    acl = build_device_acl('esp1')
    assert is_topic_allowed(acl, action='subscribe', topic='devices/esp2/cmd') is False
