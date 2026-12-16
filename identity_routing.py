"""Indexing-only routing for previously approved film identity merges.

Search redirects deliberately prefer live source identities. New indexing must
instead respect an approved retirement, even if the source was recreated.
"""
import logging
from index import film_id
from normalize import normalize

log = logging.getLogger(__name__)

def final_target(key, links, manual, locks):
    """Return terminal ID, or None for a cyclic, null or overlong chain."""
    visited = set()
    current = key
    for _ in range(32):
        if current in visited:
            return None
        visited.add(current)
        if current in manual:
            return manual[current]
        if current in locks or current not in links:
            return current
        current = links[current]
        if not isinstance(current, str) or not current:
            return None
    return None

async def resolve_parsed_identity(ctx, title, year):
    key = film_id(normalize(title), year)
    manual = ctx.title_routes
    locks = ctx.title_locks
    links = getattr(ctx, "retired_index_links", {})
    target = final_target(key, links, manual, locks)
    if target is None:
        log.warning("Unresolved retirement for film %s; preserving parsed identity", key)
        return key, title, year
    if target in locks:
        return target, *locks[target]
    if target != key:
        row = await ctx.store.get_film(target)
        if row and row.get("n", 0) > 0:
            return target, row["title"], row["year"]
        log.warning("Retired film %s has no live destination; preserving parsed identity", key)
        return key, title, year
    return key, title, year
