"""Bounded offline metadata; Telegram handles image hosting and delivery."""
from __future__ import annotations
import asyncio
import json
import logging
import re
import time
from pathlib import Path
from html import escape
from normalize import normalize

log=logging.getLogger(__name__)
MAX_CARDS=5000
MAX_SEED_BYTES=8*1024*1024
SEED=Path(__file__).with_name("movie-metadata.json")
POSTER_PATH=re.compile(r"/[A-Za-z0-9_-]+\.(?:jpg|png)",re.I)

def valid_card(row):
    return (isinstance(row,dict) and isinstance(row.get("title"),str) and bool(row["title"])
            and type(row.get("year")) is int and 1888<=row["year"]<=2100
            and type(row.get("tmdb")) is int and row["tmdb"]>0
            and bool(POSTER_PATH.fullmatch(str(row.get("poster","")))))

def metadata_lines(meta):
    if not meta: return []
    fields=[]
    if isinstance(meta.get("rating"),(int,float)) and 0<meta["rating"]<=10 and (meta.get("votes") or 0)>=10:
        fields.append(f"★ {meta['rating']:.1f}/10")
    if type(meta.get("runtime")) is int and 0<meta["runtime"]<1000:
        fields.append(f"{meta['runtime']} min")
    genres=meta.get("genres") or []
    if isinstance(genres,list):
        fields.extend(str(g)[:25] for g in genres[:3])
    overview=" ".join(str(meta.get("overview") or "").split())
    if len(overview)>240: overview=overview[:237].rstrip()+"…"
    lines=[]
    if fields: lines.append(escape(" · ".join(fields)))
    if overview: lines.extend(["",escape(overview)])
    lines.append('<i>Movie information: TMDB</i>')
    return lines

class MovieCards:
    def __init__(self,path=SEED):
        self.rows={}; self.refs={}; self.retry_after={}; self.lock=asyncio.Lock()
        self.hits=0; self.sent=0; self.fallbacks=0
        try:
            if path.exists() and path.stat().st_size<=MAX_SEED_BYTES:
                data=json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data,dict) and len(data)<=MAX_CARDS:
                    self.rows={k:v for k,v in data.items() if re.fullmatch(r"[0-9a-f]{10}",k) and valid_card(v)}
        except (OSError,ValueError,TypeError):
            log.warning("Metadata seed unavailable; ordinary text results remain available")
        log.info("Loaded %s movie cards",len(self.rows))

    def get(self,fid,title,year):
        row=self.rows.get(fid)
        if row and row["year"]==year and normalize(row["title"])==normalize(title): return row
        return None

    async def photo(self,fid,meta,send,text,markup):
        """At most one image request in flight; busy or unavailable -> text."""
        if not meta or not valid_card(meta) or self.lock.locked() or len(text)>900 or self.retry_after.get(fid,0)>time.monotonic():
            return None
        async with self.lock:
            from artwork import image_url
            url=image_url(fid,meta,meta.get("_style","poster"),"w342")
            if not url:return None
            cache_key=(fid,url)
            ref=self.refs.get(cache_key)
            try:
                sent=await asyncio.wait_for(send(ref or url,caption=text,reply_markup=markup),timeout=5)
                photo=getattr(sent,"photo",None)
                if photo and getattr(photo,"file_id",None):
                    self.refs[cache_key]=photo.file_id
                self.retry_after.pop(fid,None)
                self.sent+=1
                if ref: self.hits+=1
                return sent
            except Exception:
                self.refs.pop(cache_key,None); self.retry_after[fid]=time.monotonic()+300; self.fallbacks+=1
                return None
