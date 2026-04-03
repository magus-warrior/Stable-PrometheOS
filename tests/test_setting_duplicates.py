import homeauto


def test_save_cfg_ignores_reserved_setting_keys():
    homeauto.SETTINGS["sequences"] = []
    homeauto.SETTINGS["sequence_groups"] = []
    assert homeauto.save_cfg()
    del homeauto.SETTINGS["sequences"]
    del homeauto.SETTINGS["sequence_groups"]
