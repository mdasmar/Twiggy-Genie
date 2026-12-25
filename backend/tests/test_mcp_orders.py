import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

from mcp import Client
from mcp.client.oauth import BearerAuth
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Order, OrderConfirmation
from app.security import create_access_token


def client_for(url, owner):
    return Client(url, auth=BearerAuth(create_access_token(owner)), mode="legacy")


async def call(client, tool, **arguments):
    response = await client.call_tool(tool, arguments)
    assert not response.is_error, response.content
    assert response.structured_content is not None
    return response.structured_content


async def reject(client, tool, message="", **arguments):
    response = await client.call_tool(tool, arguments)
    assert response.is_error
    assert not response.structured_content
    assert message in response.content[0].text


def test_mcp_edit_cart(live_mcp_url, committed_cart_owner):
    async def run():
        async with client_for(live_mcp_url, committed_cart_owner) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            for name in ("view_cart", "update_cart", "preview_order", "place_order",
                         "track_order", "cancel_order"):
                assert tools[name].output_schema["type"] == "object"
                assert "user_id" not in tools[name].input_schema["properties"]
            assert "confirmation_id" in tools["place_order"].input_schema["required"]
            assert "current_budget" in tools["view_cart"].output_schema["properties"]
            empty = await call(client, "view_cart")
            assert empty == dict(restaurant_id=None, items=[], total=0, revision=0,
                                 current_allergens=[], current_budget=None, budget_under=False)
            await reject(client, "preview_order", "empty cart")
            await reject(client, "update_cart", action="clear", dish_id="D0001")
            await reject(client, "update_cart", action="remove")
            await reject(client, "update_cart", action="set_quantity", dish_id="D0001", quantity=True)
            await call(client, "add_to_cart", dish_id="D0001", quantity=1)
            updated = await call(client, "update_cart", action="set_quantity",
                                 dish_id="D0001", quantity=2)
            assert updated["total"] == 686
            await reject(client, "update_cart", "diet", action="replace",
                         dish_id="D0001", replacement_dish_id="D0002")
            replaced = await call(client, "update_cart", action="replace",
                                  dish_id="D0001", replacement_dish_id="D0003")
            assert replaced["items"][0]["dish_id"] == "D0003"
            assert replaced["items"][0]["quantity"] == 2
            removed = await call(client, "update_cart", action="remove", dish_id="D0003")
            assert removed["items"] == []
            await call(client, "add_to_cart", dish_id="D0001", quantity=1)
            cleared = await call(client, "update_cart", action="clear")
            assert cleared["items"] == [] and cleared["total"] == 0

    asyncio.run(run())


def test_mcp_restriction_edits(live_mcp_url, committed_cart_owner):
    async def run():
        async with client_for(live_mcp_url, committed_cart_owner) as client:
            async def change(**values):
                return await call(client, "update_cart", action="set_restrictions",
                                  restrictions=values)

            await change(budget={"amount": 343, "under": True})
            await change(allergens=["peanut"])
            before = await call(client, "view_cart")
            assert before["current_allergens"] == ["peanut"]
            assert before["current_budget"] == 343 and before["budget_under"]
            await reject(client, "add_to_cart", "restricted allergen", dish_id="D0010", quantity=1)
            await change(allergens=[])
            await reject(client, "add_to_cart", "budget", dish_id="D0001", quantity=1)
            await change(budget={"amount": 343})
            await call(client, "add_to_cart", dish_id="D0001", quantity=1)
            saved = await call(client, "view_cart")
            await reject(client, "update_cart", "budget", action="set_quantity",
                         dish_id="D0001", quantity=2)
            assert await call(client, "view_cart") == saved
            await change(budget=None)
            assert (await call(client, "view_cart"))["current_budget"] is None

    asyncio.run(run())


def test_mcp_order_ownership(live_mcp_url, committed_cart_owner, second_cart_owner):
    async def run():
        async with (
            client_for(live_mcp_url, committed_cart_owner) as owner,
            client_for(live_mcp_url, second_cart_owner) as other,
        ):
            await call(owner, "add_to_cart", dish_id="D0001", quantity=1)
            assert (await call(other, "view_cart"))["items"] == []
            await call(other, "add_to_cart", dish_id="D0001", quantity=1)
            preview = await call(owner, "preview_order")
            assert preview["total"] == 343 and preview["delivery"]["eta_minutes"] > 0
            assert preview["items"][0]["dish_id"] == "D0001"
            assert not preview["requires_additional_confirmation"]
            args = {"confirmation_id": preview["confirmation_id"]}
            await reject(other, "place_order", "Invalid confirmation", **args)
            placed = (await call(owner, "place_order", **args))["result"]
            assert placed["status"] == "PLACED" and placed["total"] == 343
            order_id = placed["order_id"]
            await reject(owner, "place_order", **args)
            assert (await call(owner, "view_cart"))["items"] == []
            for tool in ("track_order", "cancel_order"):
                await reject(other, tool, "Order not found", order_id=order_id)
            tracked = await call(owner, "track_order", order_id=order_id)
            assert tracked["items"] == preview["items"]
            assert tracked["status"] in ("PLACED", "ACCEPTED")
            cancelled = await call(owner, "cancel_order", order_id=order_id)
            assert cancelled["status"] == "CANCELLED"
            assert (await call(owner, "track_order", order_id=order_id))["status"] == "CANCELLED"
            await reject(owner, "cancel_order", "already cancelled", order_id=order_id)

    asyncio.run(run())


def test_mcp_confirmation_rejections(live_mcp_url, committed_cart_owner):
    async def run():
        async with client_for(live_mcp_url, committed_cart_owner) as client:
            await call(client, "add_to_cart", dish_id="D0001", quantity=1)
            await reject(client, "place_order")
            await reject(client, "place_order", "Invalid confirmation", confirmation_id=str(uuid4()))
            first = await call(client, "preview_order")
            await call(client, "update_cart", action="set_quantity", dish_id="D0001", quantity=2)
            await reject(client, "place_order", "Cart has changed",
                         confirmation_id=first["confirmation_id"])
            fresh = await call(client, "preview_order")
            with SessionLocal.begin() as db:
                saved = db.get(OrderConfirmation, UUID(fresh["confirmation_id"]))
                assert saved.expires_at - saved.created_at == timedelta(minutes=5)
                saved.created_at -= timedelta(minutes=6)
                saved.expires_at -= timedelta(minutes=6)
            await reject(client, "place_order", "expired", confirmation_id=fresh["confirmation_id"])
            assert (await call(client, "view_cart"))["total"] == 686
            with SessionLocal() as db:
                assert db.scalar(select(Order.id).where(Order.user_id == committed_cart_owner)) is None

    asyncio.run(run())


def test_mcp_high_value_order(live_mcp_url, committed_cart_owner):
    async def run():
        async with client_for(live_mcp_url, committed_cart_owner) as client:
            await call(client, "update_cart", action="set_restrictions",
                       restrictions={"budget": {"amount": 2500}})
            await call(client, "add_to_cart", dish_id="D0001", quantity=6)
            preview = await call(client, "preview_order")
            assert preview["total"] == 2058 and preview["requires_additional_confirmation"]
            args = {"confirmation_id": preview["confirmation_id"]}
            first = (await call(client, "place_order", **args))["result"]
            assert first["status"] == "ADDITIONAL_CONFIRMATION_REQUIRED"
            assert first["expires_at"] == preview["expires_at"]
            assert first["confirmation_id"] == args["confirmation_id"]
            assert (await call(client, "place_order", **args))["result"] == first
            await reject(client, "place_order", "Invalid second confirmation",
                         second_confirmation_id=str(uuid4()), **args)
            assert (await call(client, "view_cart"))["total"] == 2058
            with SessionLocal() as db:
                assert db.scalar(select(Order.id).where(Order.user_id == committed_cart_owner)) is None
            args["second_confirmation_id"] = first["second_confirmation_id"]
            placed = (await call(client, "place_order", **args))["result"]
            assert placed["status"] == "PLACED" and placed["total"] == 2058
            cart = await call(client, "view_cart")
            assert not cart["items"] and cart["current_budget"] is None
            with SessionLocal.begin() as db:
                order = db.scalars(select(Order).where(Order.user_id == committed_cart_owner)).one()
                assert order.id == placed["order_id"]
                order.placed_at -= timedelta(seconds=130)
            await reject(client, "cancel_order", "cannot be cancelled", order_id=placed["order_id"])
            tracked = await call(client, "track_order", order_id=placed["order_id"])
            assert tracked["status"] == "DELIVERED"

    asyncio.run(run())
