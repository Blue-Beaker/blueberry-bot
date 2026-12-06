import json
import os
import base64,zlib,gzip
from pathlib import Path

from nonebot import logger
from .endpoints import get_musiclibrary_data_raw,get_musiclibrary_version
from .models import MusicLibrary,Song
from .utils import safeConversion

CACHE_BASE_PATH=Path("cache")

def b64decode(data:str) -> bytes:
    padded = data.replace("-", "+").replace("_", "/")
    padded += "=" * (-len(padded) % 4)
    return base64.b64decode(padded)

def decode_musiclib(data:str):
    binary=b64decode(data)
    decompressed=zlib.decompress(binary).decode(encoding='utf-8',errors='ignore')
    return decompressed

class MusicLibraryStorage:
    cache_path:str
    library:MusicLibrary
    latest_version:int=-1
    
    def __init__(self,cache_path:str|Path) -> None:
        self.cache_path=str(cache_path)
        self.library=MusicLibrary()
        
    def get(self):
        return self.library
    
    async def check_latest_version(self):
        version,err = await get_musiclibrary_version()
        if err or not version:
            logger.error(f"Error checking update for Music Library: {err}")
            return -1
        new_version = safeConversion(version,int,-1)
        self.latest_version=new_version
        return new_version
    
    async def try_update(self):
        self.load()
        logger.info(f"Checking update for Music Library... (Current Ver. {self.library.version})")
        
        latest_version = await self.check_latest_version()
        
        logger.info(f"Latest is {latest_version}")
        
        if latest_version>self.library.version:
            logger.info(f"Updating Music Library from {self.library.version} to {latest_version}...")
            await self.do_update()
            
            logger.info(f""" Music Library Updated!
                Version: {self.library.version}, Artists: {self.library.artists.__len__()}, Songs: {self.library.songs.__len__()}, Tags: {self.library.tags.__len__()}""")
    
    async def do_update(self):
        data,err = await get_musiclibrary_data_raw()
        if data:
            decoded = decode_musiclib(data)
            self.load_gd(decoded)
        self.update_cached_mappings()
        self.save()
            
    @property
    def should_update(self):
        return self.latest_version>self.library.version
    
    def load_gd(self,raw_data:str):
        self.library.load_gd(raw_data)
    
    def load(self):
        if not os.path.exists(self.cache_path):
            return
        try:
            with open(self.cache_path,"rb") as f:
                jsons=gzip.decompress(f.read()).decode('utf-8','ignore')
                data=json.loads(jsons)
                self.library.load_dict(data)
        except Exception as e:
            logger.error(f"Error loading music library cache: {e}")
            
        self.update_cached_mappings()
            
    def save(self):
        with open(self.cache_path,"wb") as f:
            compressed=gzip.compress(json.dumps(self.library.to_dict()).encode())
            f.write(compressed)
        
    # Temporary mappings for search
    artist_to_songs:dict[int,dict[int,Song]]={}
    tag_to_songs:dict[int,dict[int,Song]]={}
    
    def update_cached_mappings(self):
        def add_to_mapping(mapping:dict[int,dict[int,Song]],key:int,vid:int,value:Song):
            if key not in mapping:
                mapping[key]={}
            mapping[key][vid]=value
        
        for song in self.library.songs.values():
            for a in song.all_artists:
                add_to_mapping(self.artist_to_songs,a,song.id,song)
            for t in song.tags:
                add_to_mapping(self.tag_to_songs,t,song.id,song)
    
        
MUSIC_LIB_STORAGE = MusicLibraryStorage(CACHE_BASE_PATH/"music_library.json.gz")