"""Fixtures for the Home Assistant-level tests (run with tests/ha/run.sh)."""

from pathlib import Path
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # makes custom_components importable

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def no_card(hass):
    """Skip the frontend: mark its dependencies loaded and do not register the card."""
    hass.config.components.update({"http", "frontend"})
    with patch("custom_components.scene_cycler.async_register_card"):
        yield
