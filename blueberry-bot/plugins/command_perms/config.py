from pydantic import BaseModel, field_validator

class Config(BaseModel):
    superuser_bypass_cmd: bool = False