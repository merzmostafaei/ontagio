"""The one question of phase 1 to an AI of the whole installation. The agents of runner.py have replaced it.

Its settings are still accepted, so that a settings file goes on working in both releases; they do nothing here. Its tables stay for the
release before (docs/decisions.md)."""

DEFAULTS = {"enabled": False, "api_key": "", "url": "https://api.anthropic.com/v1/messages", "model": "claude-haiku-5-5", "input_price": 100_000, "output_price": 500_000, "price_checked": "2026-12-25",
            "month_cap": 5_000_000, "org_month_cap": 1_000_000, "timeout_seconds": 20, "at_once": 2}


def setup(app, ctx):
    pass
