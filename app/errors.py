from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

class ApiError(Exception):
    headers = None
    def __init__(self, status, code, **extra):
        self.status, self.code, self.extra = status, code, extra

def install_handlers(app):
    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status, content={'error': {'code': exc.code, **exc.extra}}, headers=exc.headers)
    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={'error': {'code': 'invalid_request'}})
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content={'error': {'code': 'not_found' if exc.status_code == 404 else 'method_not_allowed' if exc.status_code == 405 else 'unauthenticated' if exc.status_code == 401 else f'http_{exc.status_code}'}})
