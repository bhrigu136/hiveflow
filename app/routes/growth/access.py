"""Growth tracker access."""

from flask import flash, redirect, url_for
from flask_login import current_user

from app.tracker_models import (
    GrowthPlan,
)


def _get_plan_or_404(plan_id):
    return GrowthPlan.query.filter_by(id=plan_id, user_id=current_user.id).first_or_404()


def plan_record(model, plan, record_id, **filters):
    """Only resolve child records inside the authorized plan."""
    return model.query.filter_by(id=record_id, plan_id=plan.id, **filters).first_or_404()


def _require_module(plan, name):
    """Redirect to the dashboard if the plan doesn't include this section."""
    if name not in plan.modules:
        flash("That section is not part of this plan.", "info")
        return redirect(url_for("tracker.dashboard", plan_id=plan.id))
    return None
