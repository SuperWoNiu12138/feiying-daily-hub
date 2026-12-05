from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub import external_process


def test_frozen_foreign_launch_clears_and_restores_dll_directory_even_on_failure(monkeypatch):
    import ctypes
    calls=[]
    def previous(size, buffer): buffer.value=r'C:\Hub\_internal';return len(buffer.value)
    api=SimpleNamespace(GetDllDirectoryW=Mock(side_effect=previous),
                        SetDllDirectoryW=Mock(side_effect=lambda value:calls.append(value) or True))
    monkeypatch.setattr(external_process.sys,'frozen',True,raising=False)
    monkeypatch.setattr(ctypes,'WinDLL',lambda *a,**k:api)
    def launch(*a,**k):
        assert calls[-1] is None
        raise OSError('fixture launch error')
    monkeypatch.setattr(external_process.subprocess,'Popen',launch)
    with pytest.raises(OSError,match='fixture'):
        external_process.popen(['MaaEnd.exe'])
    assert calls==[None,r'C:\Hub\_internal']
