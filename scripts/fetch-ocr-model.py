"""Download the pinned PP-OCRv6 medium model into assets/native/model/ocr and verify SHA-256.

The model (~138 MB) is not stored in git. Already-present files that match are kept.
Usage: python scripts/fetch-ocr-model.py
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

COMMIT = 'dabcd4681ac990dc4361de26416d986abd80e4aa'
BASE = f'https://raw.githubusercontent.com/MaaXYZ/MaaCommonAssets/{COMMIT}/OCR/ppocr_v6/medium/'
FILES = {
    'det.onnx': 'c00c8d4681bb8370b10510ba3501f36f0ccd4b1a3b84aa3e7d80c61d8c1c8a36',
    'rec.onnx': '365178802c4a5e1d7219a01d3696fbe41e968475dea9a473e9f57be2b6ef1c09',
    'keys.txt': 'b5f2bfe2bdd9448429e3e82b51c789775d9b42f2403d082b00662eb77e401c5d',
}
TARGET = Path(__file__).resolve().parents[1] / 'assets' / 'native' / 'model' / 'ocr'


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    TARGET.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        path = TARGET / name
        if path.is_file() and sha256(path) == expected:
            print('ok', name)
            continue
        partial = path.with_suffix(path.suffix + '.part')
        print('download', name, flush=True)
        urllib.request.urlretrieve(BASE + name, partial)
        actual = sha256(partial)
        if actual != expected:
            partial.unlink()
            sys.exit(f'{name}: sha256 {actual} != {expected}')
        partial.replace(path)
        print('ok', name)


if __name__ == '__main__':
    main()
