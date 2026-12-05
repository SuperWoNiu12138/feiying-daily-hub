import argparse
import multiprocessing
from pathlib import Path

import uvicorn

from .app import create_app


def main():
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="本机游戏日常管理平台")
    parser.add_argument("--port", type=int, default=17321)
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    uvicorn.run(create_app(args.data_dir), host="127.0.0.1", port=args.port, workers=1)


if __name__ == "__main__":
    main()
