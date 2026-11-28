import pytest
from plugins.gd_api.musiclibrary.endpoints import get_musiclibrary_version,get_musiclibrary_data_raw

@pytest.mark.asyncio
async def test_get_version():
    print(await get_musiclibrary_version())

@pytest.mark.asyncio
async def test_get_data():
    print(await get_musiclibrary_data_raw())