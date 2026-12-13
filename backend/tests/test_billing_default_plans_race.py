"""The billing page asks for several things at once. On a new install, two of those requests can
both find no plans and both try to create them; the loser must not fail with "record already exists".
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app import models as m
from app import saas_billing as billing_svc


@pytest.mark.asyncio
async def test_losing_the_race_to_create_default_plans_is_not_an_error(db_session, monkeypatch):
    await billing_svc.ensure_default_plans(db_session)
    await db_session.commit()
    count = select(func.count()).select_from(m.PlatformBillingPlan)
    saved = (await db_session.execute(count)).scalar_one()
    assert saved > 0

    # Act like the second request: it looked before the first one had saved anything.
    real_execute = db_session.execute
    looked = []

    class NothingYet:
        def first(self):
            return None

    async def execute(*args, **kwargs):
        if not looked:
            looked.append(True)
            return NothingYet()
        return await real_execute(*args, **kwargs)

    monkeypatch.setattr(db_session, "execute", execute)
    await billing_svc.ensure_default_plans(db_session)
    await db_session.commit()

    assert (await db_session.execute(count)).scalar_one() == saved
