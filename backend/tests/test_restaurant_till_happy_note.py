"""The till is told which happy hours are running, so an unsent ticket can say so."""

from datetime import datetime

from app import models as m
from app import restaurant


def _tenant(rules):
    return m.Tenant(timezone="Africa/Accra", document_numbering={restaurant.HAPPY_KEY: rules})


def _rule(**extra):
    return {"name": "Evening", "percent": 20, "days": ["sat"], "start": "17:00", "end": "19:00", "product_ids": ["a"], "active": True, **extra}


def test_running_rule_is_listed_with_its_dishes():
    got = restaurant.happy_hours_running(_tenant([_rule()]), datetime(2026, 12, 5, 18, 0))
    assert got == [{"name": "Evening", "percent": 20.0, "product_ids": ["a"]}]


def test_rule_outside_its_hours_or_switched_off_is_not_listed():
    assert restaurant.happy_hours_running(_tenant([_rule()]), datetime(2026, 12, 5, 20, 0)) == []
    assert restaurant.happy_hours_running(_tenant([_rule(active=False)]), datetime(2026, 12, 5, 18, 0)) == []
