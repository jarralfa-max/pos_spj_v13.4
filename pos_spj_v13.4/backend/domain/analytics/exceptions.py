"""Domain exceptions for the analytics/BI bounded context."""

from __future__ import annotations


class AnalyticsDomainError(Exception):
    """Base for analytics/BI rule violations."""


class AnalyticsPermissionDeniedError(AnalyticsDomainError):
    pass


class MetricNotFoundError(AnalyticsDomainError):
    pass


class AnalyticsQueryError(AnalyticsDomainError):
    """Una consulta de BI falló. Se propaga para que la pantalla diga "error"
    en vez de pintar un $0 indistinguible de un periodo sin movimiento
    (SDLC-BI-002)."""


class MetricLineageUnavailableError(AnalyticsDomainError):
    pass


class RecommendationExpiredError(AnalyticsDomainError):
    pass


class ScopeViolationError(AnalyticsDomainError):
    """Raised when a query/recommendation/alert would cross the caller's
    analytical scope (§62: OWN/TEAM/BRANCH/TERRITORY/REGION/COMPANY/ALL)."""
