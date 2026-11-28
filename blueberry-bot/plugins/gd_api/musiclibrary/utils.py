from typing import Any, Callable, TypeVar

from nonebot import logger

_A = TypeVar(name="_A")
_T = TypeVar(name="_T")
def safeConversion(i:Any, converter:Callable[[Any],_T],fallback:_A=None) -> _T|_A:
    try:
        return converter(i)
    except:
        return fallback
    
def map_list_to_dict(names:list[tuple[str,Callable[[Any],Any]]], in_data:list[str]):
    out_data:dict[str,Any]={}
    
    for i in range(len(names)):
        if i>=in_data.__len__():
            break
        
        key, converter = names[i]
        raw_value = in_data[i]
        try:
            out_data[key]=converter(raw_value)
        except:
            logger.error(f"Failed to convert {raw_value} -> {converter} in {in_data}")
        
    return out_data