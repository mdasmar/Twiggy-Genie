from decimal import Decimal
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.delivery import estimate_dish_delivery
from app.delivery import resolve_delivery_location
from app.meals import Meal, ranked_menu
from app.models import Cart, Dish, Restaurant, User
from app.schemas import DishResponse, MenuResult
from app.schemas import DishSearchResponse, RegisterRequest
from app.schemas import RestaurantMatch, RestaurantResponse, RestaurantSearchResult


SUPPORTED_ALLERGENS = {
    "dairy", "egg", "gluten", "peanut",
    "shellfish", "soy", "tree_nut",
}

ALLERGEN_ALIASES = {
    "eggs": "egg",
    "milk": "dairy",
    "peanuts": "peanut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree-nut": "tree_nut",
    "tree-nuts": "tree_nut",
    "tree_nuts": "tree_nut",
}


def get_current_order_restrictions(
    db: Session, user_id: int,
) -> tuple[list[str], int | None, bool]:
    statement = select(
        Cart.current_allergens,
        Cart.current_budget,
        Cart.budget_under,
    ).where(Cart.user_id == user_id)

    row = db.execute(statement).one_or_none()
    if row is None:
        return [], None, False

    return row.current_allergens, row.current_budget, row.budget_under


def list_restaurants(
    db: Session,
    city: str | None = None,
    *,
    open_only: bool = False,
    cuisine: str | None = None,
    min_rating: Decimal | None = None,
    matching_dishes: list[Dish] | None = None,
) -> list[Restaurant]:
    statement = select(Restaurant)

    if matching_dishes is not None:
        restaurant_ids = {dish.restaurant_id for dish in matching_dishes}
        if not restaurant_ids:
            return []
        statement = statement.where(Restaurant.id.in_(restaurant_ids))

    if city is not None:
        normalized_city = city.strip().lower()
        statement = statement.where(func.lower(Restaurant.city) == normalized_city)

    if open_only or matching_dishes is not None:
        statement = statement.where(Restaurant.is_open.is_(True))

    if cuisine is not None:
        normalized_cuisine = cuisine.strip().lower()
        statement = statement.where(func.lower(Restaurant.cuisine) == normalized_cuisine)

    if min_rating is not None:
        statement = statement.where(Restaurant.rating >= min_rating)

    statement = statement.order_by(Restaurant.id)
    return list(db.scalars(statement))


def get_restaurant_by_id(db: Session, restaurant_id: str) -> Restaurant | None:
    return db.get(Restaurant, restaurant_id)


def list_menu_dishes(
    db: Session,
    restaurant_id: str,
    *,
    diet: str | None = None,
    saved_allergens: list[str] | None = None,
    requested_allergens: list[str] | None = None,
) -> list[Dish]:
    restricted = combine_allergen_restrictions(
        saved_allergens or [], requested_allergens
    )
    statement = (
        select(Dish)
        .where(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.id)
    )
    dishes = list(db.scalars(statement))
    if diet is not None:
        dishes = [dish for dish in dishes if is_dish_compatible_with_diet(dish, diet)]
    if restricted:
        dishes = [
            dish for dish in dishes
            if restricted.isdisjoint(normalize_allergen_labels(dish.allergens))
        ]
    return dishes


def search_dishes_by_name(
    db: Session,
    name: str | None,
    *,
    diet: str | None = None,
    requested_diet: str | None = None,
    saved_allergens: list[str] | None = None,
    requested_allergens: list[str] | None = None,
    saved_budget: int | None = None,
    requested_budget: int | None = None,
    under: bool = False,
    spicy_only: bool = False,
    max_eta_minutes: int | None = None,
    delivery_location: tuple[float, float, Literal["profile", "city_reference"]] | None = None,
) -> list[Dish]:
    restricted = combine_allergen_restrictions(
        saved_allergens or [], requested_allergens
    )
    search_term = name.strip() if name is not None else None
    if search_term == "":
        return []

    if max_eta_minutes is not None and delivery_location is None:
        return []

    statement = (
        select(Dish)
        .where(Dish.restaurant.has(Restaurant.is_open.is_(True)))
        .order_by(Dish.id)
    )
    if search_term is not None:
        statement = statement.where(Dish.name.icontains(search_term, autoescape=True))
    if spicy_only:
        statement = statement.where(Dish.spice_level.in_((4, 5)))

    if delivery_location is not None:
        statement = statement.options(joinedload(Dish.restaurant))

    dishes = list(db.scalars(statement))
    if diet is not None:
        dishes = [dish for dish in dishes if is_dish_compatible_with_diet(dish, diet)]
    if requested_diet is not None:
        dishes = [
            dish for dish in dishes
            if is_dish_compatible_with_diet(dish, requested_diet)
        ]
    if restricted:
        dishes = [
            dish for dish in dishes
            if restricted.isdisjoint(normalize_allergen_labels(dish.allergens))
        ]
    if saved_budget is not None or requested_budget is not None:
        dishes = [
            dish for dish in dishes
            if is_price_within_budget(
                dish.price, saved_budget,
                requested_budget=requested_budget, under=under,
            )
        ]
    if max_eta_minutes is not None:
        eligible = []
        for dish in dishes:
            restaurant = dish.restaurant
            estimate = estimate_dish_delivery(
                restaurant.lat, restaurant.lng, dish.prep_minutes, delivery_location
            )
            if estimate is not None and estimate[1] <= max_eta_minutes:
                eligible.append(dish)
        return eligible
    return dishes


def find_matching_dishes(
    db: Session,
    user: User,
    *,
    dish_name: str | None = None,
    diet: str | None = None,
    exclude_allergen: list[str] | None = None,
    budget: int | None = None,
    under: bool = False,
    spicy_only: bool = False,
    max_eta_minutes: int | None = None,
    delivery_location: tuple[float, float, Literal["profile", "city_reference"]] | None = None,
) -> list[Dish]:
    allergens, current_budget, current_under = get_current_order_restrictions(db, user.id)
    effective_budget, effective_under = resolve_discovery_budget(
        current_budget, current_under, budget, under
    )
    return search_dishes_by_name(
        db, dish_name, diet=user.diet, requested_diet=diet,
        saved_allergens=user.allergens + allergens,
        requested_allergens=exclude_allergen,
        saved_budget=user.default_budget,
        requested_budget=effective_budget, under=effective_under,
        spicy_only=spicy_only, max_eta_minutes=max_eta_minutes,
        delivery_location=delivery_location,
    )


def is_dish_compatible_with_diet(dish: Dish, diet: str) -> bool:
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly
    if diet == "veg":
        return dish.veg_type == "veg"
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    if diet == "nonveg":
        return dish.veg_type in ("veg", "egg", "nonveg")
    return False


def normalize_allergen_labels(values: list[str]) -> set[str]:
    cleaned = RegisterRequest.validate_allergens(values)
    normalized = set()
    for label in cleaned:
        label = " ".join(label.split())
        normalized.add(ALLERGEN_ALIASES.get(label, label))
    return normalized


def classify_unresolved_allergens(values: list[str]) -> dict[str, str]:
    unresolved = {}

    for label in normalize_allergen_labels(values):
        if label == "nuts":
            unresolved[label] = "ambiguous"
        elif label not in SUPPORTED_ALLERGENS:
            unresolved[label] = "unsupported"

    return unresolved


class UnresolvedAllergensError(ValueError):
    def __init__(self, unresolved: dict[str, str]):
        self.unresolved = unresolved
        super().__init__("Some allergen restrictions require clarification")


def validate_allergen_restrictions(values: list[str]) -> None:
    unresolved = classify_unresolved_allergens(values)

    if unresolved:
        raise UnresolvedAllergensError(unresolved)


def dish_has_restricted_allergen(
    dish: Dish, restricted_allergens: list[str]
) -> bool:
    restricted = normalize_allergen_labels(restricted_allergens)
    recorded = normalize_allergen_labels(dish.allergens)
    return not restricted.isdisjoint(recorded)


def combine_allergen_restrictions(
    saved_allergens: list[str],
    requested_allergens: list[str] | None = None,
) -> set[str]:
    combined = saved_allergens + (requested_allergens or [])
    validate_allergen_restrictions(combined)
    return normalize_allergen_labels(combined)


def resolve_discovery_budget(
    current_budget: int | None,
    current_under: bool,
    search_budget: int | None,
    search_under: bool,
) -> tuple[int | None, bool]:
    if current_budget is None:
        return search_budget, search_under

    if search_budget is None:
        return current_budget, current_under

    if current_budget < search_budget:
        return current_budget, current_under

    if search_budget < current_budget:
        return search_budget, search_under

    return current_budget, current_under or search_under


def is_price_within_budget(
    price: int,
    saved_budget: int | None,
    *,
    requested_budget: int | None = None,
    under: bool = False,
) -> bool:
    if requested_budget is not None:
        if under:
            return price < requested_budget
        return price <= requested_budget

    if saved_budget is None:
        return True
    return price <= saved_budget


def build_dish_search_response(
    dish: Dish,
    delivery_location: tuple[float, float, Literal["profile", "city_reference"]] | None,
) -> DishSearchResponse:
    response = DishSearchResponse.model_validate(dish)
    if delivery_location is None:
        return response

    restaurant = dish.restaurant
    estimate = estimate_dish_delivery(
        restaurant.lat, restaurant.lng, dish.prep_minutes, delivery_location
    )
    if estimate is not None:
        response.distance_km, response.eta_minutes, response.eta_source = estimate
    return response


def build_restaurant_search_result(
    restaurants: list[Restaurant],
    dishes: list[Dish],
    delivery_location: tuple[float, float, Literal["profile", "city_reference"]] | None,
) -> RestaurantSearchResult:
    results = []

    for restaurant in restaurants:
        matching = []
        for dish in dishes:
            if dish.restaurant_id == restaurant.id:
                matching.append(build_dish_search_response(dish, delivery_location))
            if len(matching) == 3:
                break

        if not matching:
            continue

        details = RestaurantResponse.model_validate(restaurant)
        results.append(RestaurantMatch(
            **details.model_dump(),
            matching_dishes=matching,
        ))
        if len(results) == 5:
            break

    return RestaurantSearchResult(restaurants=results)


def search_restaurants_for_user(
    db: Session, user: User, *,
    city: str | None = None,
    cuisine: str | None = None,
    min_rating: Decimal | None = None,
    dish_name: str | None = None,
    diet: str | None = None,
    exclude_allergen: list[str] | None = None,
    budget: int | None = None,
    under: bool = False,
    spicy_only: bool = False,
    max_eta_minutes: int | None = None,
    meal: Meal | None = None, light: bool = False,
) -> RestaurantSearchResult:
    city = city or user.city
    location = None
    if city.strip().lower() == user.city.strip().lower():
        location = resolve_delivery_location(user.city, user.lat, user.lng, is_eval=user.is_eval)
    dishes = find_matching_dishes(
        db, user, dish_name=dish_name, diet=diet,
        exclude_allergen=exclude_allergen, budget=budget, under=under,
        spicy_only=spicy_only, max_eta_minutes=max_eta_minutes, delivery_location=location,
    )
    restaurants = list_restaurants(
        db, city=city, cuisine=cuisine, min_rating=min_rating, matching_dishes=dishes,
    )
    if meal:
        if city.strip().casefold() != user.city.strip().casefold():
            return RestaurantSearchResult(restaurants=[])
        restaurants, dishes = ranked_menu(restaurants, dishes, meal, light)
    return build_restaurant_search_result(restaurants, dishes, location)


def get_menu_for_user(
    db: Session, user: User, restaurant_id: str, *,
    exclude_allergen: list[str] | None = None,
    budget: int | None = None,
    under: bool = False,
) -> MenuResult | None:
    restaurant = get_restaurant_by_id(db, restaurant_id)
    if restaurant is None:
        return None

    allergens, current_budget, current_under = get_current_order_restrictions(db, user.id)
    limit, strict = resolve_discovery_budget(current_budget, current_under, budget, under)
    dishes = list_menu_dishes(
        db, restaurant_id, diet=user.diet,
        saved_allergens=user.allergens + allergens,
        requested_allergens=exclude_allergen,
    )
    eligible = [
        DishResponse.model_validate(dish) for dish in dishes
        if is_price_within_budget(
            dish.price, user.default_budget, requested_budget=limit, under=strict
        )
    ]
    return MenuResult(
        restaurant_id=restaurant.id, restaurant_name=restaurant.name,
        is_open=restaurant.is_open, dishes=eligible,
    )
