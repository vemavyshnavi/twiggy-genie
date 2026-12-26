"""Typed results of the MCP tools. The MCP SDK publishes these as each tool's output schema.

Every tool returns `ok`. On failure the result has `error_code`, `error` and sometimes `details`
instead of the tool's normal fields, which is why those fields are not required.
"""

from typing import Any, Optional

from typing_extensions import NotRequired, TypedDict


class ToolResult(TypedDict):
    ok: bool
    error_code: NotRequired[str]
    error: NotRequired[str]
    details: NotRequired[dict[str, Any]]


class Profile(TypedDict):
    id: int
    email: str
    name: str
    diet: str
    allergens: list[str]
    city: str
    address_label: str
    lat: float
    lng: float
    max_budget: Optional[float]
    created_at: str


class CatalogueSecurity(TypedDict):
    prompt_injection_neutralized: bool
    findings_count: int


class Restaurant(TypedDict):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    security: CatalogueSecurity
    distance_km: NotRequired[float]
    estimated_travel_minutes: NotRequired[int]
    eta_minutes: NotRequired[int]


class Dish(TypedDict):
    id: str
    restaurant_id: str
    restaurant_name: Optional[str]
    restaurant_city: Optional[str]
    restaurant_cuisine: Optional[str]
    restaurant_is_open: bool
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: float
    prep_minutes: int
    rating: float
    distance_km: NotRequired[float]
    travel_minutes: NotRequired[int]
    eta_minutes: NotRequired[int]
    is_safe_for_user: NotRequired[bool]
    safety_warnings: NotRequired[list[str]]
    estimated_total_with_fees: NotRequired[float]
    estimated_gst: NotRequired[float]
    estimated_delivery_fee: NotRequired[float]


class CartItem(TypedDict):
    dish_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    unit_price: float
    quantity: int
    line_total: float
    prep_minutes: int
    is_safe_for_user: bool


class Cart(TypedDict):
    restaurant: Optional[Restaurant]
    items: list[CartItem]
    item_count: int
    subtotal: float
    gst: float
    delivery_fee: float
    total: float
    distance_km: float
    prep_minutes: NotRequired[int]
    travel_minutes: NotRequired[int]
    eta_minutes: Optional[int]
    warnings: list[str]
    requires_high_value_confirm: bool


class OrderItem(TypedDict):
    dish_id: str
    name: str
    unit_price: float
    quantity: int
    line_total: float


class OrderEvent(TypedDict):
    status: str
    timestamp: str
    note: str


class Order(TypedDict):
    id: str
    restaurant_id: str
    restaurant_name: str
    status: str
    delivery_address: str
    subtotal: float
    gst: float
    delivery_fee: float
    total: float
    eta_minutes: int
    status_history: list[OrderEvent]
    items: list[OrderItem]
    created_at: str
    updated_at: str


class ProfileResult(ToolResult):
    profile: NotRequired[Profile]


class RestaurantsResult(ToolResult):
    city: NotRequired[str]
    count: NotRequired[int]
    restaurants: NotRequired[list[Restaurant]]


class MenuResult(ToolResult):
    restaurant: NotRequired[Restaurant]
    total_dishes_on_menu: NotRequired[int]
    returned_count: NotRequired[int]
    dishes: NotRequired[list[Dish]]


class DishesResult(ToolResult):
    count: NotRequired[int]
    dishes: NotRequired[list[Dish]]


class CartResult(ToolResult):
    cart: NotRequired[Cart]


class PreviewResult(ToolResult):
    confirmation_id: NotRequired[str]
    confirmation_token: NotRequired[str]
    expires_at: NotRequired[str]
    delivery_address: NotRequired[str]
    summary: NotRequired[Cart]
    requires_high_value_confirm: NotRequired[bool]
    high_value_threshold: NotRequired[int]
    next_step: NotRequired[str]


class OrderResult(ToolResult):
    order: NotRequired[Order]


class OrdersResult(ToolResult):
    orders: NotRequired[list[Order]]
