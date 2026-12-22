"""
Web Module for Stock Analyzer.
Web 模块 - 提供 Web 界面和 API
"""

from .schemas import (
    BacktestRequest,
    BacktestResponse,
    MarketTimingResponse,
    PortfolioRequest,
    PortfolioResponse,
    ScanRequest,
    ScanResponse,
    SectorResponse,
)

__all__ = [
    "BacktestRequest",
    "BacktestResponse",
    "MarketTimingResponse",
    "PortfolioRequest",
    "PortfolioResponse",
    "ScanRequest",
    "ScanResponse",
    "SectorResponse",
    "app",
    "run_server",
]


def __getattr__(name):
    # Accounting and simulators can be imported without registering API routes.
    if name in ("app", "run_server"):
        from . import api

        return getattr(api, name)
    raise AttributeError(name)
