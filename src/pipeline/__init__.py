"""
Pipeline package — orchestrates collection, normalisation, deduplication,
filtering, scam detection, ranking, and export.
"""
from __future__ import annotations

from src.pipeline.collector import JobCollector
from src.pipeline.deduplicator import JobDeduplicator
from src.pipeline.exporter import JobExporter
from src.pipeline.filter_engine import FilterEngine
from src.pipeline.normalizer import JobNormalizer
from src.pipeline.ranking import JobRanker
from src.pipeline.scam_detector import ScamDetector

__all__ = [
    "JobCollector",
    "JobDeduplicator",
    "JobExporter",
    "FilterEngine",
    "JobNormalizer",
    "JobRanker",
    "ScamDetector",
]
