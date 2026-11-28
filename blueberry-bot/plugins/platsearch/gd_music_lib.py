import asyncio
import os
from nonebot import logger, on_command,get_driver
from nonebot.adapters import Message
from nonebot.params import CommandArg
from nonebot import require
from nonebot.adapters.discord import Bot as DCBot
from nonebot.adapters.onebot.v11 import Bot as OBBot, MessageSegment as OBMessageSegment
from nonebot.adapters.qq import Bot as QQBot
from nonebot.internal.adapter import Event,Bot
from nonebot.exception import FinishedException
import httpx

from .utils import select_page

require("nonebot_plugin_apscheduler")
from nonebot_plugin_apscheduler import scheduler
from apscheduler.triggers.cron import CronTrigger
require("bbot_api")
from ..bbot_api.argparse import ArgParser
from ..bbot_api.message_compat import TextImageMessage
from ..bbot_api import safeConversion
require("gd_api")
from ..gd_api.musiclibrary import MUSIC_LIB_STORAGE
from ..gd_api.musiclibrary.models import Song,Tag,Artist,MusicLibrary

driver=get_driver()

@driver.on_startup
async def load():
    os.makedirs("cache",exist_ok=True)
    
    trigger=CronTrigger.from_crontab('0 * * * *') # Check every hour
    scheduler.add_job(MUSIC_LIB_STORAGE.try_update,trigger,args=[],id="Music Library Update",misfire_grace_time=3600*4)
    
    MUSIC_LIB_STORAGE.load()
    if MUSIC_LIB_STORAGE.library.version<0:
        # Update immediately when no cache is found
        await MUSIC_LIB_STORAGE.try_update()


gdmusicsearch = on_command("gdmusicsearch")
@gdmusicsearch.handle()
async def _(bot:Bot,event:Event,args: Message = CommandArg()):
    text_args=args.extract_plain_text().split()
    try:
        parser=ArgParser("gdmusic")
        parser.add_argument("-a",type=str,help="Artist",default='')
        parser.add_argument("-t",type=str,help="Tags",default='')
        parser.add_argument('-p',help='Page',type=int)
        parser.add_argument('--pagesize',help="Page Size",type=int,default=10)
        parser.add_argument('search', nargs='*', type=str, help='search string')
        
        parsed=parser.parse_args(text_args)
        search=" ".join(parsed.search)
        page=parsed.p or 1
        pagesize = int(parsed.pagesize)
        
        artist_param=str(parsed.a)
        tags_param=[t.strip().lower() for t in str(parsed.t).split(",") if t]
        
    except Exception as e:
        await gdmusicsearch.finish(f"错误: {e}")
        
    reply = TextImageMessage.build(bot)
    
    music_id=safeConversion(search,int,None)
    song:Song|None=None
    
    if music_id:
        song=MUSIC_LIB_STORAGE.library.songs.get(int(search))
        
    if song:
        reply.addLine(f"{song.name} by {song.get_artist_reference(MUSIC_LIB_STORAGE.library)}")
        reply.addLine(f"Tags: {','.join([str(s) for s in song.get_tag_references(MUSIC_LIB_STORAGE.library)])}")
        
        await reply.finish(gdmusicsearch)
        
    source_pool:dict[int,Song] = MUSIC_LIB_STORAGE.library.songs
        
    if artist_param:
        artists = [a for a in MUSIC_LIB_STORAGE.library.artists.values() if a.name.lower().__contains__(artist_param.lower().strip())]
        
        by_artists:set[int] = set()
        for a in artists:
            section = MUSIC_LIB_STORAGE.artist_to_songs.get(a.id)
            if not section:
                continue
            by_artists.update(section.keys())
            
        source_pool = {k:v for k,v in source_pool.items() if k in by_artists}
            
    if tags_param:
        selected_tags = [a for a in MUSIC_LIB_STORAGE.library.tags.values() if a.name.lower().strip() in tags_param]
        
        by_tags:set[int] = set()
        first_tag = True
        for tag in selected_tags:
            section = MUSIC_LIB_STORAGE.tag_to_songs.get(tag.id)
            if not section:
                continue
            
            if first_tag:
                by_tags.update(section.keys())
                first_tag = False
            else:
                by_tags = by_tags.intersection(section.keys())
                continue
            
        source_pool = {k:v for k,v in source_pool.items() if k in by_tags}
        
    matched = [s for s in source_pool.values() if s.name.lower().__contains__(search.lower().strip())]
    
    selected,maxpages,page = select_page(matched,len(matched),pagesize,page)
    
    if not selected:
        reply.addLine("Not Found")
        await reply.finish(gdmusicsearch)
    else:
        reply.addLine(f"{len(matched)} Found ({page}/{maxpages})")
        for song in selected:
            reply.addLine(f"({song.id}) {song.name} by {song.get_artist_reference(MUSIC_LIB_STORAGE.library)}")
            
        await reply.finish(gdmusicsearch)
            