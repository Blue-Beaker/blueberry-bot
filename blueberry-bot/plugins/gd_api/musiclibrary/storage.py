import json
import os
import base64,zlib,gzip
from pathlib import Path

from nonebot import logger
from .endpoints import get_musiclibrary_data_raw,get_musiclibrary_version
from .models import MusicLibrary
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
    
    def __init__(self,cache_path:str|Path) -> None:
        self.cache_path=str(cache_path)
        self.library=MusicLibrary()
    
    async def update(self):
        pass
    
    def load_gd(self,raw_data:str):
        self.library.load_gd(raw_data)
    
    def load(self):
        try:
            with open(self.cache_path,"rb") as f:
                jsons=gzip.decompress(f.read()).decode('utf-8','ignore')
                data=json.loads(jsons)
                self.library.load_dict(data)
        except Exception as e:
            logger.error(f"Error loading music library cache: {e}")
            
    def save(self):
        with open(self.cache_path,"wb") as f:
            compressed=gzip.compress(json.dumps(self.library.to_dict()).encode())
            f.write(compressed)
        
    def should_update(self, new_version:int):
        cache_path=self.cache_path
        if not os.path.exists(cache_path):
            return True
        
        if os.path.isdir(cache_path):
            logger.error(f"{cache_path} is a folder. Remove it to continue.")
            return False
        
        return new_version>self.library.version
        
MUSIC_LIB_STORAGE = MusicLibraryStorage(CACHE_BASE_PATH/"music_library.json.gz")