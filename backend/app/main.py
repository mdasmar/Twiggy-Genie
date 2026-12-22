from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.auth import router as auth_router
from app.discovery_routes import router as discovery_router
from app.evaluation import router as eval_router

app = FastAPI()

app.include_router(auth_router)
app.include_router(eval_router)
app.include_router(discovery_router)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    safe_errors = []

    for error in exc.errors():
        safe_errors.append({
            "type": error["type"],
            "loc": error["loc"],
            "msg": error["msg"],
        })

    return JSONResponse(
        status_code=422,
        content={"detail": safe_errors},
    )


@app.get("/health")
def health():
    return {"status": "ok"}
