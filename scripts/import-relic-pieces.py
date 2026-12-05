"""Rebuild the independent Chinese relic-name lookup from the pinned catalog."""
import hashlib
import json
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REVISION='dbe8cdfcfb0bf657b9fe1cf92d5537f118ccb487'
URL=f'https://raw.githubusercontent.com/Mar-7th/StarRailRes/{REVISION}/index_new/cn/relics.json'
EXPECTED='ebfa41fe62a3665e0b6673941b7d58defa8c309a517b094c521cf8ef59926951'


def main():
    raw=urllib.request.urlopen(URL,timeout=40).read()
    if hashlib.sha256(raw).hexdigest()!=EXPECTED:
        raise ValueError('Pinned relic data checksum mismatch; output unchanged')
    items=json.loads(raw)
    dest=ROOT/'assets/native/catalog/starrail-pieces.json'
    sets=json.loads((dest.parent/'starrail.json').read_text(encoding='utf8'))['sets']
    names={x['id']:x['value'] for x in sets}
    slots={'HEAD':'头部','HAND':'手部','BODY':'躯干','FOOT':'脚部','NECK':'位面球','OBJECT':'连结绳'}
    pieces={}
    for item in items.values():
        if item['set_id'] in names:
            value={'set':names[item['set_id']],'slot':slots[item['type']]}
            if item['name'] in pieces and pieces[item['name']]!=value:
                raise ValueError('Ambiguous relic piece name')
            pieces[item['name']]=value
    result={'source':{'repository':'https://github.com/Mar-7th/StarRailRes','revision':REVISION,
                      'path':'index_new/cn/relics.json','sha256':EXPECTED},'pieces':pieces}
    temporary=dest.with_suffix('.tmp')
    temporary.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    temporary.replace(dest)
    print('Relic piece names:',len(pieces))


if __name__=='__main__':
    main()
