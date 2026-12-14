"""Zero-Docker local fallback server for running load tests against isolated SQLite."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def build_app(db_url: str, data_dir: Path):
    settings = Settings(
        app_env='local',
        database_url=db_url,
        data_dir=data_dir,
        demo_mode=False,
        session_cookie_secure=False,
        ai_mode='local',
        embedding_mode='local',
        vision_enabled=False,
        chat_email_enabled=False,
        origins=[
            'http://127.0.0.1:8080',
            'http://localhost:8080',
            'http://127.0.0.1:8000',
            'http://localhost:8000',
        ],
    )
    return create_app(settings)


def main():
    parser = argparse.ArgumentParser(description='Run isolated local Yandu server for load testing')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument(
        '--database-url',
        default=f'sqlite:///{(ROOT / "loadtest/data/stress.db").resolve()}',
    )
    parser.add_argument('--data-dir', default=str((ROOT / 'loadtest/data/app_data').resolve()))
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    app = build_app(args.database_url, data_dir)
    uvicorn.run(app, host=args.host, port=args.port, log_level='warning')


if __name__ == '__main__':
    main()
