from pydantic import BaseModel

class EmailRequest(BaseModel):
    email: str
class Credentials(EmailRequest):
    password: str
class TokenRequest(BaseModel):
    token: str
class ResetRequest(TokenRequest):
    password: str
class Status(BaseModel):
    status: str
class MemberResponse(BaseModel):
    id: str
    email: str
    display_name: str | None
    onboarded: bool
