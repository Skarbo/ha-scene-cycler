"""Serve the Scene Cycler dashboard card and load it on every frontend page."""

import hashlib
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig

CARD_FILE = Path(__file__).parent / "frontend" / "scene-cycler-card.js"
CARD_URL = "/scene_cycler/scene-cycler-card.js"


def card_version(path=None):
    """Short content hash; it changes whenever the card file changes."""
    return hashlib.sha256((path or CARD_FILE).read_bytes()).hexdigest()[:12]


async def async_register_card(hass):
    """Serve the card with long-lived cache headers and a content-versioned URL.

    Called once from async_setup. The ?v= query changes with the file, so browsers
    fetch the new card after an update and restart instead of using a cached copy.
    """
    version = await hass.async_add_executor_job(card_version)
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(CARD_FILE), True)])
    add_extra_js_url(hass, f"{CARD_URL}?v={version}")
