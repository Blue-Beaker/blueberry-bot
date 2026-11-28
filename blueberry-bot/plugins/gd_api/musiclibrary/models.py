from typing import Any, Callable, override

from nonebot import logger
from ..models import BaseAdaptingModel
from .utils import safeConversion,map_list_to_dict

class GDListAdaptingModel(BaseAdaptingModel):
    
    def load_list(self,data:list[str]):
        self.load_dict(map_list_to_dict(self.__class__.gd_defs(),data))
        return self
    
    @classmethod
    def gd_defs(cls) -> list[tuple[str,Callable]]:
        return []

class Artist(GDListAdaptingModel):
    artistID:int=-1
    name:str=""
    website:str=""
    youtubeChannel:str=""
    
    @property
    def id(self):
        return self.artistID
    
    @classmethod
    def gd_defs(cls) -> list[tuple[str,Callable]]:
        return [
            ('artistID',int),
            ('name',str),
            ('website',str),
            ('youtubeChannel',str)
        ]
        
    def __str__(self) -> str:
        return self.name

class Song(GDListAdaptingModel):
    id:int=-1
    name:str=""
    artistID:int=-1
    filesize:int=-1
    duration:int=-1
    tags:list[int]
    musicPlatform:int=-1
    extraArtists:list[int]
    externalLink:str=""
    newButton:bool=False
    priorityOrder:int=-1
    songNumber:int=-1
    
    def __init__(self) -> None:
        super().__init__()
        self.tags=[]
        self.extraArtists=[]
    
    @classmethod
    def gd_defs(cls) -> list[tuple[str,Callable]]:
        return [
            ('id',int),
            ('name',str),
            ('artistID',int),
            ('filesize',int),
            ('duration',int),
            ('tags',Song.split_id_list),
            ('musicPlatform',int),
            ('extraArtists',Song.split_id_list),
            ('externalLink',str),
            ('newButton',bool),
            ('priorityOrder',int),
            ('songNumber',int)
        ]
        
    @staticmethod
    def split_id_list(tags_str:str):
        ids:list[int]=[]
        for i in tags_str.strip('.').split('.'):
            tag_id = safeConversion(i,int)
            if tag_id is not None:
                ids.append(tag_id)
        return ids
    
    @property
    def all_artists(self):
        all_artists:list[int]=[]
        all_artists.append(self.artistID)
        all_artists.extend(self.extraArtists)
        return all_artists
    
    def get_artist_reference(self,library:"MusicLibrary"):
        return library.artists.get(self.artistID)
    
    def get_artist_references(self,library:"MusicLibrary"):
        artist_or_none:list[Artist|None]=[]
        artist_or_none.append(library.artists.get(self.artistID))
        artist_or_none.extend([library.artists.get(a) for a in self.extraArtists])
        
        return [a for a in artist_or_none if a]
    
    def get_tag_references(self,library:"MusicLibrary"):
        tag_or_none:list[Tag|None]=[]
        tag_or_none.extend([library.tags.get(t) for t in self.tags])
        
        return [t for t in tag_or_none if t]
        
    
class Tag(GDListAdaptingModel):
    id:int=-1
    name:str=""
    
    @classmethod
    def gd_defs(cls) -> list[tuple[str,Callable]]:
        return [
            ('id',int),
            ('name',str)
        ]
        
    def __str__(self) -> str:
        return self.name
    
class MusicLibrary(BaseAdaptingModel):
    version:int=-1
    artists:dict[int,Artist]
    songs:dict[int,Song]
    tags:dict[int,Tag]
    
    def __init__(self) -> None:
        self.artists={}
        self.songs={}
        self.tags={}
        
    def load_gd(self,raw_data:str):
        spl=raw_data.split("|")
        if len(spl)<4:
            logger.error("Error parsing music library: lower than 4 splits")
            return
        self.version=safeConversion(spl[0],int,-1)
        
        artists_raw = spl[1].split(';')
        self.artists={a.artistID:a for a in [Artist().load_list(e.split(',')) for e in artists_raw if e]}
            
        songs_raw = spl[2].split(';')
        self.songs={a.id:a for a in [Song().load_list(e.split(',')) for e in songs_raw if e]}
            
        tags_raw = spl[3].split(';')
        self.tags={a.id:a for a in [Tag().load_list(e.split(',')) for e in tags_raw if e]}
        
        return self
    
    @override
    def to_dict(self) -> dict[str,Any]:
        data:dict[str,Any]={}
        data['version']=self.version
        data['artists']=[i.to_dict() for i in self.artists.values()]
        data['songs']=[i.to_dict() for i in self.songs.values()]
        data['tags']=[i.to_dict() for i in self.tags.values()]
        return data
    
    @override
    def adapt_variable(self,key:str,value:Any):
        adapt_dicts:dict[str,type[Artist|Song|Tag]]={
            'artists':Artist,
            'songs':Song,
            'tags':Tag
        }
        if key in adapt_dicts.keys() and isinstance(value,list):
            value2={a.id:a for a in [adapt_dicts[key]().from_dict(i) for i in value]}
            self.__dict__[key]=value2
            return
        if key == 'version':
            self.version=safeConversion(value,int,-1)