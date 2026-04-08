"""
Cross-platform deduplication using rapidfuzz.
Groups listings by similarity → assigns duplicate_cluster_id.
Keeps best (highest quality_score) from each cluster.
"""
from __future__ import annotations

import hashlib
from typing import Optional

from rapidfuzz import fuzz

from src.models.job_posting import JobPosting
from src.utils.logger import get_logger


class JobDeduplicator:
    """Two-pass deduplicator: exact URL match then fuzzy title+company grouping."""

    def __init__(
        self,
        title_threshold: int = 85,
        desc_threshold: int = 90,
    ) -> None:
        self.title_threshold = title_threshold
        self.desc_threshold = desc_threshold
        self.logger = get_logger("pipeline.deduplicator")

    # ── Public API ────────────────────────────────────────────────────────────

    def deduplicate(self, jobs: list[JobPosting]) -> list[JobPosting]:
        """Return one representative per duplicate cluster, sorted by quality_score.

        Steps
        -----
        1. Exact URL deduplication.
        2. Fuzzy title + company matching to form clusters.
        3. Description similarity tie-break within large clusters.
        4. Assign ``duplicate_cluster_id`` to every job in a cluster.
        5. Return the highest-``quality_score`` representative per cluster.
        """
        if not jobs:
            return []

        # ── Pass 1: exact URL dedup ───────────────────────────────────────────
        seen_urls: dict[str, JobPosting] = {}
        for job in jobs:
            if job.url not in seen_urls:
                seen_urls[job.url] = job
            else:
                # Keep the one with higher quality_score
                if job.quality_score > seen_urls[job.url].quality_score:
                    seen_urls[job.url] = job

        url_unique = list(seen_urls.values())
        self.logger.debug(
            "Exact URL dedup: %d → %d jobs", len(jobs), len(url_unique)
        )

        # ── Pass 2: fuzzy clustering ──────────────────────────────────────────
        clusters: list[list[JobPosting]] = []
        assigned: list[bool] = [False] * len(url_unique)

        for i, job_i in enumerate(url_unique):
            if assigned[i]:
                continue
            cluster: list[JobPosting] = [job_i]
            assigned[i] = True
            for j in range(i + 1, len(url_unique)):
                if assigned[j]:
                    continue
                if self._are_duplicates(job_i, url_unique[j]):
                    cluster.append(url_unique[j])
                    assigned[j] = True
            clusters.append(cluster)

        # ── Pass 3: assign cluster IDs and pick representatives ───────────────
        representatives: list[JobPosting] = []
        for cluster in clusters:
            cluster_id = self._compute_cluster_id(cluster)
            for job in cluster:
                job.duplicate_cluster_id = cluster_id
            # Best = highest quality_score; tie-break by freshness
            best = max(
                cluster,
                key=lambda j: (
                    j.quality_score,
                    j.posting_date.timestamp() if j.posting_date else 0.0,
                ),
            )
            representatives.append(best)

        multi_clusters = sum(1 for c in clusters if len(c) > 1)
        self.logger.info(
            "Deduplication: %d input → %d unique (%d duplicate clusters removed)",
            len(url_unique),
            len(representatives),
            multi_clusters,
        )
        return representatives

    # ── Similarity helpers ────────────────────────────────────────────────────

    def _are_duplicates(self, a: JobPosting, b: JobPosting) -> bool:
        """Return True when *a* and *b* are considered the same listing."""
        # Title similarity (primary signal)
        title_sim = fuzz.token_sort_ratio(
            (a.title or "").lower(), (b.title or "").lower()
        )
        if title_sim < self.title_threshold:
            return False

        # Company similarity (secondary signal — if both are known)
        if a.company_name and b.company_name:
            company_sim = fuzz.token_sort_ratio(
                a.company_name.lower(), b.company_name.lower()
            )
            if company_sim < 70:
                # Different company → definitely not the same posting
                return False

        # Description similarity (tertiary, expensive — only if titles match)
        desc_a = (a.description_clean or a.description_raw or "")[:500]
        desc_b = (b.description_clean or b.description_raw or "")[:500]
        if desc_a and desc_b:
            desc_sim = fuzz.token_set_ratio(desc_a.lower(), desc_b.lower())
            return desc_sim >= self.desc_threshold

        # No description to compare → rely on title+company match
        return True

    def _compute_cluster_id(self, cluster: list[JobPosting]) -> str:
        """Return an MD5 hash of the sorted URLs in *cluster*."""
        sorted_urls = sorted(job.url for job in cluster)
        raw = "|".join(sorted_urls).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:32]  # truncated to 32 chars; not used for security
