"""Application identity and GitHub release settings."""
from __future__ import annotations

import os

APP_NAME = "ZapretGUI"
APP_TITLE = "ZapretGUI"
# Bump this before publishing a GitHub release.  Tags should be like "v0.2.0"
# or "0.2.0"; the updater compares numeric parts.
APP_VERSION = "0.1.0"

# GitHub repository that hosts ZapretGUI releases (owner/repo).
# Set this after creating the repository.  It can also be overridden at
# runtime with the ZAPRETGUI_REPO environment variable or picked up from the
# local git remote when running from a git clone.
APP_REPO = "Cha3er/ZapretGUI"

# Upstream project (Zapret itself).
ZAPRET_REPO = "Flowseal/zapret-discord-youtube"


def repo_override() -> str | None:
    value = os.environ.get("ZAPRETGUI_REPO", "").strip()
    return value or None
