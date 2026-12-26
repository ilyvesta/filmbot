"""Indexing-only routing for previously approved film identity merges.

Search redirects deliberately prefer live source identities. New indexing must
instead respect an approved retirement, even if the source was recreated.
"""
import logging
from index import film_id
from normalize import normalize
from film_rules import reviewed_year_alias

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
    # Only a reviewed, exact alternate-year identity; explicit admin routes,
    # locks and retirement records take precedence. Do not create a destination.
    if target == key and key not in manual and key not in locks and key not in links:
        alias = reviewed_year_alias(title, year)
        if alias:
            canonical = film_id(normalize(alias[0]), alias[1])
            if canonical not in manual and canonical not in locks and canonical not in links:
                row = await ctx.store.get_film(canonical)
                if (row and row.get("n", 0) > 0 and normalize(row.get("title")) == normalize(alias[0])
                        and row.get("year") == alias[1]):
                    return canonical, row["title"], row["year"]
    if target in locks:
        return target, *locks[target]
    if target != key:
        row = await ctx.store.get_film(target)
        if row and row.get("n", 0) > 0:
            return target, row["title"], row["year"]
        log.warning("Retired film %s has no live destination; preserving parsed identity", key)
        return key, title, year
    return key, title, year
