from fastapi import APIRouter, Depends
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/me', dependencies=[Depends(csrf_dependency)])
