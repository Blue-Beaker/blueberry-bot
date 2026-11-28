import httpx
from nonebot import logger

_client: httpx.AsyncClient | None = None

async def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=30, headers={"User-Agent": ""})
    return _client

async def close_client():
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
        
ENDPOINT_MUSICLIB_DATA="https://geometrydashfiles.b-cdn.net/music/musiclibrary_02.dat"
ENDPOINT_MUSICLIB_VER="https://geometrydashfiles.b-cdn.net/music/musiclibrary_version_02.txt"

async def get_url(url:str,info:str):
    client = await get_client()
    logger.info(f"{info}...")
    try:
        req = await client.get(url)
    except httpx.NetworkError as e:
        logger.error(f"Error {info}: {e}")
        return None,f"{e.__class__}: {e}"
    
    if req.status_code!=200:
        return None,f"HTTP {req.status_code}"
    
    return req,None
    
        
async def get_musiclibrary_version():
    req,err = await get_url(ENDPOINT_MUSICLIB_VER,"Fetching Music Library Version")
    if req:
        logger.info(f"Music Library version is {req.text}")
        return req.text,None   
    else:
        return None,err

async def get_musiclibrary_data_raw():
    req,err = await get_url(ENDPOINT_MUSICLIB_DATA,"Fetching Music Library")
    if req:
        logger.info(f"Got Music Library")
        return req.content,None
    else:
        return None,err