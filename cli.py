"""Thin operational command-line interface for dataset acquisition, ETL ingestion, auditing, and web serving."""

import argparse
import json
import os
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path

from config import AppConfig, validate_port
from domain.errors import GradAtlasError


def build_parser() -> argparse.ArgumentParser:
    """Build command-line argument parser supporting `fetch`, `ingest`, `serve`, `audit`, and `rank`."""
    parser = argparse.ArgumentParser(prog="gradatlas")
    parser.add_argument("--data-dir", help="folder that contains raw/ and processed/")
    sub = parser.add_subparsers(dest="command", required=True)

    fetch = sub.add_parser("fetch", help="download the raw datasets")
    fetch.add_argument("--years", type=int, nargs="+")
    fetch.add_argument("--force", action="store_true")

    ingest = sub.add_parser("ingest", help="clean the data and save it")
    ingest.add_argument("--years", type=int, nargs="+")
    ingest.add_argument("--fetch", action="store_true", help="download missing files first")

    serve = sub.add_parser("serve", help="start the website")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)

    sub.add_parser("audit", help="show the latest cleaning audit")

    rank = sub.add_parser("rank", help="rank countries")
    rank.add_argument("--role", action="append", default=[])
    rank.add_argument("--role-match", choices=["any", "all"], default="any")
    rank.add_argument("--lang", action="append", default=[])
    rank.add_argument("--lang-match", choices=["any", "all"], default="any")
    rank.add_argument("--exp-band", default=None)
    rank.add_argument("--ed-level", default=None)
    rank.add_argument("--work-mode", default=None)
    rank.add_argument("--year-start", type=int, default=2024)
    rank.add_argument("--year-end", type=int, default=2026)
    rank.add_argument("--min-n", type=int, default=30)
    rank.add_argument("--pay-mode", choices=["ppp", "nominal"], default="ppp")
    rank.add_argument(
        "--cautious",
        action="store_true",
        help="score pay on the low end of each median's 95%% range",
    )
    rank.add_argument("--home", help="ISO-3 code of your home country, for a stay-or-go baseline")
    rank.add_argument("--csv", action="store_true")
    return parser


def to_json(obj):
    if is_dataclass(obj):
        return asdict(obj)
    return str(obj)


def main(argv: list[str] | None = None) -> int:
    """Dispatch CLI subcommands to domain services and return POSIX exit status."""
    args = build_parser().parse_args(argv)

    try:
        if args.data_dir:
            config = AppConfig.for_data_dir(Path(args.data_dir))
        else:
            config = AppConfig.from_env()

        if args.command == "fetch":
            from pipeline.fetcher import fetch_all_datasets

            years = tuple(args.years) if args.years else None
            results = fetch_all_datasets(
                config.raw_data_dir,
                years=years,
                force=args.force,
                on_progress=lambda r: print(
                    f"{'cached' if r.cached else 'downloaded':<10} {r.path.name} ({r.bytes_size / 1e6:.1f} MB)",
                    flush=True,
                ),
            )
            print(f"Downloaded/checked {len(results)} files")

        elif args.command == "ingest":
            from web.dependencies import build_container

            container = build_container(config)
            years = tuple(args.years) if args.years else None
            summary = container.audit.run_full_ingestion(fetch_missing=args.fetch, years=years)
            print("Ingestion finished, run id:", summary.run_id)
            print("raw:", summary.raw_rows, "kept:", summary.kept_rows,
                  "quarantined:", summary.quarantined_rows)

        elif args.command == "serve":
            import uvicorn
            from web.app import create_app

            host = args.host or config.host
            port = validate_port(args.port if args.port is not None else config.port)
            uvicorn.run(create_app(config), host=host, port=port)

        elif args.command == "audit":
            from web.dependencies import build_container

            summary = build_container(config).repo.get_latest_audit_run()
            if summary is None:
                print("No ingestion run yet. Run `fetch` then `ingest` first.")
                return 1
            print("Run:", summary.run_id, "at", summary.ran_at)
            print("raw rows:        ", summary.raw_rows)
            print("replays removed: ", summary.replays_removed)
            print("quarantined:     ", summary.quarantined_rows)
            print("kept:            ", summary.kept_rows)
            print("salary coverage: ", summary.salary_coverage_pct, "%")
            if not summary.reconciled:
                print("WARNING: rows do not add up!")
            print("Quarantine reasons:")
            for reason, count in summary.quarantine_reasons.items():
                print("  ", reason, count)

        elif args.command == "rank":
            from domain.models import ProfileQuery, RankingWeights
            from web.dependencies import build_container

            query = ProfileQuery(
                roles=tuple(args.role),
                role_match=args.role_match,
                languages=tuple(args.lang),
                language_match=args.lang_match,
                exp_band=args.exp_band,
                ed_level=args.ed_level,
                work_mode=args.work_mode,
                year_start=args.year_start,
                year_end=args.year_end,
                min_n=args.min_n,
            )
            weights = RankingWeights(pay_mode=args.pay_mode, cautious=args.cautious)
            ranking = build_container(config).ranking
            if args.csv:
                print(ranking.export_rankings_csv(query, weights), end="")
            else:
                result = ranking.rank_countries(query, weights)
                if args.home:
                    result["home"] = ranking.home_baseline(args.home, query, weights)
                print(json.dumps(result, indent=2, default=to_json))

    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        # The reader closed early (e.g. `rank | head`); stop Python from flushing into it at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    except (GradAtlasError, OSError) as e:
        print("Error:", e, file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Unexpected error ({type(e).__name__}):", e, file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
