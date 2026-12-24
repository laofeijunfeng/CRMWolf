"""Registered analytics themes and the default semantic registry.

``DEFAULT_SEMANTIC_REGISTRY`` stays the five themes the 2.0 entry reads. ``DATA_SEMANTIC_REGISTRY``
is the 3.0 data foundation registry (CRM-292): the same five themes plus the objects registered for
the loop (leads since CRM-292, business journeys since CRM-305). Adding an object means adding one theme
module and listing it in ``DATA_THEMES``.
"""

from __future__ import annotations

from app.services.agent.bi.semantic_registry import SemanticRegistry
from app.services.agent.bi.themes.business_journey import BUSINESS_JOURNEY_THEME
from app.services.agent.bi.themes.contract import CONTRACT_THEME
from app.services.agent.bi.themes.customer import CUSTOMER_THEME
from app.services.agent.bi.themes.lead import LEAD_THEME
from app.services.agent.bi.themes.opportunity import OPPORTUNITY_THEME
from app.services.agent.bi.themes.payment import PAYMENT_PLAN_THEME, PAYMENT_THEME

THEMES = (CUSTOMER_THEME, OPPORTUNITY_THEME, CONTRACT_THEME, PAYMENT_PLAN_THEME, PAYMENT_THEME)
DEFAULT_SEMANTIC_REGISTRY = SemanticRegistry(THEMES)

DATA_THEMES = (*THEMES, LEAD_THEME, BUSINESS_JOURNEY_THEME)
DATA_SEMANTIC_REGISTRY = SemanticRegistry(DATA_THEMES)
