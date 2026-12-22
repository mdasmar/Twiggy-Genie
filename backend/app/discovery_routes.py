from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import StringConstraints
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.delivery import resolve_delivery_location
from app.discovery import (
    build_dish_search_response,
    get_restaurant_by_id,
    list_menu_dishes,
    list_restaurants,
    search_dishes_by_name,
)
from app.models import User
from app.schemas import DishResponse, DishSearchResponse, RestaurantResponse

router = APIRouter(prefix="/api", tags=["Discovery"])


@router.get(
    "/restaurants",
    response_model=list[RestaurantResponse],
)
def get_restaurants(
    city: str | None = None,
    open_only: bool = False,
    cuisine: str | None = None,
    min_rating: Decimal | None = Query(default=None, ge=0, le=5),
    dish_name: str | None = None,
    spicy_only: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    matching_dishes = None
    if dish_name is not None or spicy_only:
        matching_dishes = search_dishes_by_name(
            db,
            dish_name,
            diet=current_user.diet,
            saved_allergens=current_user.allergens,
            saved_budget=current_user.default_budget,
            spicy_only=spicy_only,
        )

    return list_restaurants(
        db,
        city=city,
        open_only=open_only,
        cuisine=cuisine,
        min_rating=min_rating,
        matching_dishes=matching_dishes,
    )


@router.get(
    "/restaurants/{restaurant_id}",
    response_model=RestaurantResponse,
    dependencies=[Depends(get_current_user)],
)
def get_restaurant(restaurant_id: str, db: Session = Depends(get_db)):
    restaurant = get_restaurant_by_id(db, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return restaurant


@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=list[DishResponse],
)
def get_menu(
    restaurant_id: str,
    exclude_allergen: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    ] | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    restaurant = get_restaurant_by_id(db, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return list_menu_dishes(
        db,
        restaurant_id,
        diet=current_user.diet,
        saved_allergens=current_user.allergens,
        requested_allergens=exclude_allergen,
    )


@router.get(
    "/dishes",
    response_model=list[DishSearchResponse],
)
def get_dishes(
    name: str,
    diet: Literal["veg", "nonveg", "jain", "eggetarian"] | None = None,
    exclude_allergen: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    ] | None = Query(default=None),
    budget: int | None = Query(default=None, gt=0),
    under: bool = False,
    spicy_only: bool = False,
    max_eta_minutes: int | None = Query(default=None, gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    delivery_location = resolve_delivery_location(
        current_user.city,
        current_user.lat,
        current_user.lng,
        is_eval=current_user.is_eval,
    )

    dishes = search_dishes_by_name(
        db,
        name,
        diet=current_user.diet,
        requested_diet=diet,
        saved_allergens=current_user.allergens,
        requested_allergens=exclude_allergen,
        saved_budget=current_user.default_budget,
        requested_budget=budget,
        under=under,
        spicy_only=spicy_only,
        max_eta_minutes=max_eta_minutes,
        delivery_location=delivery_location,
    )
    return [build_dish_search_response(dish, delivery_location) for dish in dishes]
