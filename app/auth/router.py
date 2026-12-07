from fastapi import APIRouter, Depends, Request
from app.security.csrf import csrf

def post_csrf(request: Request):
    if request.method == 'POST': csrf(request)

router = APIRouter(prefix='/api/auth', dependencies=[Depends(post_csrf)])
