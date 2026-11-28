import asyncio
import os
import re
from typing import Callable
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
from .gdsearch.utils import add_page_buttons
PATTERN_PAGE_ARG=re.compile(r"-p [0-9]+")

require("nonebot_plugin_apscheduler")
from nonebot_plugin_apscheduler import scheduler
from apscheduler.triggers.cron import CronTrigger
require("bbot_api")
from ..bbot_api.argparse import ArgParser
from ..bbot_api.message_compat import TextImageMessage
from ..bbot_api.message_compat.buttons import KBButton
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
    if not args.extract_plain_text():
        await gdmusicsearch.finish('\n'.join([
            "用法: gdmusicsearch [参数] [曲名]",
            " -h 参数查询所有参数.",
            "加 -f 参数以模糊搜索(子串匹配).",
            "-a 参数搜索作者, -t参数搜索标签."]))
    try:
        parser=ArgParser("gdmusicsearch")
        parser.add_argument("-a",type=str,help="Artist",default='')
        parser.add_argument("-t",type=str,help="Tags",default='')
        parser.add_argument('-p',help='Page',type=int)
        parser.add_argument('--pagesize',help="Page Size",type=int,default=10)
        parser.add_argument('search', nargs='*', type=str, help='search string')
        
        # parser.add_argument("--list-artists",action='store_true',help="List Artists")
        parser.add_argument("--list-tags",action='store_true',help="List Tags")
        parser.add_argument("-f",action='store_true',help="Fuzzy search")
        
        parsed=parser.parse_args(text_args)
        search=" ".join(parsed.search)
        page=parsed.p or 1
        pagesize = int(parsed.pagesize)
        fuzzy_search = bool(parsed.f)
        
        artist_param=str(parsed.a)
        tags_param=[t.strip().lower() for t in str(parsed.t).split(",") if t]
        
        # list_artists = bool(parsed.list_artists)
        list_tags = bool(parsed.list_tags)
        
        if artist_param or tags_param:
            fuzzy_search = True
        
    except Exception as e:
        await gdmusicsearch.finish(f"错误: {e}")
        
    reply = TextImageMessage.build(bot)
    
    # if list_artists and list_tags:
    #     reply.addLine("Cannot list artists and tags at the same time.")
    #     await reply.finish(gdmusicsearch)
        
    # if list_artists:
    #     reply.addLine("All Artists: ")
    #     reply.append(", ".join([a.name for a in MUSIC_LIB_STORAGE.library.artists.values()]))
    #     await reply.finish(gdmusicsearch)
    
    def song_search_func(song_id:int):
        return f"{event.get_message().extract_plain_text().split(" ")[0]} {song_id}"
    
    def song_link_func(song_id:int):
        return f"-gdmusic -d {song_id}"
        
    if list_tags:
        reply.addLine("所有标签: ")
        reply.append(", ".join([t.name for t in MUSIC_LIB_STORAGE.library.tags.values()]))
        await reply.finish(gdmusicsearch)
    
    music_id=safeConversion(search,int,None)
    song:Song|None=None
    
    if music_id:
        song=MUSIC_LIB_STORAGE.library.songs.get(int(search))
        
    if song:
        format_song(song,reply,song_link_func)
        await reply.finish(gdmusicsearch)
        
    source_pool:dict[int,Song] = MUSIC_LIB_STORAGE.library.songs
        
    if artist_param:
        artists = [a for a in MUSIC_LIB_STORAGE.library.artists.values() if a.name.lower().replace(" ","_").__contains__(artist_param.lower().strip())]
        
        by_artists:set[int] = set()
        for a in artists:
            section = MUSIC_LIB_STORAGE.artist_to_songs.get(a.id)
            if not section:
                continue
            by_artists.update(section.keys())
            
        source_pool = {k:v for k,v in source_pool.items() if k in by_artists}
        
        cutted_artists=artists[0:min(5,artists.__len__())]
        reply.addLine(f"按作曲家过滤: {', '.join([a.name for a in cutted_artists])}{'' if cutted_artists.__len__()==artists.__len__() else '...'}")
            
    if tags_param:
        selected_tags = [a for a in MUSIC_LIB_STORAGE.library.tags.values() if a.name.lower().strip().replace(" ","_") in tags_param]
        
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
        reply.addLine(f"按标签过滤: {', '.join([t.name for t in selected_tags])}")
        
    if fuzzy_search:
        matched = [s for s in source_pool.values() if s.name.lower().__contains__(search.lower().strip())]
    else:
        matched = [s for s in source_pool.values() if s.name.lower().strip()==search.lower().strip()]
    
    selected,maxpages,page = select_page(matched,len(matched),pagesize,page)
    
    if not selected:
        reply.addLine("没有找到结果.")
        if not fuzzy_search:
            reply.addLine("-f 参数以模糊搜索(子串匹配).")
            reply.addLine("-a 参数搜索作者, -t参数搜索标签.")
        await reply.finish(gdmusicsearch)
    elif len(selected)==1:
        format_song(selected[0],reply,song_link_func)
        await reply.finish(gdmusicsearch)
    else:
        cmd=event.get_plaintext()
        cmd_no_page=PATTERN_PAGE_ARG.sub("",cmd).strip()
        def get_page_cmd(page:int):
            return f"{cmd_no_page} -p {page}"
        
        reply.addLine(f"{len(matched)} Found ({page}/{maxpages})")
        if reply.supportsButton():
            add_page_buttons(page,reply,1,maxpages,get_page_cmd)
        else:
            reply.addLine("-p 页数 以翻页.")
        
        for song in selected:
            reply.addLine("")
            reply.addButton(KBButton(text=f"({song.id})",command=song_search_func(song.id)))
            reply.addText(f" {song.name} by {song.get_artist_reference(MUSIC_LIB_STORAGE.library)}")
            
        await reply.finish(gdmusicsearch)

def format_song(song:Song,reply:TextImageMessage,link_func:Callable[[int],str]|None=None):
        reply.addLine(f"{song.name} by {song.get_artist_reference(MUSIC_LIB_STORAGE.library)} ({song.id})")
        reply.addLine(f"Size: {song.filesize/(1024*1024):.2f}MiB, Duration: {song.duration}s")
        reply.addLine(f"Tags: {','.join([str(s) for s in song.get_tag_references(MUSIC_LIB_STORAGE.library)])}")
        
        if link_func:
            reply.addLine("")
            reply.addButton(KBButton(text=f"Play",command=link_func(song.id)))
            
from .gdhelp import GD_HELP

@GD_HELP.addHelpFunc
def get_help():
    return ["gdmusicsearch [参数] [曲名] 从GD音乐库中搜索曲目"]