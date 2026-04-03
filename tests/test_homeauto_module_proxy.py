import homeauto
from unittest.mock import patch


def test_module_proxy_patch_restores_core_attr():
    original = homeauto.core.ASR
    with patch('homeauto.ASR') as mocked_asr:
        assert homeauto.core.ASR is mocked_asr
    assert homeauto.core.ASR is original
