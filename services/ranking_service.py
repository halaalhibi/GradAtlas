"""Country ranking, composite scoring, country career dossier, and head-to-head comparison service."""

from domain.models import CountryDossier, ProfileQuery, RankingWeights
from storage.parquet_store import ParquetAnalyticsStore


class RankingService:
    """Computes purchasing-power rankings, single-country career dossiers, and multi-country comparisons."""

    def __init__(self, store: ParquetAnalyticsStore) -> None:
        """Bind service to the Polars/Parquet analytics store."""
        pass

    def rank_countries(
        self,
        query: ProfileQuery,
        weights: RankingWeights,
    ) -> dict[str, object]:
        """Rank eligible countries (0–100 score), separate suppressed buckets, and return provenance metadata."""
        pass

    def get_country_dossier(
        self,
        country_iso: str,
        query: ProfileQuery,
    ) -> CountryDossier:
        """Build a deep career dossier for one country across experience bands, job roles, stacks, and degrees."""
        pass

    def compare_countries(
        self,
        country_isos: list[str],
        query: ProfileQuery,
        weights: RankingWeights,
    ) -> dict[str, object]:
        """Compare 2–4 finalist countries across pay growth curves, role/stack shares, and missing-data sensitivity bounds."""
        pass

    def export_rankings_csv(
        self,
        query: ProfileQuery,
        weights: RankingWeights,
    ) -> str:
        """Serialize current filtered country rankings into downloadable CSV text."""
        pass
