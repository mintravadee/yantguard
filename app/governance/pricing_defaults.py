"""Legacy USD rates per million tokens, seeded once into versioned storage."""

from decimal import Decimal

PRICES = {
    "openai/gpt-oss-20b": (Decimal("0.075"), Decimal("0.3")),
    "openai/gpt-oss-120b": (Decimal("0.15"), Decimal("0.6")),
    "llama-3.1-8b-instant": (Decimal("0.05"), Decimal("0.08")),
    "llama-3.3-70b-versatile": (Decimal("0.59"), Decimal("0.79")),
    # Gemini: Google's paid-tier list prices (checked 2026-12-03)
    "gemini-3.5-flash-lite": (Decimal("0.3"), Decimal("2.5")),
    "gemini-3.5-flash": (Decimal("1.5"), Decimal("9.0")),
    "gemini-3.6-flash": (Decimal("0.75"), Decimal("3.75")),   # introductory price through 2026-12-31, then 1.50 / 7.50
    "gemini-3.7-flash": (Decimal("0.75"), Decimal("3.75")),   # introductory price through 2026-12-31, then 1.50 / 7.50
    "gemini-3.8-flash": (Decimal("0.75"), Decimal("3.75")),   # introductory price through the end of 2026
    "gemini-2.5-flash": (Decimal("0.3"), Decimal("2.5")),
}
