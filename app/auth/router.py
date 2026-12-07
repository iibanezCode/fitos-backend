from fastapi import APIRouter, Depends, Request
from app.security.csrf import csrf
from app.db import get_db

def post_csrf(request: Request, db = Depends(get_db)):
    if request.method == 'POST': csrf(request, db)

router = APIRouter(prefix='/api/auth', dependencies=[Depends(post_csrf)])
