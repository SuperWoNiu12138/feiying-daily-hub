from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from game_hub.native.session import ASSETS, Attention, Word
from game_hub.native.zzz_disc import DiscPort


def port_with(image):
    port=object.__new__(DiscPort)
    port.s=SimpleNamespace(image=image)
    return port


def blank():
    rng=np.random.default_rng(1)
    return rng.integers(20,60,(1080,1920,3),dtype=np.uint8)


def paste(image,name,x,y):
    template=cv2.imread(str(ASSETS/'image'/(name+'.png')))
    image[y:y+template.shape[0],x:x+template.shape[1]]=template
    return image


@pytest.mark.parametrize('name',['zzz_preset_remielle','zzz_preset_remielle_dark','zzz_preset_remielle_seashade'])
@pytest.mark.parametrize('x',[153,968])
def test_remi_in_first_slot_of_either_card_column_is_found(name,x):
    hit=port_with(paste(blank(),name,x,500)).remi_first_slot()
    assert hit and abs(hit[1]-x)<=2 and abs(hit[0]-500)<=2


def test_remi_in_other_slots_or_absent_is_not_a_hit():
    assert port_with(paste(blank(),'zzz_preset_remielle',470,500)).remi_first_slot() is None
    assert port_with(blank()).remi_first_slot() is None


def test_topmost_remi_card_wins():
    image=paste(paste(blank(),'zzz_preset_remielle',153,700),'zzz_preset_remielle',968,300)
    assert port_with(image).remi_first_slot()[0]==300


def test_no_remi_preset_escapes_and_stops_without_selecting():
    image=blank()
    port=port_with(image)
    port.s.evidence=Mock();port.s.key=Mock();port.s.swipe=Mock();port.s.sleep=Mock();port.s.click=Mock()
    port.u=SimpleNamespace(click=Mock(),wait=Mock(),read=Mock())
    with pytest.raises(Attention,match='没有1号位是蕾米埃尔'):
        port.choose_remi_team()
    port.s.key.assert_called_once_with(0x1B)
    port.s.click.assert_not_called()
    assert port.s.swipe.call_count==0 or port.s.swipe.call_count<=1


def test_found_remi_preset_selects_card_then_confirms_only_when_enabled():
    image=paste(blank(),'zzz_preset_remielle',968,500)
    port=port_with(image)
    port.s.evidence=Mock();port.s.key=Mock();port.s.swipe=Mock();port.s.sleep=Mock();port.s.click=Mock()
    port.u=SimpleNamespace(click=Mock(),wait=Mock(),read=Mock())
    with pytest.raises(Attention,match='预备出战未变为可用'):
        port.choose_remi_team()
    card=port.s.click.call_args.args[0]
    assert 1200<=card.box[0]+card.box[2]/2<=1320 and abs(card.box[1]+card.box[3]/2-437)<=3
    port.u.click.reset_mock()
    image[1010:1050,1680:1790]=255
    port.choose_remi_team()
    port.u.click.assert_called_with('预备出战',(1600,990,1880,1070))
