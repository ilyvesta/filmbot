"""Small, validated FilmBot-specific parser rules; stored in existing settings."""
import re


def clean_rules(raw):
    raw = raw if isinstance(raw, dict) else {}
    def words(key):
        values = raw.get(key, [])
        if not isinstance(values, list):
            return []
        return list(dict.fromkeys(v.lower() for v in values[:100] if isinstance(v, str) and re.fullmatch(r'[a-zA-Z0-9]{1,40}', v)))
    exceptions = {}
    entries = raw.get('exceptions')
    if isinstance(entries, list):
        entries = {e['filename']: [e.get('title'), e.get('year')] for e in entries[:100] if isinstance(e, dict) and isinstance(e.get('filename'), str)}
    if isinstance(entries, dict):
        for k, v in list(entries.items())[:100]:
            if isinstance(k, str) and 0 < len(k) <= 512 and isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and 0 < len(v[0]) <= 160 and (v[1] is None or type(v[1]) is int and 1888 <= v[1] <= 2100):
                exceptions[k] = v
    return {'markers': words('markers'), 'disabled': words('disabled'), 'exceptions': exceptions}


def active_markers(raw):
    r = clean_rules(raw)
    return set(r['markers']) - set(r['disabled']), set(r['disabled'])


def title_exception(raw, rules):
    return clean_rules(rules)['exceptions'].get(raw.strip().casefold())


def stored_rules(raw):
    r = clean_rules(raw)
    r['exceptions'] = [{'filename': k, 'title': v[0], 'year': v[1]} for k, v in r['exceptions'].items()]
    return r


# Verified alternate release-region year; never generalize to adjacent years.
# AFI Movie Club identifies this film as 2008; AFI Catalog documents its 2009 US release.
def reviewed_year_alias(title, year):
    from normalize import normalize
    if year == 2009 and normalize(title) == "the hurt locker":
        return "The Hurt Locker", 2008
    return None


# Explicit alternate titles reviewed against dated existing film identities.
# Do not generalize numeric sequels, Roman numerals, or missing articles.
_EXACT_DATED_ALIASES = {
    ("dragon ball evolution",2009):"Dragonball Evolution",
    # Five independently verified provider-ID aliases, with dated video evidence.
    ("forrestgump",1994):"Forrest Gump",
    ("one flew over the cuckoo s nest",1975):"One Flew Over The Cuckoos Nest",
    ("x menthe last stand",2006):"X Men The Last Stand",
    ("x mendays of future past",2014):"X-Men Days of Future Past",
    ("om operation mole",2026):"O M-Operation Mole",
    ("the matrix 1",1999):"The Matrix",
    ("matrix 1 the matrix",1999):"The Matrix",
    ("the matrix 2",2003):"The Matrix Reloaded",
    ("the matrix 2 reloaded",2003):"The Matrix Reloaded",
    ("the matrix 3",2003):"The Matrix Revolutions",
    ("the matrix 3 revolution",2003):"The Matrix Revolutions",
    ("the matrix 3 revolutions",2003):"The Matrix Revolutions",
    ("the matrix 4 resurrections",2021):"The Matrix Resurrections",
    ("the matrix resurrections movie collectionx",2021):"The Matrix Resurrections",
    ("back to future",1985):"Back to the Future",
    ("back to the future 1",1985):"Back to the Future",
    ("back to the future ii",1989):"Back to the Future Part II",
    ("back to the future 2",1989):"Back to the Future Part II",
    ("back to the future part2",1989):"Back to the Future Part II",
    ("back to the future part 2",1989):"Back to the Future Part II",
    ("back to future part ii",1989):"Back to the Future Part II",
    ("back to the future iii",1990):"Back to the Future Part III",
    ("back to the future 3",1990):"Back to the Future Part III",
    ("back to the future part 3",1990):"Back to the Future Part III",
    ("gladiator 2",2024):"Gladiator II",
    ("the lord of rings the fellowship of the ring",2001):"The Lord of the Rings: The Fellowship of the Ring",
    ("the lord of the rings fellowship of the ring",2001):"The Lord of the Rings: The Fellowship of the Ring",
    ("tlotr the fellowship of the ring",2001):"The Lord of the Rings: The Fellowship of the Ring",
    ("the lords of rings fellowship of ring",2001):"The Lord of the Rings: The Fellowship of the Ring",
}

def reviewed_title_alias(title, year):
    from normalize import normalize
    return _EXACT_DATED_ALIASES.get((normalize(title),year))
