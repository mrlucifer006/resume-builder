"""CLI entry point for resume_builder."""

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from resume_builder import ats, generate, llm, research, server, settings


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

    if args.command == "serve":
        return server.run(port=args.port)

    if args.command == "master":
        cfg = settings.load()
        try:
            pdf_path = generate.build_master(cfg)
        except Exception as exc:
            print(f"Failed to build master resume: {exc}", file=sys.stderr)
            return 1
        print(str(pdf_path))
        return 0

    if args.command == "tailor":
        jd_path = Path(args.jd).expanduser()
        if not jd_path.is_file():
            print(f"JD file not found: {jd_path}", file=sys.stderr)
            return 1
        jd_text = jd_path.read_text(encoding="utf-8")
        cfg = settings.load()
        try:
            result = generate.build_tailored(
                cfg,
                company=args.company,
                role=args.role,
                jd=jd_text,
                about=args.about,
            )
        except Exception as exc:
            print(f"Failed to tailor resume: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    if args.command == "ats":
        pdf_path = Path(args.pdf).expanduser()
        jd_path = Path(args.jd).expanduser()
        if not pdf_path.is_file():
            print(f"PDF file not found: {pdf_path}", file=sys.stderr)
            return 1
        if not jd_path.is_file():
            print(f"JD file not found: {jd_path}", file=sys.stderr)
            return 1
        jd_text = jd_path.read_text(encoding="utf-8")
        report = ats.score(pdf_path=pdf_path, jd_text=jd_text)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    if args.command == "research":
        cfg = settings.load()
        client = llm.get_client(cfg.get("llm") or {})
        result = research.research_company(company=args.company, role=args.role, client=client)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    print(f"Unknown command: {args.command}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
