"""Gives the dashboards the card that comes with the integration."""

from hashlib import sha256
from pathlib import Path
from typing import Final

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

CARD: Final = Path(__file__).parent / "frontend" / "saj-as1-card.js"


async def async_setup_card(hass: HomeAssistant) -> None:
    """Serve the card and have every dashboard load it.

    There is nothing for the user to add under the resources of the dashboards. The
    address changes with the contents, so that no browser goes on using an old copy.
    """
    if "frontend" not in hass.config.components:
        return
    contents = await hass.async_add_executor_job(CARD.read_bytes)
    version = sha256(contents).hexdigest()[:12]
    url = f"/{DOMAIN}/{CARD.stem}-{version}.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(url, str(CARD), cache_headers=True)]
    )
    add_extra_js_url(hass, url)
