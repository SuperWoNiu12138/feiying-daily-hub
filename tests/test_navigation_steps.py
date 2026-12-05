import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.navigation import Navigation, row_destination
from game_hub.native.session import Attention, Cancelled, Word
from game_hub.native.ui import UI


def navigation(tmp_path, *, target='zzz:fixture'):
    def evidence(name):
        # Fake evidence sink: no game screenshots or inputs in automated tests.
        (tmp_path / (name + '.png')).write_bytes(b'fixture')
    session=SimpleNamespace(directory=tmp_path, evidence=Mock(side_effect=evidence))
    ui=SimpleNamespace(s=session,log=Mock())
    return Navigation(ui,'zzz',{'value':target,'name':'目标','category':'技能材料'}),ui


def trace(nav,tmp_path):
    return json.loads((tmp_path/(nav.prefix+'.json')).read_text(encoding='utf-8'))


def test_steps_persist_running_and_verified_boundaries_and_resume_branch(tmp_path):
    nav,ui=navigation(tmp_path)
    with nav.step('guide','打开手册'):
        assert trace(nav,tmp_path)['steps'][0]['status']=='running'
    with nav.step('destination','核对目标') as record:
        record['branch']='existing-material-page'
    proof=trace(nav,tmp_path)
    assert [s['status'] for s in proof['steps']]==['succeeded','succeeded']
    assert proof['steps'][1]['branch']=='existing-material-page'
    for step in proof['steps']:
        assert (tmp_path/(step['before']+'.png')).is_file()
        assert (tmp_path/(step['after']+'.png')).is_file()
    other,_=navigation(tmp_path,target='zzz:another')
    assert other.prefix!=nav.prefix
    assert not list(tmp_path.glob('*.tmp'))


@pytest.mark.parametrize('error,status',[(Attention('未知页面'),'needs_attention'),(Cancelled(),'cancelled')])
def test_failed_step_retains_exact_error_target_and_evidence(tmp_path,error,status):
    nav,ui=navigation(tmp_path)
    with pytest.raises(type(error)) as caught:
        with nav.step('category','选择分类'):
            raise error
    assert caught.value is error
    proof=trace(nav,tmp_path)
    assert proof['target']['value']=='zzz:fixture'
    assert proof['steps'][0]['status']==status
    assert proof['steps'][0]['error_type']==type(error).__name__
    assert proof['steps'][0]['failure']


def test_evidence_failure_cannot_replace_original_error(tmp_path):
    nav,ui=navigation(tmp_path)
    original=Attention('不要吞掉的原因')
    def evidence(name):
        if name.endswith('failure'):raise OSError('disk')
    ui.s.evidence.side_effect=evidence
    with pytest.raises(Attention) as caught:
        with nav.step('entry','绑定入口'):raise original
    assert caught.value is original
    assert '原始错误' in ui.log.call_args.args[0]
    record=trace(nav,tmp_path)['steps'][0]
    assert record['status']=='needs_attention' and record['evidence_error']=='OSError'


def test_trace_does_not_claim_a_missing_screenshot_or_accept_path_step_key(tmp_path):
    nav,ui=navigation(tmp_path)
    ui.s.evidence.side_effect=None
    with nav.step('locate','只读定位'):pass
    assert trace(nav,tmp_path)['steps'][0]['before'] is None
    with pytest.raises(ValueError):
        with nav.step('../escape','非法'):pass


def test_row_binding_never_chooses_other_rows_or_ambiguous_entries():
    title=Word('代理人技能',(540,760,160,36),.99)
    intended=Word('前往',(1440,850,70,35),.99)
    wrong=Word('前往',(1440,640,70,35),.99)
    words=[title,intended,wrong]
    session=SimpleNamespace(read=lambda:words,click=Mock())
    ui=UI(session,'zzz',Mock())
    def locate():
        ui.read()
        return row_destination(ui,'代理人技能',(490,370,1250,900),'前往',(1300,1650))
    assert locate()==(title,intended)
    words.remove(intended)
    with pytest.raises(Attention,match='所在行'):locate()
    words.extend([intended,intended])
    with pytest.raises(Attention,match='唯一'):locate()
    words[:]=[title,title,intended]
    with pytest.raises(Attention,match='卡片不唯一'):locate()
    words[:]=[Word(title.text,(540,850,160,36)),intended]
    assert locate() is None  # Cropped title near footer cannot bind an entry.
    session.click.assert_not_called()
