"""
Documents package: CV updater, cover letter generator, ATS optimizer, templates.
"""
from src.documents.ats_optimizer import ATSOptimizer
from src.documents.templates import TemplateRenderer
from src.documents.cv_updater import CVUpdater
from src.documents.cover_letter_generator import CoverLetterGenerator

__all__ = [
    "ATSOptimizer",
    "TemplateRenderer",
    "CVUpdater",
    "CoverLetterGenerator",
]
