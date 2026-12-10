import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

# The plugin's settings, read from .env or the environment.
#
# Required, no default:
#   GOVERNANCEKIT_BASE_URL         where the GovernanceKit server is
#   GK_ADMIN_SECRET                its admin password. The server reads the same
#                                  variable, so one line in .env serves both
#
# Optional, used when not set:
DEFAULTS = {
    # GovernanceKit's built-in admin is always called "admin"
    "GOVERNANCEKIT_ADMIN_USERNAME": "admin",
    # The rules to enforce
    "GOVERNANCEKIT_MODEL_PATH": "dependencies/governancekit/scenarios/mp.decl",
    "GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS": "10",
}


# The setting's value from .env or the environment, else its default.
# Raises if it has neither.
def setting(name: str) -> str:
    value = os.getenv(name) or DEFAULTS.get(name)
    if not value:
        raise ValueError(f"Missing required setting: {name}")
    return value


# A path setting. Relative paths are relative to the project root.
def project_path_setting(name: str) -> Path:
    path = Path(setting(name))
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path
