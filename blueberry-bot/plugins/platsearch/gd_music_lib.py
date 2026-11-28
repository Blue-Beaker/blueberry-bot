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

require("nonebot_plugin_apscheduler")
from nonebot_plugin_apscheduler import scheduler
from apscheduler.triggers.cron import CronTrigger
require("bbot_api")
from ..bbot_api.argparse import ArgParser
from ..bbot_api.message_compat import TextImageMessage
from .. import bbot_api
require("gd_api")
from ..gd_api.musiclibrary import MUSIC_LIB_STORAGE

driver=get_driver()

@driver.on_startup
async def load():
    os.makedirs("cache",exist_ok=True)
    
    trigger=CronTrigger.from_crontab('* */4 * * *') # Update every 4 hours
    scheduler.add_job(MUSIC_LIB_STORAGE.try_update,trigger,args=[],id="Music Library Update",misfire_grace_time=3600*4)
    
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
        
        artist=str(parsed.a)
        tags=[t.strip().lower() for t in str(parsed.t).split(",")]
        
    except Exception as e:
        await gdmusicsearch.finish(f"错误: {e}")
        
    reply = TextImageMessage.build(bot)
    
    song=MUSIC_LIB_STORAGE.library.songs.get(int(search))
    if song:
        reply.addLine(f"{song.name} by {song.get_artist_reference(MUSIC_LIB_STORAGE.library)}")
        reply.addLine(f"Tags: {','.join([str(s) for s in song.get_tag_references(MUSIC_LIB_STORAGE.library)])}")
        
        await reply.finish(gdmusicsearch)