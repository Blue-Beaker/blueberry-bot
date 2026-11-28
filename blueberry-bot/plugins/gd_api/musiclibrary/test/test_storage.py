import pytest
from plugins.gd_api.musiclibrary.endpoints import get_musiclibrary_version,get_musiclibrary_data_raw
from plugins.gd_api.musiclibrary.storage import decode_musiclib,MUSIC_LIB_STORAGE

@pytest.mark.asyncio
async def test_storage_update():
    data,err = await get_musiclibrary_data_raw()
    if data:
        decoded = decode_musiclib(data)
        print(f"Decoded length: {len(decoded)}")
        MUSIC_LIB_STORAGE.load_gd(decoded)
        
    MUSIC_LIB_STORAGE.save()
    
    
@pytest.mark.asyncio
async def test_storage_load():
    MUSIC_LIB_STORAGE.load()
    print(f"""
          Version: {MUSIC_LIB_STORAGE.library.version}
          Artists: {MUSIC_LIB_STORAGE.library.artists.__len__()}
          Songs: {MUSIC_LIB_STORAGE.library.songs.__len__()}
          Tags: {MUSIC_LIB_STORAGE.library.tags.__len__()}""")