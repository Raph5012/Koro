"""How much to trust a website, by topic. Primary and authoritative sources come first in the evidence."""
from __future__ import annotations

from urllib.parse import urlparse

MUSIC = {"musicbrainz.org": 10, "open.spotify.com": 9, "music.apple.com": 9, "tidal.com": 8, "billboard.com": 8,
         "xxlmag.com": 8, "pitchfork.com": 7, "rollingstone.com": 7, "complex.com": 7, "allmusic.com": 7,
         "hotnewhiphop.com": 6, "hiphopdx.com": 6, "rap-up.com": 6, "genius.com": 6, "discogs.com": 6,
         "en.wikipedia.org": 6, "uproxx.com": 6, "thefader.com": 6, "stereogum.com": 6}
NEWS = {"reuters.com": 10, "apnews.com": 10, "bloomberg.com": 9, "cnbc.com": 9, "wsj.com": 9, "ft.com": 9,
        "bbc.com": 8, "bbc.co.uk": 8, "nytimes.com": 8, "marketwatch.com": 8, "economist.com": 8,
        "theguardian.com": 7, "finance.yahoo.com": 7, "cnn.com": 7, "npr.org": 7, "axios.com": 7,
        "barrons.com": 8, "investopedia.com": 6, "en.wikipedia.org": 6}
OFFICIAL = {"federalreserve.gov": 10, "sec.gov": 10, "ecb.europa.eu": 10, "imf.org": 9, "who.int": 9,
            "britannica.com": 7, "en.wikipedia.org": 6}
LOW = {"pinterest.com": 1, "quora.com": 2, "facebook.com": 1, "instagram.com": 2, "tiktok.com": 1, "x.com": 2,
       "twitter.com": 2, "reddit.com": 3, "youtube.com": 3, "fandom.com": 2, "lyrics.com": 3, "soundcloud.com": 3}


def domain(url: str) -> str:
    host = urlparse(url).netloc.lower().split(":")[0]
    return host.removeprefix("www.").removeprefix("m.")


def authority(url: str, intent: str = "general") -> int:
    """0-10. Unknown sites get 4; official domains (.gov, .edu) get a boost."""
    d = domain(url)
    tables = [OFFICIAL, LOW] + ([MUSIC] if intent == "music" else []) + ([NEWS] if intent in ("news", "finance") else [])
    tables += [NEWS, MUSIC]
    for table in tables:
        for site, score in table.items():
            if d == site or d.endswith("." + site):
                return score
    if d.endswith(".gov") or d.endswith(".gov.uk") or d.endswith(".europa.eu"):
        return 8
    if d.endswith(".edu"):
        return 7
    return 4
