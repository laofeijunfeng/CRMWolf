"""Registered analytics themes and the unified semantic registry.

``DEFAULT_SEMANTIC_REGISTRY`` and ``DATA_SEMANTIC_REGISTRY`` are the same unified registry (the five core
themes plus leads since CRM-292 and business journeys since CRM-305) so 2.0 replay and the 3.0 loop share
one metadata truth. Adding an object means adding one theme module and listing it in ``THEMES``.
"""

from __future__ import annotations

from app.services.agent.bi.semantic_registry import SemanticRegistry
from app.services.agent.bi.themes.business_journey import BUSINESS_JOURNEY_THEME
from app.services.agent.bi.themes.contract import CONTRACT_THEME
from app.services.agent.bi.themes.customer import CUSTOMER_THEME
from app.services.agent.bi.themes.customer_activity import CUSTOMER_ACTIVITY_THEME
from app.services.agent.bi.themes.invoice import INVOICE_THEME
from app.services.agent.bi.themes.lead import LEAD_THEME
from app.services.agent.bi.themes.opportunity import OPPORTUNITY_THEME
from app.services.agent.bi.themes.payment import PAYMENT_PLAN_THEME, PAYMENT_THEME

THEMES = (
    CUSTOMER_THEME,
    OPPORTUNITY_THEME,
    CONTRACT_THEME,
    PAYMENT_PLAN_THEME,
    PAYMENT_THEME,
    LEAD_THEME,
    BUSINESS_JOURNEY_THEME,
    INVOICE_THEME,
    CUSTOMER_ACTIVITY_THEME,
)
DATA_THEMES = THEMES
DATA_SEMANTIC_REGISTRY = SemanticRegistry(DATA_THEMES)
DEFAULT_SEMANTIC_REGISTRY = DATA_SEMANTIC_REGISTRY
