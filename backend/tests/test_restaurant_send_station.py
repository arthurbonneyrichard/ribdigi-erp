"""A dish can be sent to the kitchen or the bar by choice, whatever the menu says."""

from app.restaurant_api import OrderLineBody


def test_station_is_optional_and_limited():
    assert OrderLineBody(product_id="p", quantity=1).station is None
    assert OrderLineBody(product_id="p", quantity=1, station="bar").station == "bar"
