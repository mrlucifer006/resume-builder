"""CLI entry point for resume_builder."""

import argparse
import json
import sys
from typing import List, Optional

from resume_builder import llm, research, settings


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="resume_builder",
        description="Localhost resume builder, tailor, and ATS scorer.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve_p = sub.add_parser("serve", help="Start the local HTTP server and folder watcher.")
    serve_p.add_argument("--port", type=int, default=None, help="Port to bind (default: 2006).")

    sub.add_parser("master", help="Build the master resume PDF.")

    tailor_p = sub.add_parser("tailor", help="Tailor a resume to a job description.")
    tailor_p.add_argument("--company", required=True, help="Target company name.")
    tailor_p.add_argument("--role", required=True, help="Target role title.")
    tailor_p.add_argument("--jd", required=True, help="Path to job description text file.")
    tailor_p.add_argument("--about", default="", help="Optional company context.")

    ats_p = sub.add_parser("ats", help="Score a resume PDF against a job description.")
    ats_p.add_argument("pdf", help="Path to resume PDF.")
    ats_p.add_argument("jd", help="Path to job description text file.")

    research_p = sub.add_parser("research", help="Research a company on the web.")
    research_p.add_argument("--company", required=True, help="Target company name.")
    research_p.add_argument("--role", default="", help="Optional target role title.")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Parse CLI arguments and dispatch subcommands."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "research":
        cfg = settings.load()
        client = llm.get_client(cfg.get("llm") or {})
        result = research.research_company(company=args.company, role=args.role, client=client)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print(f"Subcommand '{args.command}' is not implemented yet.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
