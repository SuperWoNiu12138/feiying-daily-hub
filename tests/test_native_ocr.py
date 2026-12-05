"""Exercises the installed OCR runtime on a synthetic image, never a game."""
import time

import pytest

from game_hub.native.session import ASSETS, Session


@pytest.mark.skipif(not __import__('pathlib').Path('C:/Windows/Fonts/msyh.ttc').is_file(), reason='needs the Microsoft YaHei font')
def test_independent_ocr_reads_synthetic_claim_screen(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    import numpy as np
    from maa.controller import CustomController
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.toolkit import Toolkit

    image=Image.new('RGB',(1920,1080),'#202734')
    draw=ImageDraw.Draw(image)
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',52)
    draw.text((160,120),'邮件',font=font,fill='white')
    draw.text((1200,850),'全部领取',font=font,fill='white')
    fixture=tmp_path/'claim.png'; image.save(fixture)
    Toolkit.init_option(tmp_path,{'logging':False,'save_draw':False})
    session=Session.__new__(Session)
    session.stopping=lambda:False
    session.readonly=True
    session.deadline=time.monotonic()+60
    session.directory=tmp_path
    session.resource=Resource()
    assert session.resource.post_bundle(ASSETS).wait().succeeded
    class ImageController(CustomController):
        def connect(self): return True
        def request_uuid(self): return 'synthetic-image-only'
        def get_features(self): return 0
        def screencap(self): return np.array(image)[:, :, ::-1].copy()

    def forbid_input(*args, **kwargs):
        pytest.fail('OCR fixture must never receive input')

    for name in ['click','swipe','touch_down','touch_move','touch_up','click_key','input_text','key_down','key_up','start_app','stop_app']:
        setattr(ImageController,name,forbid_input)
    session.controller=ImageController()
    session.controller.set_screenshot_target_long_side(1920)  # as Session.__init__ does
    assert session.controller.post_connection().wait().succeeded
    session.tasker=Tasker()
    assert session.tasker.bind(session.resource,session.controller)
    session.image=None
    try:
        words=session.read()
        assert any('邮件' in w.text for w in words)
        assert any('全部领取' in w.text for w in words)
        with pytest.raises(ValueError,match='只读'):
            session.click(words[0])
    finally:
        session.close()
