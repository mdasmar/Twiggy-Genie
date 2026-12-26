import asyncio
import json
from datetime import UTC, datetime

from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.auth import verified_chat_token
from app.db import SessionLocal
from app.models import Order
from app.orders import get_order_status
from app.security import verify_access_token
from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.cart import CartBudgetExceeded, CartDishIneligible
from app.cart import CartDishNotFound, CartRestaurantConflict
from app.checkout import DeliveryLocationError, EmptyCartError, preview_order
from app.checkout import ConfirmationConsumedError, ConfirmationExpiredError
from app.checkout import InvalidConfirmationError, StaleConfirmationError
from app.db import get_db
from app.models import User
from app.orders import OrderCancellationError, cancel_order
from app.orders import OrderNotFound, get_order_detail, get_order_history
from app.orders import place_order
from app.schemas import AdditionalConfirmationResponse
from app.schemas import OrderPlacementRequest, OrderPlacementResponse
from app.schemas import OrderDetailResponse, OrderSummaryResponse
from app.schemas import OrderPreviewResponse

router = APIRouter(prefix="/api/orders", tags=["Orders"])


@router.post("/preview", response_model=OrderPreviewResponse)
def preview_current_order(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return preview_order(db, current_user.id)
    except CartDishNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (EmptyCartError, CartBudgetExceeded, CartRestaurantConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (CartDishIneligible, DeliveryLocationError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/place",
    response_model=OrderPlacementResponse | AdditionalConfirmationResponse,
)
def place_current_order(
    data: OrderPlacementRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return place_order(
            db, current_user.id, data.confirmation_id, data.second_confirmation_id
        )
    except CartDishNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (
        EmptyCartError, CartBudgetExceeded, CartRestaurantConflict,
        ConfirmationConsumedError, ConfirmationExpiredError, StaleConfirmationError,
    ) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (CartDishIneligible, DeliveryLocationError, InvalidConfirmationError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/{order_id}", response_model=OrderDetailResponse)
def read_order(
    order_id: int = Path(gt=0, le=2_147_483_647),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return get_order_detail(db, current_user.id, order_id)
    except OrderNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("", response_model=list[OrderSummaryResponse])
def read_order_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_order_history(db, current_user.id)


@router.post("/{order_id}/cancel", response_model=OrderSummaryResponse)
def cancel_existing_order(
    order_id: int = Path(gt=0, le=2_147_483_647),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return cancel_order(db, current_user.id, order_id)
    except OrderNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except OrderCancellationError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


def status_snapshot(owner_id, order_id):
    with SessionLocal() as db:
        order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == owner_id))
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found")
        now = datetime.now(UTC)
        return {"order_id": order_id, "status": get_order_status(order, now),
                "observed_at": now.isoformat()}


async def status_events(token, owner_id, snapshot):
    previous = None
    while verify_access_token(token) == owner_id:
        status = snapshot["status"]
        if status != previous:
            yield f"event: order_status\ndata: {json.dumps(snapshot)}\n\n"
            previous = status
        else:
            yield ": heartbeat\n\n"
        if status in {"DELIVERED", "CANCELLED"}:
            yield "event: done\ndata: {}\n\n"
            return
        await asyncio.sleep(5)
        snapshot = await asyncio.to_thread(status_snapshot, owner_id, snapshot["order_id"])


@router.get("/{order_id}/events")
def watch_order(
    order_id: int = Path(gt=0, le=2_147_483_647),
    token: str = Depends(verified_chat_token),
):
    owner_id = verify_access_token(token)
    if owner_id is None:
        raise HTTPException(status_code=401, detail="Authentication expired")
    initial = status_snapshot(owner_id, order_id)
    return StreamingResponse(
        status_events(token, owner_id, initial), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
