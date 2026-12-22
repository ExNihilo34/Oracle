"""Live information (Oracle 3.4): the weather, the time anywhere, places nearby, directions,
exchange rates, market prices, scores and headlines, straight from free public services, and
where the user is.

A model that only has a web search answers "what's the weather?" with whatever a search
engine's result page happens to say, when it is allowed to search at all. These modules ask
the services that publish the facts and hand the model the numbers:

* ``oracle.live.net``: the one ``Fetcher`` every request goes through (pacing, limits, rests,
  a short memory), and ``LiveError``.
* ``oracle.live.geo``: words to places and back, where this PC is, and the ``Locator`` that
  keeps the user's place.
* ``oracle.live.weather``: the weather now and the forecast, air quality and official warnings.
* ``oracle.live.maps``: places nearby and routes (OpenStreetMap).
* ``oracle.live.transit``: buses, trains and ferries with their times (Oracle 3.6).
* ``oracle.live.gmaps``: Google Maps, only with the owner's own key (Oracle 3.6).
* ``oracle.live.money``: exchange rates, cryptocurrency and market prices.
* ``oracle.live.sports``: scores, schedules and standings.
* ``oracle.live.news``: headlines.
* ``oracle.live.region``: the country this computer is set to (no network).

``Live`` puts them together for the app. None of these services but Google Maps needs a key or
an account, and each request carries Oracle's honest User-Agent. What the model sees of all this is in
``oracle.tools.live``; nothing here writes prompt text.

Dependency rule: the modules of this package import the standard library, aiohttp,
``oracle.netguard``, ``oracle.websearch`` (the honest User-Agent) and each other; nothing in
them imports ``oracle.tools``, ``oracle.app`` or the gateway.
"""

from __future__ import annotations

from oracle.live.geo import Geo, Locator, Place
from oracle.live.maps import Maps
from oracle.live.money import Money
from oracle.live.net import Fetcher, LiveError
from oracle.live.news import News
from oracle.live.region import pc_region
from oracle.live.sports import Sports
from oracle.live.transit import Transit
from oracle.live.weather import WeatherService

__all__ = ["Fetcher", "Geo", "Live", "LiveError", "Locator", "Place", "pc_region"]


class Live:
    """Every live service on one ``Fetcher``: what the app keeps for the whole PC.

    ``fetcher`` is for tests (a ``Fetcher`` whose network is made up)."""

    def __init__(self, fetcher: Fetcher | None = None) -> None:
        self.net = fetcher or Fetcher()
        self.geo = Geo(self.net)
        self.weather = WeatherService(self.net)
        self.maps = Maps(self.net)
        self.transit = Transit(self.net)
        self.money = Money(self.net)
        self.sports = Sports(self.net)
        self.news = News(self.net)

    async def close(self) -> None:
        await self.net.close()
