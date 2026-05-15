"""Auto-updater via GitHub Releases."""
from .github_updater import (
    GitHubUpdater, UpdateInfo, check_for_updates,
    apply_update, current_version)

__all__ = [
    'GitHubUpdater', 'UpdateInfo',
    'check_for_updates', 'apply_update', 'current_version',
]
