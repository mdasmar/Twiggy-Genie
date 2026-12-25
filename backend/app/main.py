from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.auth import router as auth_router
from app.cart_routes import router as cart_router
from app.discovery import UnresolvedAllergensError
from app.discovery_routes import router as discovery_router
from app.evaluation import router as eval_router
from app.order_routes import router as order_router

app = FastAPI()

app.include_router(auth_router)
app.include_router(eval_router)
app.include_router(discovery_router)
app.include_router(cart_router)
app.include_router(order_router)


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


@app.exception_handler(UnresolvedAllergensError)
async def unresolved_allergens_handler(
    request: Request,
    exc: UnresolvedAllergensError,
):
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": "unresolved_allergens",
                "message": str(exc),
                "allergens": exc.unresolved,
            }
        },
    )


@app.get("/health")
def health():
    return {"status": "ok"}
