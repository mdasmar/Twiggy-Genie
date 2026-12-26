from decimal import Decimal
from uuid import UUID
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field, StringConstraints
from app import checkout, orders, preferences
from app.cart import (
    CartBudgetExceeded,
    CartDishIneligible,
    CartDishNotFound,
    CartItemNotFound,
    CartQuantityError,
    CartRestaurantConflict,
    add_cart_item,
    clear_cart,
    get_cart_view,
    replace_cart_item,
    update_cart_item_quantity,
    update_cart_restrictions,
)
from app.discovery import UnresolvedAllergensError
from app.discovery import get_menu_for_user
from app.discovery import search_restaurants_for_user
from app.meals import Meal
from app.mcp_auth import mcp_user_session
from app.schemas import AdditionalConfirmationResponse, OrderPlacementResponse
from app.schemas import CartResponse, CartRestrictionsUpdateRequest, CartViewResponse
from app.schemas import OrderDetailResponse, OrderPreviewResponse, OrderSummaryResponse
from app.schemas import MenuResult
from app.schemas import RestaurantSearchResult

CART_ERRORS = (
    CartBudgetExceeded,
    CartDishIneligible,
    CartDishNotFound,
    CartItemNotFound,
    CartQuantityError,
    CartRestaurantConflict,
)

mcp = MCPServer(
    name="Twiggy Genie",
    description="Food discovery, cart management and order placement.",
)


def build_allergen_tool_error(exc: UnresolvedAllergensError) -> ToolError:
    messages = []
    if "ambiguous" in exc.unresolved.values():
        messages.append("Clarify nuts as peanut, tree_nut or both.")
    if "unsupported" in exc.unresolved.values():
        messages.append("The catalogue lacks data for some requested allergens.")
    return ToolError(" ".join(messages))


@mcp.tool(structured_output=True)
def search_restaurants(
    ctx: Context,
    city: str | None = None, cuisine: str | None = None,
    min_rating: Annotated[Decimal, Field(ge=0, le=5)] | None = None,
    dish_name: str | None = None,
    diet: Literal["veg", "nonveg", "jain", "eggetarian"] | None = None,
    exclude_allergen: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]] | None = None,
    budget: Annotated[int, Field(gt=0)] | None = None,
    under: bool = False, spicy_only: bool = False,
    max_eta_minutes: Annotated[int, Field(gt=0)] | None = None,
    meal: Meal | None = None, light: bool = False,
) -> RestaurantSearchResult:
    """Search open restaurants and eligible dishes using saved filters. Optional meal ranks currently open choices."""
    try:
        with mcp_user_session(ctx) as (db, user):
            return search_restaurants_for_user(
                db, user, city=city, cuisine=cuisine, min_rating=min_rating,
                dish_name=dish_name, diet=diet, exclude_allergen=exclude_allergen,
                budget=budget, under=under, spicy_only=spicy_only,
                max_eta_minutes=max_eta_minutes, meal=meal, light=light,
            )
    except UnresolvedAllergensError as exc:
        raise build_allergen_tool_error(exc) from None


@mcp.tool(structured_output=True)
def get_menu(
    ctx: Context,
    restaurant_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1)
    ],
    exclude_allergen: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    ] | None = None,
    budget: Annotated[int, Field(gt=0)] | None = None,
    under: bool = False,
) -> MenuResult:
    """Retrieve a restaurant's menu respecting dietary, allergen and budget restrictions."""
    try:
        with mcp_user_session(ctx) as (db, user):
            menu = get_menu_for_user(
                db, user, restaurant_id,
                exclude_allergen=exclude_allergen,
                budget=budget, under=under,
            )
            if menu is None:
                raise ToolError("Restaurant not found.")
            return menu
    except UnresolvedAllergensError as exc:
        raise build_allergen_tool_error(exc) from None


@mcp.tool(structured_output=True)
def add_to_cart(
    ctx: Context,
    dish_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1)
    ],
    quantity: Annotated[int, Field(gt=0, strict=True)],
) -> CartResponse:
    """Add a dish to the authenticated user's cart or increase its quantity."""
    try:
        with mcp_user_session(ctx) as (db, user):
            return add_cart_item(db, user.id, dish_id, quantity)
    except UnresolvedAllergensError as exc:
        raise build_allergen_tool_error(exc) from None
    except CART_ERRORS as exc:
        raise ToolError(str(exc)) from None


@mcp.tool(structured_output=True)
def view_cart(ctx: Context) -> CartViewResponse:
    """Read your cart, total and current-order restrictions without changing them."""
    with mcp_user_session(ctx) as (db, user):
        return get_cart_view(db, user.id)


DishID = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
OrderID = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]


@mcp.tool(structured_output=True)
def get_preferences(
    ctx: Context,
    mode: Literal["last", "usual", "recommend", "restaurants"],
    dinner: bool = False,
) -> preferences.Preference:
    """Recall your delivered orders or suggest a currently eligible past basket. Read only."""
    try:
        with mcp_user_session(ctx) as (db, user):
            return preferences.preferences(db, user, mode, dinner)
    except UnresolvedAllergensError as exc:
        raise build_allergen_tool_error(exc) from None


@mcp.tool(structured_output=True)
def update_cart(
    ctx: Context,
    action: Literal["set_quantity", "remove", "replace", "clear", "set_restrictions", "repeat"],
    order_id: OrderID | None = None,
    dish_id: DishID | None = None,
    quantity: Annotated[int, Field(strict=True, ge=0, le=2_147_483_647)] | None = None,
    replacement_dish_id: DishID | None = None,
    restrictions: CartRestrictionsUpdateRequest | None = None,
) -> CartResponse:
    """Set quantity, remove or replace by dish_id, clear items, or set_restrictions.
    Repeat a delivered order into an empty cart with action repeat and order_id.
    Supply only the action's fields. Omitted restrictions persist. Use allergens=[]
    or budget=null to reset an override. Use view_cart to inspect restrictions.
    """
    required = {
        "set_quantity": {"dish_id", "quantity"},
        "remove": {"dish_id"},
        "replace": {"dish_id", "replacement_dish_id"},
        "clear": set(),
        "repeat": {"order_id"},
        "set_restrictions": {"restrictions"},
    }
    fields = dict(order_id=order_id, dish_id=dish_id, quantity=quantity,
                  replacement_dish_id=replacement_dish_id, restrictions=restrictions)
    if {key for key, value in fields.items() if value is not None} != required[action]:
        expected = ", ".join(sorted(required[action])) or "no additional fields"
        raise ToolError(f"{action} expects exactly {expected}.")
    try:
        with mcp_user_session(ctx) as (db, user):
            if action == "repeat":
                return preferences.repeat_order(db, user.id, order_id)
            if action == "clear":
                return clear_cart(db, user.id)
            if action == "set_restrictions":
                if not restrictions.model_fields_set:
                    raise ToolError("Provide allergens or budget in restrictions.")
                return update_cart_restrictions(db, user.id, restrictions)
            if action == "replace":
                return replace_cart_item(db, user.id, dish_id, replacement_dish_id)
            if action == "remove":
                quantity = 0
            return update_cart_item_quantity(db, user.id, dish_id, quantity)
    except CartBudgetExceeded as exc:
        mode = "under" if exc.under else "up to"
        raise ToolError(f"{exc}: {exc.total}, {mode} {exc.limit}.") from None
    except UnresolvedAllergensError as exc:
        raise build_allergen_tool_error(exc) from None
    except CART_ERRORS as exc:
        raise ToolError(str(exc)) from None


CHECKOUT_ERRORS = CART_ERRORS + (
    checkout.EmptyCartError, checkout.DeliveryLocationError,
    checkout.ConfirmationConsumedError, checkout.ConfirmationExpiredError,
    checkout.InvalidConfirmationError, checkout.StaleConfirmationError,
)


@mcp.tool(structured_output=True)
def preview_order(ctx: Context) -> OrderPreviewResponse:
    """Validate the cart and show the order for approval. No order is placed."""
    try:
        with mcp_user_session(ctx) as (db, user):
            return checkout.preview_order(db, user.id)
    except UnresolvedAllergensError as exc:
        raise build_allergen_tool_error(exc) from None
    except CHECKOUT_ERRORS as exc:
        raise ToolError(str(exc)) from None


@mcp.tool(structured_output=True)
def place_order(
    ctx: Context, confirmation_id: UUID, second_confirmation_id: UUID | None = None,
) -> OrderPlacementResponse | AdditionalConfirmationResponse:
    """Submit a user-approved preview. If result.status is ADDITIONAL_CONFIRMATION_REQUIRED,
    obtain separate approval before submitting both IDs together.
    """
    try:
        with mcp_user_session(ctx) as (db, user):
            return orders.place_order(db, user.id, confirmation_id, second_confirmation_id)
    except UnresolvedAllergensError as exc:
        raise build_allergen_tool_error(exc) from None
    except CHECKOUT_ERRORS as exc:
        raise ToolError(str(exc)) from None


@mcp.tool(structured_output=True)
def track_order(ctx: Context, order_id: OrderID) -> OrderDetailResponse:
    """Get your order details and current delivery status."""
    try:
        with mcp_user_session(ctx) as (db, user):
            return orders.get_order_detail(db, user.id, order_id)
    except orders.OrderNotFound as exc:
        raise ToolError(str(exc)) from None


@mcp.tool(structured_output=True)
def cancel_order(ctx: Context, order_id: OrderID) -> OrderSummaryResponse:
    """Cancel your order while it is PLACED or ACCEPTED."""
    try:
        with mcp_user_session(ctx) as (db, user):
            return orders.cancel_order(db, user.id, order_id)
    except (orders.OrderNotFound, orders.OrderCancellationError) as exc:
        raise ToolError(str(exc)) from None
