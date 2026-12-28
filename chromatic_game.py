"""Original daily visual film challenge; pure selection, scoring and PNG rendering."""
from __future__ import annotations

import hashlib
import random
import struct
import zlib
from datetime import date, timedelta
from math import sqrt

POINTS = 100

def _seed(*parts):
    return int.from_bytes(hashlib.sha256("|".join(map(str,parts)).encode()).digest()[:8],"big")

def profile(colors):
    """Mean RGB and average saturation for each chronological third."""
    rgb = [tuple(bytes.fromhex(c[1:])) for c in colors]
    result = []
    for i in range(3):
        segment = rgb[i*len(rgb)//3:(i+1)*len(rgb)//3]
        result.extend(sum(p[j] for p in segment)/len(segment) for j in range(3))
        result.append(sum(max(p)-min(p) for p in segment)/len(segment))
    return result

def distance(a,b):
    return sqrt(sum((x-y)**2 for x,y in zip(a,b)))

def choose_challenge(day, films, previous=()):
    """Exclude previous answers until pool exhausted; use close-colour distractors."""
    pool = sorted({f["imdb"]:f for f in films}.values(),key=lambda f:f["imdb"])
    if len(pool)<4:
        raise ValueError("At least four films are needed")
    prior = list(previous)  # newest first; when exhausted, reuse oldest first.
    unused = [f for f in pool if f["imdb"] not in set(prior)]
    if unused:
        answer = random.Random(_seed(day,"answer")).choice(unused)
    else:
        by_id = {f["imdb"]:f for f in pool}
        answer = next((by_id[i] for i in reversed(prior) if i in by_id),pool[0])
    features = profile(answer["colors"])
    candidates = [f for f in pool if f["imdb"]!=answer["imdb"] and f["title"].casefold()!=answer["title"].casefold()]
    candidates.sort(key=lambda f:(distance(features,profile(f["colors"])),f["imdb"]))
    # A rotating selection among the closest twelve, avoiding identical displayed titles.
    choices, seen = [answer], {answer["title"].casefold()}
    near = candidates[:12]
    random.Random(_seed(day,"decoys")).shuffle(near)
    for f in near+candidates:
        if f["title"].casefold() in seen:
            continue
        seen.add(f["title"].casefold())
        choices.append(f)
        if len(choices)==4:break
    if len(choices)!=4:raise ValueError("Not enough distinct film titles")
    return {"_id":day,"answer":answer["imdb"],"colors":answer["colors"],
            "options":[{k:f[k] for k in ("imdb","tmdb","title","year","source")} for f in choices]}

def ordered_options(challenge,uid):
    options = list(challenge["options"])
    random.Random(_seed(challenge["_id"],uid,"options")).shuffle(options)
    return options

def score(challenge,uid,index):
    options=ordered_options(challenge,uid)
    if type(index) is not int or not 0<=index<len(options):
        raise ValueError("Invalid choice")
    picked=options[index]["imdb"]
    return picked, POINTS if picked==challenge["answer"] else 0

def streak(days, current):
    """Consecutive played days, ending today or yesterday."""
    today=date.fromisoformat(current)
    found=set(days)
    cursor=today if current in found else today-timedelta(days=1)
    total=0
    while cursor.isoformat() in found:
        total+=1
        cursor-=timedelta(days=1)
    return total

def week_start(day):
    d=date.fromisoformat(day)
    return (d-timedelta(days=d.weekday())).isoformat()

def _chunk(name,data):
    return struct.pack(">I",len(data))+name+data+struct.pack(">I",zlib.crc32(name+data)&0xffffffff)

ROUNDS = 3

def round_key(day, number):
    if number not in range(1, ROUNDS+1):
        raise ValueError("Invalid round")
    return day if number == 1 else f"{day}:{number}"

def next_round(attempts):
    played = {a.get("round", 1) for a in attempts}
    return next((n for n in range(1, ROUNDS+1) if n not in played), None)

def win_streak(attempts, current):
    previous = date.fromisoformat(current)
    total = 0
    for item in sorted(attempts, key=lambda x:(x["day"],x.get("round",1)),reverse=True):
        played = date.fromisoformat(item["day"])
        if (previous-played).days > 1 or not item["points"]:
            break
        total += 1
        previous = played
    return total

def render_png(colors):
    """A continuous chronological colour strip, without labels or identity metadata."""
    width,height=960,192
    pixels=b"".join(bytes.fromhex(colors[min(len(colors)-1,x*len(colors)//width)][1:]) for x in range(width))
    header=struct.pack(">2I5B",width,height,8,2,0,0,0)
    return b"\x89PNG\r\n\x1a\n"+_chunk(b"IHDR",header)+_chunk(b"IDAT",zlib.compress((b"\x00"+pixels)*height,9))+_chunk(b"IEND",b"")
