import sys
import argparse


def _discovery_limit_arg(value: str) -> int:
    """argparse type: a positive whole number only (malformed input is a usage error)."""
    from sales_agent.commands import validate_discovery_limit

    limit, error = validate_discovery_limit(value)
    if error or limit is None:
        raise argparse.ArgumentTypeError(
            error or "Discovery limit must be a positive whole number (or omit --limit for no limit)."
        )
    return limit


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser (exposed so the discovery defaults are testable)."""
    parser = argparse.ArgumentParser(
        description="Personalized Multi-Touch Sales Outreach Agent (Track D) - Local Ollama + DuckDuckGo RAG"
    )
    parser.add_argument(
        "--web", "-w",
        action="store_true",
        help="Launch the interactive web UI and dashboard on http://localhost:8000"
    )
    parser.add_argument(
        "--port", "-p",
        type=int,
        default=8000,
        help="Port for the web UI server (default: 8000)"
    )
    parser.add_argument(
        "--model", "-m",
        type=str,
        default=None,
        help="Ollama model name (e.g. llama3, mistral, qwen2.5)"
    )

    parser.add_argument(
        "--discover",
        action="store_true",
        help="Run autonomous product-driven lead discovery using saved settings and exit"
    )
    parser.add_argument(
        "--discover-review",
        action="store_true",
        help="Display latest autonomous discovery run prospects, evidence, and qualification details"
    )
    parser.add_argument(
        "--limit",
        type=_discovery_limit_arg,
        default=None,
        help=(
            "Optional maximum number of companies to process during --discover. "
            "Omit it to process every company the configured sources return (no default cap)."
        )
    )
    return parser


def main():
    parser = build_parser()

    args = parser.parse_args()

    if args.model:
        from sales_agent.config import config
        config.ollama_model = args.model

    if args.web:
        from sales_agent.web_ui import start_server
        start_server(port=args.port)
    elif args.discover_review:
        from sales_agent.db import Database
        from sales_agent.llm.ollama_client import OllamaClient
        from sales_agent.agents.orchestrator import OutreachOrchestrator
        from sales_agent.cli import handle_discovery_review
        handle_discovery_review(OutreachOrchestrator(db=Database(), ollama=OllamaClient()))
    elif args.discover:
        from sales_agent.db import Database
        from sales_agent.llm.ollama_client import OllamaClient
        from sales_agent.agents.orchestrator import OutreachOrchestrator
        from sales_agent.cli import handle_autonomous_discovery
        handle_autonomous_discovery(OutreachOrchestrator(db=Database(), ollama=OllamaClient()), limit=args.limit)
    else:
        from sales_agent.cli import main as cli_main
        cli_main()

if __name__ == "__main__":
    main()
