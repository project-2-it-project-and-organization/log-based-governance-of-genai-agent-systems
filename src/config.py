import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


def required_setting(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Missing required setting: {name}")
    return value


def project_path_setting(name: str) -> Path:
    path = Path(required_setting(name))
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path
