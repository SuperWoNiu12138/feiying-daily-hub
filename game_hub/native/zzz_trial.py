"""One-use continuation of a recorded single-battle calibration budget."""
import json
import re

from .session import Attention


def validate_reference(mode, trial_id):
    if ((mode in ('remaining','recover')) != (trial_id is not None) or
            (trial_id is not None and (not isinstance(trial_id,str) or not re.fullmatch('[0-9a-f]{32}',trial_id)))):
        raise ValueError('剩余预算校准必须且只能引用一次有效单场校准编号')


def load_trial(store, trial_id, profile_id, config, *, mode='remaining'):
    source=store.run(trial_id,internal=True)
    snapshot=source['snapshot']
    if (source['profile_id']!=profile_id or source['status'] not in ('succeeded','needs_attention') or
            snapshot.get('zzz_material_check')!=('remaining' if mode=='recover' else 'single') or snapshot.get('config')!=config):
        raise ValueError('原单场校准配置或状态不一致，未新建电量预算')
    path=store.directory/'native-runs'/trial_id/'zzz-material-result.json'
    if not path.is_file():
        raise ValueError('原单场校准没有战斗证据，未继续')
    proof=json.loads(path.read_text(encoding='utf-8'))
    battles=proof.get('battles',[])
    initial=proof.get('initial_available')
    if mode=='recover':
        valid=(len(battles)>0 and all(b.get('state')=='returned' for b in battles[:-1]) and
               battles[-1].get('state') in ('attacking','settlement') and
               all(b.get('cost')==60 and type(b.get('before')) is int for b in battles) and
               type(proof.get('prior_initial_available')) is int and proof.get('prior_completed')==1)
    else:
        valid=(len(battles)==1 and battles[0].get('state') in ('settlement','returned') and
               battles[0].get('cost')==60 and battles[0].get('before') in (initial,initial+1))
    if (proof.get('stage')!='zzz:skill:heating-test' or type(initial) is not int or initial<60 or not valid):
        raise ValueError('原单场校准未取得唯一成功结算证据，未继续')
    if proof.get('continuation_run'):
        raise ValueError('此单场校准的剩余预算已经领取；不自动重试或重新计数')
    return path,proof


def claim_trial(trial, run_id):
    path,proof=trial
    current=json.loads(path.read_text(encoding='utf-8'))
    if current!=proof or current.get('continuation_run'):
        raise Attention('校准预算已被其他任务领取，未重复开始')
    proof={**proof,'continuation_run':run_id}
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(path)
    return {**proof,'source_run':path.parent.name}
