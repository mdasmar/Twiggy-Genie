from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.cart import (
    CartBudgetExceeded,
    CartDishIneligible,
    CartDishNotFound,
    CartItemNotFound,
    CartQuantityError,
    CartRestaurantConflict,
    add_cart_item,
    clear_cart,
    get_cart,
    get_cart_view,
    replace_cart_item,
    update_cart_item_quantity,
    update_cart_restrictions,
)
from app.db import get_db
from app.models import User
from app.schemas import (
    CartItemAddRequest,
    CartItemQuantityRequest,
    CartItemReplaceRequest,
    CartResponse,
    CartViewResponse,
    CartRestrictionsUpdateRequest,
)

router = APIRouter(prefix="/api", tags=["Cart"])


@router.get("/cart", response_model=CartResponse)
def read_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_cart(db, current_user.id)


@router.get("/cart/view", response_model=CartViewResponse)
def read_cart_view(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_cart_view(db, current_user.id)


@router.post("/cart/items", response_model=CartResponse)
def add_item(
    data: CartItemAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return add_cart_item(db, current_user.id, data.dish_id, data.quantity)
    except CartDishNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (CartBudgetExceeded, CartRestaurantConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (CartDishIneligible, CartQuantityError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.patch("/cart/items/{dish_id}", response_model=CartResponse)
def update_item_quantity(
    dish_id: str,
    data: CartItemQuantityRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_cart_item_quantity(db, current_user.id, dish_id, data.quantity)
    except (CartItemNotFound, CartDishNotFound) as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (CartBudgetExceeded, CartRestaurantConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (CartDishIneligible, CartQuantityError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.delete("/cart/items/{dish_id}", response_model=CartResponse)
def remove_item(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_cart_item_quantity(db, current_user.id, dish_id, 0)
    except CartItemNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.delete("/cart", response_model=CartResponse)
def delete_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return clear_cart(db, current_user.id)


@router.post("/cart/items/{dish_id}/replace", response_model=CartResponse)
def replace_item(
    dish_id: str,
    data: CartItemReplaceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return replace_cart_item(db, current_user.id, dish_id, data.replacement_dish_id)
    except (CartItemNotFound, CartDishNotFound) as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (CartBudgetExceeded, CartRestaurantConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (CartDishIneligible, CartQuantityError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.patch("/cart/restrictions", response_model=CartResponse)
def update_restrictions(
    data: CartRestrictionsUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_cart_restrictions(db, current_user.id, data)
    except CartBudgetExceeded as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except CartDishIneligible as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
