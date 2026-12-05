"""Isolated UI test server: temporary data, no worker, port 17408. Used by `npx playwright test`."""
import shutil
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_hub.app import create_app  # noqa: E402
from game_hub.store import Store  # noqa: E402

DATA = ROOT / '.tmp' / 'e2e-all-data'
shutil.rmtree(DATA, ignore_errors=True)
Store(DATA).set_setting('onboarding_done', True)  # the first-run guide has its own spec
uvicorn.run(create_app(DATA, start_worker=False), host='127.0.0.1', port=17408, workers=1, log_level='warning')
