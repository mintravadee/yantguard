"""Legacy USD rates per million tokens, seeded once into versioned storage."""

PRICES = {
    "openai/gpt-oss-20b": (0.075, 0.30),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    # Gemini: Google's paid-tier list prices (checked 2026-12-03)
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.6-flash": (0.75, 3.75),   # introductory price through 2026-12-31, then 1.50 / 7.50
    "gemini-3.7-flash": (0.75, 3.75),   # introductory price through 2026-12-31, then 1.50 / 7.50
    "gemini-3.8-flash": (0.75, 3.75),   # introductory price through the end of 2026
    "gemini-2.5-flash": (0.30, 2.50),
}
