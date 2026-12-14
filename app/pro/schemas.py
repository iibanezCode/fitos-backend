from typing import Any
from pydantic import BaseModel


class InvitationBody(BaseModel):
    email: Any = None
    scopes: Any = None


class ScopesBody(BaseModel):
    scopes: Any = None


class SignupBody(BaseModel):
    token: Any = None
    name: Any = None
    password: Any = None
    specialty: Any = None


class AcceptBody(BaseModel):
    link_account: bool = False
