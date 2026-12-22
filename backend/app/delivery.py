from decimal import Decimal
from math import asin, ceil, cos, isfinite, radians, sin, sqrt
from typing import Literal

EARTH_RADIUS_KM = 6371.0
DEFAULT_DELIVERY_SPEED_KMH = 20.0


# Mean coordinates of the 20 supplied restaurants per city, rounded to 5 decimals.
CITY_REFERENCE_COORDINATES: dict[str, tuple[float, float]] = {
    "bengaluru": (12.96801, 77.58710),
    "chennai": (13.06893, 80.27467),
    "delhi": (28.62248, 77.21457),
    "hyderabad": (17.38923, 78.48036),
    "mumbai": (19.05897, 72.87822),
    "pune": (18.51159, 73.87447),
}


def haversine_distance_km(
    start_lat: Decimal | float,
    start_lng: Decimal | float,
    end_lat: Decimal | float,
    end_lng: Decimal | float,
) -> float:
    start_lat_rad = radians(float(start_lat))
    end_lat_rad = radians(float(end_lat))
    lat_delta = end_lat_rad - start_lat_rad
    lng_delta = radians(float(end_lng) - float(start_lng))

    haversine = (
        sin(lat_delta / 2) ** 2
        + cos(start_lat_rad) * cos(end_lat_rad) * sin(lng_delta / 2) ** 2
    )
    central_angle = 2 * asin(sqrt(min(1.0, haversine)))
    return EARTH_RADIUS_KM * central_angle


def estimate_delivery_minutes(
    distance_km: float,
    prep_minutes: int,
    *,
    speed_kmh: float = DEFAULT_DELIVERY_SPEED_KMH,
) -> int:
    if not isfinite(distance_km) or distance_km < 0:
        raise ValueError("Distance must be finite and nonnegative")
    if prep_minutes < 0:
        raise ValueError("Preparation time cannot be negative")
    if not isfinite(speed_kmh) or speed_kmh <= 0:
        raise ValueError("Delivery speed must be finite and positive")

    travel_minutes = distance_km / speed_kmh * 60
    return ceil(prep_minutes + travel_minutes)


def get_city_reference_coordinates(city: str) -> tuple[float, float] | None:
    return CITY_REFERENCE_COORDINATES.get(city.strip().lower())


def resolve_delivery_location(
    city: str,
    lat: Decimal | None,
    lng: Decimal | None,
    *,
    is_eval: bool,
) -> tuple[float, float, Literal["profile", "city_reference"]] | None:
    if lat is not None and lng is not None:
        return float(lat), float(lng), "profile"
    if lat is not None or lng is not None or not is_eval:
        return None

    reference = get_city_reference_coordinates(city)
    if reference is None:
        return None

    return reference[0], reference[1], "city_reference"


def estimate_dish_delivery(
    restaurant_lat: Decimal | float,
    restaurant_lng: Decimal | float,
    prep_minutes: int,
    location: tuple[float, float, Literal["profile", "city_reference"]] | None,
    *,
    speed_kmh: float = DEFAULT_DELIVERY_SPEED_KMH,
) -> tuple[float, int, Literal["profile", "city_reference"]] | None:
    if location is None:
        return None

    user_lat, user_lng, source = location
    distance_km = haversine_distance_km(
        restaurant_lat, restaurant_lng, user_lat, user_lng
    )
    eta_minutes = estimate_delivery_minutes(
        distance_km, prep_minutes, speed_kmh=speed_kmh
    )
    return distance_km, eta_minutes, source
