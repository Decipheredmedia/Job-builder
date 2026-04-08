#!/usr/bin/env python3
"""
Job Hunter NL — Entry point
"""
from config.logging_config import setup_logging
from config.settings import get_settings
from src.cli.commands import app

if __name__ == "__main__":
    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    app()
