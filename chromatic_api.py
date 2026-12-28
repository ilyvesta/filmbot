"""Server-only Cinechroma adapter. Never exposes API key or raw provider data in logs."""
from __future__ import annotations

import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

BASE = "https://cinechroma.app/api/v1/"
ATTRIBUTION = "Colour data: Cinechroma"
SOURCE_URL = "https://cinechroma.app/"
MAX_BODY = 8 * 1024 * 1024
ID = re.compile(r"tt[0-9]{5,12}\Z")
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")
BARS = 240

class ProviderError(RuntimeError):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class Cinechroma:
    def __init__(self, key):
        if not key or not key.strip():
            raise ProviderError("CINECHROMA_API_KEY not configured")
        self._key = key.strip()
        self._opener = build_opener(NoRedirect())
        self.requests = 0

    def _get(self, path, params):
        request = Request(BASE + path + "?" + urlencode(params), headers={
            "x-api-key": self._key, "User-Agent": "VestaChromatic/1.0",
            "Accept": "application/json",
        })
        self.requests += 1
        try:
            with self._opener.open(request, timeout=35) as response:
                data = response.read(MAX_BODY + 1)
            if len(data) > MAX_BODY:
                raise ProviderError("Provider response too large")
            obj = json.loads(data)
        except HTTPError as exc:
            raise ProviderError(f"Cinechroma HTTP {exc.code}") from None
        except (URLError, TimeoutError, ValueError):
            raise ProviderError("Cinechroma response unavailable or invalid") from None
        if not isinstance(obj, dict):
            raise ProviderError("Unexpected Cinechroma response")
        return obj

    def list_films(self, *, max_pages=20, updated_since=None):
        films = {}
        for page in range(1, max_pages + 1):
            params={"page": page, "limit": 100, "sort": "title"}
            if updated_since:params["updatedSince"]=updated_since
            data = self._get("films", params)
            rows = data.get("films")
            if not isinstance(rows, list):
                raise ProviderError("Film list is invalid")
            for row in rows:
                if not isinstance(row, dict):
                    continue
                imdb = row.get("imdbId")
                if isinstance(imdb, str) and ID.fullmatch(imdb):
                    films[imdb] = row
            if not data.get("next"):
                return list(films.values())
        raise ProviderError("Film list exceeded configured page limit")

    def batch(self, ids, *, bars=BARS):
        ids = list(ids)
        if not 1 <= len(ids) <= 100 or not all(isinstance(i,str) and ID.fullmatch(i) for i in ids):
            raise ValueError("Expected 1–100 IMDb IDs")
        if not 32 <= bars <= 512:
            raise ValueError("Expected 32–512 colour samples")
        data = self._get("films/batch", {"ids": ",".join(ids), "bars": bars, "colours": "barcode", "order": "time", "format": "hex"})
        rows = data.get("films")
        if not isinstance(rows, list):
            raise ProviderError("Batch response is invalid")
        return [r for r in rows if isinstance(r, dict) and r.get("imdbId") in ids]


def normalize_barcode(raw):
    """Only sufficiently complete, identified chronological data enters the game."""
    if not isinstance(raw, dict):
        return None
    imdb, tmdb, title, year = (raw.get(k) for k in ("imdbId", "tmdbId", "title", "year"))
    if (not isinstance(imdb,str) or not ID.fullmatch(imdb) or type(tmdb) is not int or tmdb < 1
            or not isinstance(title,str) or not title.strip() or len(title)>250
            or type(year) is not int or not 1870 <= year <= 2100):
        return None
    barcode = raw.get("barcode")
    if not isinstance(barcode,dict):
        return None
    colors = barcode.get("colours")
    if not isinstance(colors,list) or not 32 <= len(colors) <= 512:
        return None
    good = [isinstance(c,str) and HEX.fullmatch(c) is not None for c in colors]
    if sum(good) < len(colors) * .98:
        return None
    # Fill isolated unreadable samples from nearest known colour; avoid false black bars.
    known = [i for i,v in enumerate(good) if v]
    samples = [c.lower() if valid else colors[min(known,key=lambda j:abs(i-j))].lower()
               for i,(c,valid) in enumerate(zip(colors,good))]
    if len(set(samples)) < 16:
        return None
    return {"imdb":imdb,"tmdb":tmdb,"title":title.strip(),"year":year,"colors":samples,
            "source":"https://cinechroma.app/film/"+imdb}
