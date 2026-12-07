import sys
import os
import json
from typing import Dict, Any, Optional
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.markdown import Markdown
from rich.prompt import Prompt

from sales_agent.config import config
from sales_agent.db import Database
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.commands import parse_user_command, validate_discovery_limit

console = Console()

def print_banner():
    banner = """
    ╔════════════════════════════════════════════════════════════════════════╗
    ║        PERSONALIZED MULTI-TOUCH SALES OUTREACH AGENT (Track D)         ║
    ║       Local Ollama LLM + DuckDuckGo RAG + Multi-Agent Orchestrator     ║
    ╚════════════════════════════════════════════════════════════════════════╝
    """
    console.print(f"[bold cyan]{banner}[/bold cyan]")
    console.print(f"[yellow]Ollama Host:[/yellow] {config.ollama_base_url} | [yellow]Model:[/yellow] {config.ollama_model}")
    console.print("[dim]Commands: 'research <company>' (e.g. 'research NVIDIA'), 'research <name> at <company>', 'demo', 'leads', 'show <id>', 'approve <touch_id>', 'reply <id>', 'settings', 'exit'[/dim]\n")

def check_ollama(client: OllamaClient):
    if client.is_connected():
        models = client.list_available_models()
        console.print(f"[bold green]✔ Connected to local Ollama server.[/bold green]")
        if models:
            console.print(f"[cyan]Available models:[/cyan] {', '.join(models)}")
        else:
            console.print("[yellow]Warning: No models found. Run `ollama pull llama3` or similar.[/yellow]")
    else:
        console.print(f"[bold yellow]⚠ Ollama server is not reachable at {client.base_url}.[/bold yellow]")
        console.print("[dim]Tip: Start Ollama by running `ollama serve` in another terminal tab.[/dim]")
        console.print("[dim]The agent will use fallback heuristic intelligence when Ollama is offline.[/dim]\n")

def display_leads(db: Database):
    leads = db.list_leads()
    if not leads:
        console.print("[yellow]No leads found in database. Use 'add' or 'demo' command to prospect a lead.[/yellow]")
        return

    table = Table(title="Lead Pipeline & Stateful Sequence Tracking", show_lines=True)
    table.add_column("ID", style="cyan", width=4)
    table.add_column("Name", style="bold white")
    table.add_column("Company", style="green")
    table.add_column("Role", style="magenta")
    table.add_column("Status", style="bold")
    table.add_column("Touch", justify="center")
    table.add_column("Next Action", style="dim")

    for l in leads:
        status = l["status"]
        if status == "AWAITING_APPROVAL":
            status_text = "[bold yellow]Draft - Awaiting Approval[/bold yellow]"
        elif status == "IN_SEQUENCE":
            status_text = "[blue]IN_SEQUENCE[/blue]"
        elif status == "ESCALATED":
            status_text = "[bold green]ESCALATED[/bold green]"
        elif status == "PAUSED":
            status_text = "[yellow]PAUSED[/yellow]"
        elif status == "STOPPED":
            status_text = "[red]STOPPED[/red]"
        else:
            status_text = f"[white]{status}[/white]"

        table.add_row(
            str(l["id"]),
            l["name"],
            l["company"],
            l.get("role") or "N/A",
            status_text,
            f"#{l['current_touch']}/4",
            l.get("next_touch_date") or ("Ready for Approval" if status == "AWAITING_APPROVAL" else "Active")
        )

    console.print(table)

def show_lead_details(db: Database, lead_id: int):
    lead = db.get_lead(lead_id)
    if not lead:
        console.print(f"[red]Lead #{lead_id} not found.[/red]")
        return

    status_str = "Draft - Awaiting Approval" if lead["status"] == "AWAITING_APPROVAL" else lead["status"]
    console.print(Panel(
        f"[bold white]Lead #{lead['id']}: {lead['name']}[/bold white] ({lead.get('role', 'N/A')} at [bold cyan]{lead['company']}[/bold cyan])\n"
        f"Status: [bold yellow]{status_str}[/bold yellow] | Current Touch: #{lead['current_touch']}/4 | Email: {lead.get('email', 'N/A')}",
        title="Lead Overview"
    ))

    # Research Dossier
    dossier = lead.get("research_dossier")
    if dossier:
        # Check warning
        if dossier.get("search_warning"):
            console.print(Panel(
                f"[bold yellow]⚠️ {dossier['search_warning']}[/bold yellow]",
                border_style="yellow",
                title="Search Notice"
            ))

        md_text = f"### Company Overview\n{dossier.get('company_overview', 'NOT FOUND')}\n\n"
        md_text += "### Verified Facts (DuckDuckGo RAG)\n"
        facts = dossier.get("facts", [])
        if not facts or (len(facts) == 1 and (isinstance(facts[0], dict) and facts[0].get("fact") == "NOT FOUND" or facts[0] == "NOT FOUND")):
            md_text += "**[NOT FOUND]** No verified public web facts were discovered.\n"
        else:
            for f in facts:
                if isinstance(f, dict):
                    md_text += f"- **{f.get('fact', '')}**\n  [Source Link]({f.get('source_url', '')})\n"
                else:
                    md_text += f"- {f}\n"

        md_text += "\n### Role Priorities & Strategic Focus\n"
        for rp in dossier.get("role_priorities", []):
            md_text += f"- {rp}\n"

        if dossier.get("tailored_hooks") and dossier["tailored_hooks"][0] != "NOT FOUND":
            md_text += "\n### Tailored Outreach Angles\n"
            for hook in dossier.get("tailored_hooks", []):
                md_text += f"- {hook}\n"

        console.print(Panel(Markdown(md_text), title="🔍 Research Dossier & RAG Context", border_style="cyan"))

    # Touches
    touches = db.get_touches_for_lead(lead_id)
    if touches:
        console.print("\n[bold]Outreach Sequence Touches:[/bold]")
        for t in touches:
            is_awaiting = (t["status"] == "AWAITING_APPROVAL")
            status_label = "[bold yellow]Draft - Awaiting Approval[/bold yellow]" if is_awaiting else "[bold green]SENT (Simulated)[/bold green]"
            approval_prompt = f"\n\n[bold green]👉 To approve and dispatch: type 'approve {t['id']}'[/bold green]" if is_awaiting else ""

            console.print(Panel(
                f"[bold cyan]Subject:[/bold cyan] {t.get('subject') or '(No Subject / LinkedIn)'}\n\n"
                f"{t['content']}\n\n"
                f"[dim]Evidence Grounded:[/dim] [yellow]{t.get('researched_evidence_used', 'N/A')}[/yellow]"
                f"{approval_prompt}",
                title=f"Touch #{t['touch_number']} [{t['channel'].upper()}] - {status_label} (Touch ID: #{t['id']})",
                border_style="yellow" if is_awaiting else "green"
            ))

    # Replies
    replies = db.get_replies_for_lead(lead_id)
    if replies:
        console.print("\n[bold]Inbound Replies & Classification:[/bold]")
        for r in replies:
            console.print(Panel(
                f"[bold]Reply Text:[/bold] \"{r['reply_text']}\"\n\n"
                f"Classification: [bold magenta]{r['classification']}[/bold magenta] (Confidence: {r['confidence']*100:.0f}%)\n"
                f"Sentiment: {r.get('sentiment')} | Extracted Intent: {r.get('extracted_intent')}",
                title=f"Reply to Touch #{r['in_response_to_touch']}",
                border_style="magenta"
            ))

def show_decision_logs(db: Database, lead_id: int):
    logs = db.get_decision_logs(lead_id)
    if not logs:
        console.print(f"[yellow]No decision logs found for Lead #{lead_id}.[/yellow]")
        return

    table = Table(title=f"Audit & Reasoning Decision Logs (Lead #{lead_id})", show_lines=True)
    table.add_column("Timestamp", style="dim", width=18)
    table.add_column("Stage", style="cyan", width=16)
    table.add_column("Decision", style="bold yellow", width=26)
    table.add_column("Reasoning & Thought Process", style="white")

    for log in logs:
        table.add_row(
            log["timestamp"][:19],
            log["stage"],
            log["decision"],
            log["reasoning"]
        )

    console.print(table)

def handle_settings(db: Database):
    current = db.get_product_settings()
    console.print(Panel(
        f"[bold]1. Product Name:[/bold] {current.get('product_name')}\n"
        f"[bold]2. Product Description:[/bold] {current.get('what_it_does')}\n"
        f"[bold]3. Problems Solved:[/bold] {current.get('problems_solved') or '(not set)'}\n"
        f"[bold]4. Ideal Customer Profile (ICP):[/bold] {current.get('ideal_customer_profile') or '(not set)'}\n"
        f"[bold]5. Target Industries:[/bold] {current.get('target_industries') or '(auto-inferred)'}\n"
        f"[bold]6. Target Geography:[/bold] {current.get('target_geography') or '(unrestricted)'}\n"
        f"[bold]7. Target Company Size:[/bold] {current.get('target_company_size') or '(not set)'}\n"
        f"[bold]8. Target Buyer Roles:[/bold] {current.get('target_buyer_roles') or '(auto-inferred)'}\n"
        f"[bold]9. Excluded Industries/Companies:[/bold] {current.get('excluded_entities') or '(none)'}\n"
        f"[bold]10. Relevant Keywords:[/bold] {current.get('relevant_keywords') or '(none)'}\n"
        f"[bold]11. Minimum Buyer-Fit Score (0-100):[/bold] {current.get('min_fit_score', '60')}\n"
        f"[bold]12. Sender Name:[/bold] {current.get('sender_name')}\n"
        f"[bold]13. Company Name:[/bold] {current.get('company_name')}\n"
        f"[bold]14. Meeting Link:[/bold] {current.get('calendly_link') or '(none)'}",
        title="Current 'My Product' & Autonomous ICP Settings",
        border_style="cyan"
    ))

    choice = Prompt.ask("Do you want to edit these settings? (y/n)", choices=["y", "n"], default="n")
    if choice == "y":
        p_name = Prompt.ask("Product Name", default=current.get("product_name"))
        w_does = Prompt.ask("Product Description (What It Does)", default=current.get("what_it_does"))
        probs = Prompt.ask("Problems Solved", default=current.get("problems_solved", ""))
        icp = Prompt.ask("Ideal Customer Profile (ICP)", default=current.get("ideal_customer_profile", ""))
        inds = Prompt.ask("Target Industries (comma-separated)", default=current.get("target_industries", ""))
        geo = Prompt.ask("Target Geography (e.g. North America, Europe, India)", default=current.get("target_geography", ""))
        c_size = Prompt.ask("Target Company Size (e.g. Mid-Market, Enterprise)", default=current.get("target_company_size", ""))
        roles = Prompt.ask("Target Buyer Roles / Titles (comma-separated)", default=current.get("target_buyer_roles", ""))
        excl = Prompt.ask("Excluded Industries or Companies (comma-separated)", default=current.get("excluded_entities", ""))
        kws = Prompt.ask("Relevant Keywords (comma-separated)", default=current.get("relevant_keywords", ""))
        min_fit = Prompt.ask("Minimum Acceptable Buyer-Fit Score (0-100)", default=str(current.get("min_fit_score", "60")))
        s_name = Prompt.ask("Your Name (Sender)", default=current.get("sender_name"))
        c_name = Prompt.ask("Your Company Name", default=current.get("company_name"))
        cal = Prompt.ask("Meeting Link", default=current.get("calendly_link", ""))

        db.save_product_settings({
            "product_name": p_name,
            "what_it_does": w_does,
            "product_description": w_does,
            "problems_solved": probs,
            "ideal_customer_profile": icp,
            "target_industries": inds,
            "target_geography": geo,
            "target_company_size": c_size,
            "target_buyer_roles": roles,
            "excluded_entities": excl,
            "relevant_keywords": kws,
            "min_fit_score": min_fit,
            "sender_name": s_name,
            "company_name": c_name,
            "calendly_link": cal,
        })
        console.print("[bold green]✔ Settings & ICP saved! Every future discovery run and draft will use these settings.[/bold green]")


def _display_discovery_summary_and_review(orchestrator: OutreachOrchestrator, review_data: Dict[str, Any]):
    """Render full discovery run telemetry, qualified prospects, manual review queue, rejections, and duplicates."""
    run = review_data.get("run") if "run" in review_data else review_data
    summary = review_data.get("summary") or (run or {}).get("summary") or {
        "search_results_retrieved": (run or {}).get("search_results_retrieved", 0),
        "unique_companies_discovered": (run or {}).get("unique_companies_discovered", (run or {}).get("companies_discovered", 0)),
        "companies_researched": (run or {}).get("companies_researched", (run or {}).get("companies_discovered", 0)),
        "companies_discovered": (run or {}).get("companies_discovered", 0),
        "decision_makers_identified": (run or {}).get("decision_makers_identified", 0),
        "qualified_added": (run or {}).get("qualified_added", 0),
        "manual_review_count": (run or {}).get("manual_review_count", 0),
        "rejected_count": (run or {}).get("rejected_count", 0),
        "duplicates_skipped": (run or {}).get("duplicates_skipped", 0),
        "drafts_created": (run or {}).get("drafts_created", 0),
    }
    qualified = review_data.get("qualified", [])
    manual_review = review_data.get("manual_review", [])
    rejected = review_data.get("rejected", [])
    duplicates = review_data.get("duplicates", [])

    console.print(Panel(
        f"[bold white]Run ID:[/bold white] {(run or {}).get('run_id', 'N/A')} | "
        f"[bold cyan]Product:[/bold cyan] {(review_data.get('product_profile') or {}).get('product_name') or (run or {}).get('product_name', '')}\n"
        f"[bold]Search Results Retrieved:[/bold] {summary.get('search_results_retrieved', 0)} | "
        f"[bold]Unique Companies Discovered:[/bold] {summary.get('unique_companies_discovered', summary.get('companies_discovered', 0))} | "
        f"[bold]Companies Researched:[/bold] {summary.get('companies_researched', summary.get('companies_discovered', 0))}\n"
        f"[bold]Decision-Makers Identified:[/bold] {summary.get('decision_makers_identified', 0)} | "
        f"[bold green]Qualified Added:[/bold green] {summary.get('qualified_added', 0)} | "
        f"[bold yellow]Manual Review:[/bold yellow] {summary.get('manual_review_count', 0)}\n"
        f"[bold red]Rejected:[/bold red] {summary.get('rejected_count', 0)} | "
        f"[bold]Duplicates Skipped:[/bold] {summary.get('duplicates_skipped', 0)} | "
        f"[bold]Drafts Awaiting Approval:[/bold] {summary.get('drafts_created', 0)}",
        title="Autonomous Product-Driven Discovery Report",
        border_style="cyan",
    ))

    if qualified:
        table = Table(title="Verified & Qualified Prospects Added (Awaiting Human Approval)", show_lines=True)
        table.add_column("Lead ID", style="cyan", width=8)
        table.add_column("Prospect", style="bold white")
        table.add_column("Role", style="magenta")
        table.add_column("Company", style="green")
        table.add_column("Score", justify="center", width=8)
        table.add_column("Email", style="yellow")
        table.add_column("Draft", style="dim")
        for c in qualified:
            email_disp = c.get("email") if c.get("email_status") == "VALID" else "NOT_PROVIDED"
            table.add_row(
                str(c.get("lead_id") or "-"),
                c.get("prospect_name") or "-",
                c.get("prospect_role") or "UNKNOWN",
                c.get("company_name") or "-",
                f"{c.get('fit_score', 0)}/100",
                email_disp,
                f"Touch #{c.get('touch_id') or '-'} (AWAITING_APPROVAL)",
            )
        console.print(table)
        for c in qualified[:5]:
            ev = c.get("evidence") or {}
            urls = c.get("source_urls") or []
            console.print(
                f"  [dim]• Lead #{c.get('lead_id')} Evidence:[/dim] {ev.get('explanation') or c.get('decision_reason', '')}"
            )
            if urls:
                console.print(f"    [dim]Sources:[/dim] {', '.join(urls[:3])}")

    if manual_review:
        console.print("\n[bold yellow]Prospects Requiring Manual Review (Not Auto-Qualified):[/bold yellow]")
        for m in manual_review:
            urls = m.get("source_urls") or []
            console.print(
                f"  [yellow]#{m.get('id')}[/yellow] {m.get('prospect_name') or '(No Name)'} • "
                f"{m.get('prospect_role') or 'Role Unverified'} @ [bold]{m.get('company_name')}[/bold] "
                f"(Score: {m.get('fit_score', 0)}/100) — {m.get('decision_reason')}"
            )
            if urls:
                console.print(f"    [dim]Sources:[/dim] {', '.join(urls[:3])}")

    if rejected:
        console.print("\n[bold red]Rejected Prospects / Companies:[/bold red]")
        for r in rejected:
            console.print(
                f"  [red]✗[/red] {r.get('prospect_name') or r.get('company_name')} "
                f"({r.get('company_name')}, Score {r.get('fit_score', 0)}/100): {r.get('decision_reason')}"
            )

    if duplicates:
        console.print("\n[dim]Duplicate Records Skipped (Existing History Preserved):[/dim]")
        for d in duplicates:
            console.print(f"  • {d.get('prospect_name')} @ {d.get('company_name')} -> {d.get('decision_reason')}")


def handle_autonomous_discovery(orchestrator: OutreachOrchestrator, limit: Optional[int] = None):
    """Run autonomous discovery. `limit=None` means every discovered company is processed."""
    limit, limit_error = validate_discovery_limit(limit)
    if limit_error:
        console.print(f"[red]{limit_error}[/red]")
        return
    scope_label = "all discovered companies" if limit is None else f"limit {limit}"
    console.print(f"\n[bold cyan]⚡ Running Autonomous Product-Driven Lead Discovery ({scope_label})...[/bold cyan]")
    with console.status("[bold green]Loading product settings, querying live search, verifying decision-makers & scoring fit..."):
        res = orchestrator.run_autonomous_discovery(limit=limit)
    _display_discovery_summary_and_review(orchestrator, res)


def handle_discovery_review(orchestrator: OutreachOrchestrator, run_id: str = None):
    review = orchestrator.get_discovery_review(run_id=run_id)
    if not review.get("run"):
        if run_id:
            console.print(f"[yellow]Discovery run '{run_id}' was not found.[/yellow]")
        else:
            console.print("[yellow]No autonomous discovery runs found yet. Run 'discover' first.[/yellow]")
        return
    _display_discovery_summary_and_review(orchestrator, review)
    console.print("[dim]Tip: Inspect full lead dossier with 'show <lead_id>' or approve drafts with 'approve <touch_id>'.[/dim]")

def handle_demo_lead(orchestrator: OutreachOrchestrator, db: Database):
    console.print("[bold cyan]Choose a pre-configured offline demo lead:[/bold cyan]")
    console.print("  [1] [bold green]Startup Founder[/bold green]: Alex Rivera (Founder & CEO @ KiteFlow AI - DevTools & AI)")
    console.print("  [2] [bold green]HR Head[/bold green]: Maya Patel (Chief People Officer @ Lumina Health - HealthTech)")
    console.print("  [3] [bold green]Chief Technology Officer[/bold green]: Marcus Sterling (CTO @ Apex Payments - Fintech)")

    choice = Prompt.ask("Select (1/2/3)", choices=["1", "2", "3"], default="1")
    type_map = {"1": "founder", "2": "hr", "3": "cto"}
    demo_type = type_map[choice]

    with console.status(f"[bold green]Loading realistic demo lead with verified facts & drafting Touch #1..."):
        res = orchestrator.load_demo_lead(demo_type)

    console.print(f"[bold green]✔ Demo lead loaded successfully! (Lead ID: #{res['lead_id']})[/bold green]")
    show_lead_details(db, res["lead_id"])

def handle_company_discovery(orchestrator: OutreachOrchestrator, db: Database, company_name: str, mode: str = "live"):
    mode_label = "Demo Mode" if mode == "demo" else "Live Search"
    console.print(f"\n[bold cyan]🏢 Initiating AI Company Discovery ({mode_label}) for: '{company_name}'...[/bold cyan]")
    with console.status("[bold green]DuckDuckGo search + RAG leadership extraction in progress..."):
        disc = orchestrator.discover_company(company_name, mode=mode)

    # 1. Search Failed (Requirement 6: Never silently substitute demo data)
    if disc.get("status") == "SEARCH_FAILED":
        console.print(Panel(
            f"[bold red]🔴 LIVE SEARCH FAILED:[/bold red] {disc.get('search_error')}\n\n"
            f"[yellow]⚠️ {disc.get('search_warning')}[/yellow]\n"
            f"[dim]Timestamp:[/dim] {disc.get('retrieval_timestamp')}\n"
            "[dim]Tip: Enter 'demo <company>' to inspect preconfigured reference profiles.[/dim]",
            border_style="red",
            title="Search Status: FAILED"
        ))
        return

    # 2. Not Found
    if disc.get("status") == "NOT_FOUND" or (disc.get("company_overview") == "NOT FOUND" and not disc.get("prospects")):
        console.print(Panel(
            f"[bold red]❌ NOT FOUND:[/bold red] {disc.get('search_warning') or 'DuckDuckGo search returned 0 verified leadership results for this company.'}\n"
            f"[dim]Data Source:[/dim] {disc.get('data_source')} | [dim]Search Status:[/dim] {disc.get('search_status')}\n"
            "[dim]Strict anti-hallucination guarantee: Zero employee names were invented.[/dim]",
            border_style="red",
            title="Discovery Result"
        ))
        return

    # 3. Data Source Badging
    if disc.get("data_source") == "LIVE_SEARCH":
        badge_name = "[bold green][LIVE SEARCH • VERIFIED RESEARCH][/bold green]"
    elif disc.get("is_demo_mode") or disc.get("data_source") in ["DEMO_DATA", "DEMO_MODE"]:
        badge_name = "[bold blue][DEMO MODE • VERIFIED RESEARCH][/bold blue]"
    else:
        badge_name = "[bold green][VERIFIED RESEARCH][/bold green]"

    source_badge = (
        f"{badge_name} "
        f"([cyan]Status: {disc.get('search_status', 'SUCCESS')}[/cyan] | [dim]Retrieved: {disc.get('retrieval_timestamp')}[/dim])"
    )

    console.print(Panel(
        f"[bold white]Company:[/bold white] {disc['company_name']} {source_badge}\n\n"
        f"[bold]Overview:[/bold] {disc.get('company_overview')}\n\n"
        + (f"[yellow]⚠️ {disc['search_warning']}[/yellow]\n\n" if disc.get("search_warning") else "")
        + "### Recent Public Announcements & Context:\n"
        + "\n".join([
            f"- **{a.get('title')}**\n  [Source Link]({a.get('url')})\n  [dim]Retrieved: {disc.get('retrieval_timestamp')}[/dim]"
            for a in disc.get("recent_announcements", [])
        ]),
        title="Company Intelligence",
        border_style="cyan"
    ))

    prospects = disc.get("prospects", [])
    if not prospects:
        console.print("[bold red]Prospects: NOT FOUND (No verified executive names discovered in public snippets)[/bold red]")
        return

    console.print("\n[bold]Discovered Prospects & Designation Verification:[/bold]")
    for idx, p in enumerate(prospects):
        v_status = p.get("verification_status", "UNVERIFIED")
        p_desig = p.get("designation", "")
        if v_status == "ROLE_NOT_VERIFIED" or p_desig == "Role not verified":
            status_tag = "[bold red][ROLE NOT VERIFIED][/bold red]"
            role_display = "[bold red]Role not verified[/bold red]"
        elif v_status == "CONFLICTING_SOURCES" or "Conflicting sources" in p_desig:
            status_tag = "[bold yellow][CONFLICTING SOURCES][/bold yellow]"
            role_display = "[bold yellow]Conflicting sources – manual verification required[/bold yellow]"
        else:
            status_tag = "[bold green][VERIFIED][/bold green]"
            role_display = f"[bold white]{p_desig}[/bold white]"

        console.print(Panel(
            f"[bold cyan][{idx + 1}] {p['name']}[/bold cyan] • {role_display} {status_tag}\n"
            f"[dim]Search Status:[/dim] {p.get('search_status', disc.get('search_status', 'SUCCESS'))}\n"
            f"[dim]Source Title:[/dim] {p.get('source_title', 'Public Web Source')}\n"
            f"[dim]Source URL:[/dim] [yellow]{p.get('source_url')}[/yellow]\n"
            f"[dim]Retrieved:[/dim] {p.get('retrieval_timestamp', disc.get('retrieval_timestamp', 'N/A'))}\n"
            f"[dim]Relevance:[/dim] {p.get('professional_relevance')}",
            title=f"Prospect #{idx + 1} ({v_status})",
            border_style="green" if v_status == "VERIFIED" else ("yellow" if is_demo else "red")
        ))

    choice = Prompt.ask(
        "\nSelect a prospect to launch outreach sequence",
        choices=[str(i + 1) for i in range(len(prospects))] + ["cancel"],
        default="1"
    )

    if choice == "cancel":
        console.print("[dim]Selection cancelled.[/dim]")
        return

    selected_idx = int(choice) - 1
    selected_prospect = prospects[selected_idx]

    with console.status(f"[bold green]Compiling RAG dossier and drafting Touch #1 for {selected_prospect['name']}..."):
        res = orchestrator.select_and_launch_prospect(
            company=disc["company_name"],
            prospect_name=selected_prospect["name"],
            designation=selected_prospect["designation"],
            context_dossier=disc
        )

    console.print(f"[bold green]✔ Prospect '{selected_prospect['name']}' onboarded! (Lead ID: #{res['lead_id']})[/bold green]")
    show_lead_details(db, res["lead_id"])

def main():
    print_banner()
    db = Database()
    ollama = OllamaClient()
    check_ollama(ollama)
    orchestrator = OutreachOrchestrator(db=db, ollama=ollama)

    while True:
        try:
            cmd = Prompt.ask("\n[bold green]agent-cli>[/bold green]").strip()
            if not cmd:
                continue

            parts = cmd.split(maxsplit=1)
            action = parts[0].lower()
            arg = parts[1] if len(parts) > 1 else ""

            if action in ["exit", "quit", "q"]:
                console.print("[dim]Goodbye![/dim]")
                sys.exit(0)

            elif action in ["help", "h", "?", "--help"]:
                console.print(Panel(
                    "[bold cyan]Available Terminal Commands:[/bold cyan]\n\n"
                    "  [bold green]demo[/bold green]\n"
                    "      Load 1 of 3 realistic offline demo leads (Founder, HR Head, CTO)\n\n"
                    "  [bold green]approve <touch_id>[/bold green]\n"
                    "      Approve & Send a drafted touchpoint (Human-in-the-loop)\n\n"
                    "  [bold green]discover [--limit N] | discover --review[/bold green]\n"
                    "      Run autonomous product-driven prospect discovery or inspect discovery results\n\n"
                    "  [bold green]settings[/bold green]\n"
                    "      View and update 'My Product' & ICP targeting settings\n\n"
                    "  [bold green]research <Name> at <Company>, <Role>[/bold green]\n"
                    "      Quick research & launch (e.g. 'research Jensen Huang at NVIDIA, CEO')\n\n"
                    "  [bold green]add[/bold green]\n"
                    "      Interactive wizard to prospect and research a new lead\n\n"
                    "  [bold green]leads[/bold green] (or [bold green]list[/bold green])\n"
                    "      Show all leads and their pipeline state machine status\n\n"
                    "  [bold green]show <id>[/bold green]\n"
                    "      Inspect a lead's DuckDuckGo RAG dossier, touches, and replies\n\n"
                    "  [bold green]reply <id>[/bold green]\n"
                    "      Simulate an inbound prospect reply (test Interested, Objection, OOO)\n\n"
                    "  [bold green]advance <id>[/bold green]\n"
                    "      Advance sequence cadence (simulates no-reply timeout)\n\n"
                    "  [bold green]logs <id>[/bold green]\n"
                    "      Display transparent reasoning and autonomous decision logs\n\n"
                    "  [bold green]models[/bold green]\n"
                    "      Check local Ollama server connection and installed models",
                    title="Agent Command Quick Reference",
                    border_style="cyan"
                ))

            elif action in ["demo", "demolead", "demo-lead"]:
                if arg and arg.lower() not in ["1", "2", "3", "founder", "hr", "cto", "lead"]:
                    handle_company_discovery(orchestrator, db, arg, mode="demo")
                else:
                    handle_demo_lead(orchestrator, db)

            elif action in ["settings", "config"]:
                handle_settings(db)

            elif action in ["approve", "send"]:
                if not arg.isdigit():
                    console.print("[red]Usage: approve <touch_id>[/red]")
                    continue
                touch_id = int(arg)
                try:
                    res = orchestrator.approve_and_send(touch_id)
                    console.print(f"[bold green]✔ Touch #{touch_id} approved and dispatched (simulated)![/bold green]")
                    console.print(f"Lead #{res['lead_id']} status updated to: [blue]IN_SEQUENCE[/blue] (Touch #{res['touch_number']}/4)")
                except Exception as e:
                    console.print(f"[red]Approval failed: {e}[/red]")

            elif action in ["leads", "list"]:
                display_leads(db)

            elif action in ["show", "inspect", "lead"]:
                if not arg.isdigit():
                    console.print("[red]Usage: show <lead_id>[/red]")
                    continue
                show_lead_details(db, int(arg))

            elif action in ["logs", "audit"]:
                if not arg.isdigit():
                    console.print("[red]Usage: logs <lead_id>[/red]")
                    continue
                show_decision_logs(db, int(arg))

            elif action in ["research", "prospect", "discover"] or (action == "add" and " at " in arg):
                parsed = parse_user_command(cmd)
                if parsed["type"] == "autonomous_discovery" and parsed.get("error"):
                    console.print(f"[red]{parsed['error']}[/red]")
                elif parsed["type"] == "autonomous_discovery":
                    if parsed.get("review"):
                        handle_discovery_review(orchestrator, run_id=parsed.get("run_id"))
                    else:
                        handle_autonomous_discovery(orchestrator, limit=parsed.get("limit"))
                elif parsed["type"] == "named_lead":
                    p_name = parsed["name"]
                    p_comp = parsed["company"]
                    p_role = parsed["role"]
                    email = parsed.get("email", "")
                    ind = parsed.get("industry", "")

                    console.print(f"[bold cyan]Initiating Autonomous Pipeline for {p_name} at {p_comp} ({p_role})...[/bold cyan]")
                    with console.status(f"[bold green]DuckDuckGo search + verification + Sequence Drafting..."):
                        result = orchestrator.onboard_and_launch_lead(
                            name=p_name,
                            company=p_comp,
                            role=p_role,
                            email=email,
                            industry=ind
                        )
                    console.print(f"[bold green]✔ Lead onboarded and Touch #1 drafted (Awaiting Approval)![/bold green] (Lead ID: {result['lead_id']}, Email: {result.get('email_validation', {}).get('status', 'NOT_PROVIDED')})")
                    show_lead_details(db, result["lead_id"])
                elif parsed["type"] == "company_discovery":
                    handle_company_discovery(orchestrator, db, parsed["company"], mode=parsed.get("mode", "live"))
                else:
                    company_name = arg.strip() if arg else Prompt.ask("Enter Company Name to Discover").strip()
                    if company_name:
                        handle_company_discovery(orchestrator, db, company_name, mode="live")
                    else:
                        console.print("[yellow]Please specify a company or prospect. Example: 'research NVIDIA' or 'Jensen Huang, NVIDIA, CEO'[/yellow]")

            elif action == "add":
                console.print("[bold cyan]Enter Lead Details for Research & Outreach:[/bold cyan]")
                name = Prompt.ask("Prospect Full Name").strip()
                company = Prompt.ask("Company Name").strip()
                role = Prompt.ask("Job Title / Role (e.g. VP Sales, CTO)").strip()
                email = Prompt.ask("Email (optional; leave blank if not provided)", default="").strip()
                industry = Prompt.ask("Industry (optional, e.g. SaaS, Fintech, Manufacturing)", default="").strip()

                with console.status(f"[bold green]Running Multi-Agent Pipeline for {name} at {company}..."):
                    result = orchestrator.onboard_and_launch_lead(
                        name=name,
                        company=company,
                        role=role,
                        email=email,
                        industry=industry
                    )

                console.print(f"[bold green]✔ Lead onboarded and Touch #1 drafted (Awaiting Approval)![/bold green] (Lead ID: {result['lead_id']}, Email: {result.get('email_validation', {}).get('status', 'NOT_PROVIDED')})")
                show_lead_details(db, result["lead_id"])

            elif action == "reply":
                if not arg:
                    console.print("[red]Usage: reply <lead_id>[/red]")
                    continue
                lead_id = int(arg)
                lead = db.get_lead(lead_id)
                if not lead:
                    console.print(f"[red]Lead #{lead_id} not found.[/red]")
                    continue

                console.print(f"[cyan]Simulate prospect reply for {lead['name']} ({lead['company']})[/cyan]")
                console.print("[dim]Example responses you can test:[/dim]")
                console.print("  1. 'Hey, this is interesting. Can you send over a demo link or calendar?' [INTERESTED]")
                console.print("  2. 'Please remove me from your list. Not interested.' [NOT_INTERESTED]")
                console.print("  3. 'We already use a competitor, so we are good for now.' [OBJECTION]")
                console.print("  4. 'I am out of the office until October 28th with limited email access.' [OUT_OF_OFFICE]")
                
                reply_text = Prompt.ask("Inbound Reply Text")
                with console.status("[bold magenta]Classifying reply and computing adaptive next action..."):
                    res = orchestrator.handle_inbound_reply(lead_id, reply_text)

                console.print("\n[bold]Agent Evaluation Result:[/bold]")
                cls = res["classification"]
                dec = res["decision"]
                console.print(f"Classification: [bold yellow]{cls['classification']}[/bold yellow] (Confidence: {cls.get('confidence', 0)*100:.0f}%)")
                console.print(f"Next Action Decision: [bold green]{dec['decision']}[/bold green] (New Status: {dec['status']})")
                console.print(f"[dim]Reasoning:[/dim] {dec['reasoning']}")
                console.print(f"[dim]Recommendation:[/dim] [cyan]{dec['recommended_action']}[/cyan]")

                if res.get("next_touch_draft"):
                    nxt = res["next_touch_draft"]
                    console.print(Panel(
                        f"[bold]Subject:[/bold] {nxt.get('subject')}\n\n{nxt['content']}\n\n"
                        f"[bold green]👉 Status: Draft - Awaiting Approval. Run 'approve {nxt['touch_id']}' to send.[/bold green]",
                        title=f"Autonomous Follow-up Touch Drafted",
                        border_style="yellow"
                    ))

            elif action == "advance":
                if not arg.isdigit():
                    console.print("[red]Usage: advance <lead_id> (simulates cadence timeout / no-reply)[/red]")
                    continue
                lead_id = int(arg)
                with console.status("[bold cyan]Advancing sequence cadence..."):
                    res = orchestrator.advance_cadence_no_reply(lead_id)
                dec = res["decision"]
                console.print(f"Decision: [bold green]{dec['decision']}[/bold green] -> Lead Status: {dec['status']}")
                console.print(f"Reasoning: {dec['reasoning']}")
                if res.get("next_touch_draft"):
                    nxt = res["next_touch_draft"]
                    console.print(Panel(
                        f"[bold]Subject:[/bold] {nxt.get('subject')}\n\n{nxt['content']}\n\n"
                        f"[bold green]👉 Status: Draft - Awaiting Approval. Run 'approve {nxt['touch_id']}' to send.[/bold green]",
                        title="Next Cadence Touch Generated",
                        border_style="yellow"
                    ))

            elif action == "models":
                models = ollama.list_available_models()
                console.print(f"Current Model: [bold cyan]{ollama.model}[/bold cyan]")
                console.print(f"Installed Models on Ollama: {models or 'None found'}")

            else:
                # Try universal structured command/identity parser before conversational fallback
                parsed_cmd = parse_user_command(cmd)
                if parsed_cmd["type"] == "named_lead":
                    p_name = parsed_cmd["name"]
                    p_comp = parsed_cmd["company"]
                    p_role = parsed_cmd["role"]
                    result = orchestrator.onboard_and_launch_lead(
                        name=p_name,
                        company=p_comp,
                        role=p_role,
                        email=parsed_cmd.get("email", ""),
                        industry=parsed_cmd.get("industry", ""),
                    )
                    console.print(f"[bold green]✔ Lead onboarded and Touch #1 drafted (Awaiting Approval)![/bold green] (Lead ID: {result['lead_id']})")
                    show_lead_details(db, result["lead_id"])
                    continue
                elif parsed_cmd["type"] == "company_discovery":
                    handle_company_discovery(orchestrator, db, parsed_cmd["company"], mode=parsed_cmd.get("mode", "live"))
                    continue

                # Conversational AI assistant query
                console.print("[yellow]Processing as agent conversational query...[/yellow]")
                try:
                    response = ollama.generate(
                        prompt=cmd,
                        system_prompt=(
                            "You are the conversational AI orchestrator for the Personalized Multi-Touch Sales Outreach Agent. "
                            "Assist the user with prospecting strategy, email copy reviews, sequence cadences, or answering questions."
                        )
                    )
                    console.print(Panel(response, title="Agent Response", border_style="cyan"))
                except Exception as e:
                    console.print(f"[red]Could not query Ollama: {e}[/red]")
                    console.print("[dim]Use commands like 'demo', 'add', 'leads', 'show 1', 'approve 1', 'reply 1'[/dim]")

        except KeyboardInterrupt:
            console.print("\n[dim]Exiting...[/dim]")
            break
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")

if __name__ == "__main__":
    main()
