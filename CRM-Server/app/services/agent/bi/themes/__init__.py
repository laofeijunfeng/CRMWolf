"""Registered analytics themes and the default semantic registry."""

from __future__ import annotations

from app.services.agent.bi.semantic_registry import SemanticRegistry
from app.services.agent.bi.themes.contract import CONTRACT_THEME
from app.services.agent.bi.themes.customer import CUSTOMER_THEME
from app.services.agent.bi.themes.opportunity import OPPORTUNITY_THEME
from app.services.agent.bi.themes.payment import PAYMENT_PLAN_THEME, PAYMENT_THEME

THEMES = (CUSTOMER_THEME, OPPORTUNITY_THEME, CONTRACT_THEME, PAYMENT_PLAN_THEME, PAYMENT_THEME)
DEFAULT_SEMANTIC_REGISTRY = SemanticRegistry(THEMES)
