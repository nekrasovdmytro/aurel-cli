"""CLI interface for Agent Test Harness: execute, list, capture, tag, farms, and filter usecases."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import List, Optional

from agent_harness.models import AIMode, ConnectorMockMode, RunConfig, Usecase
from agent_harness.runner import run_usecase
from agent_harness.capture import export_run_to_fixture
from agent_harness.farms import get_all_farms, get_farm
from agent_harness.connectors_inspector import get_all_connectors_summary, get_single_connector_detail
from agent_harness.findings import get_findings_summary, update_finding, load_findings
from agent_harness.categories import (
    auto_tag_all_usecases,
    filter_usecases,
    get_categories_summary,
    get_labels_summary,
    load_all_usecases,
    load_usecase,
    smart_classify_usecase,
    update_usecase_tags,
    FIXTURES_DIR
)


def _env_key(name: str) -> Optional[str]:
    """The key from the environment, else from the farm's .env (never printed)."""
    import os
    if os.getenv(name):
        return os.getenv(name)
    try:
        for line in (Path(__file__).resolve().parent.parent / ".env").read_text().splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"') or None
    except OSError:
        pass
    return None


async def run_cases(case_ids: Optional[List[str]], config: RunConfig) -> int:
    cases = []
    if case_ids:
        for cid in case_ids:
            c = load_usecase(cid)
            if not c:
                print(f"❌ Usecase '{cid}' not found in {FIXTURES_DIR}")
                return 1
            cases.append(c)
    else:
        cases = filter_usecases(category=config.category, label=config.label)

    if not cases:
        filter_info = []
        if config.category:
            filter_info.append(f"category='{config.category}'")
        if config.label:
            filter_info.append(f"label='{config.label}'")
        print(f"⚠️ No usecase fixtures found{' matching ' + ', '.join(filter_info) if filter_info else ''}.")
        return 0

    scope_desc = f"All ({len(cases)})"
    if config.category:
        scope_desc = f"Category '{config.category}' ({len(cases)})"
    elif config.label:
        scope_desc = f"Label '{config.label}' ({len(cases)})"

    print(f"\n🚀 Running {scope_desc} Agent Test Usecases [AI Mode: {config.ai_mode.value.upper()} | Connectors: {config.connector_mode.value.upper()}]")
    print("=" * 80)

    passed_count = 0
    failed_count = 0
    if config.ai_mode == AIMode.MOCKED:                    # 🧠 live-AI cases have no recorded answers — they run only with --ai deepseek
        live = [c for c in cases if "live_ai" in (c.labels or []) and not c.mock_ai_responses]
        if live and not case_ids:
            print(f"⏭  {len(live)} live-AI case(s) skipped (run with --ai deepseek): {', '.join(c.id for c in live)}")
            cases = [c for c in cases if c not in live]

    for idx, c in enumerate(cases, 1):
        lbl_str = f" [{', '.join(c.labels)}]" if c.labels else ""
        print(f"\n[{idx}/{len(cases)}] ▶ Testing: {c.name} ({c.id})")
        print(f"    Category: {c.category}{lbl_str} | Agent: {c.agent}")
        print(f"    Task: {c.task[:65]}...")

        res = await run_usecase(c, config)

        status_icon = "✅ PASSED" if res.status == "passed" else ("❌ FAILED" if res.status == "failed" else "💥 ERROR")
        print(f"    Result: {status_icon} ({res.duration_ms} ms)")

        if res.error:
            print(f"    Error: {res.error}")

        if res.assertions:
            print("    Assertions:")
            for a in res.assertions:
                a_icon = "  ✓" if a.passed else "  ✗"
                print(f"    {a_icon} [{a.type.value}] {a.target}: {a.details or ''}")

        # AI Improvement Suggestions
        if getattr(res, "suggestions", None):
            for s in res.suggestions:
                sev_icon = "🚨" if s.get("severity") == "critical" else ("⚠️" if s.get("severity") == "warning" else "💡")
                print(f"    {sev_icon} [AI Suggestion - {s.get('category').upper()}]: {s.get('issue')}")
                if s.get("suggested_fix"):
                    print(f"       Advice: {s.get('suggested_fix')}")
                if s.get("patch"):
                    print(f"       Patch: {s.get('patch')}")

        if res.status == "passed":
            passed_count += 1
        else:
            failed_count += 1

    print("\n" + "=" * 80)
    print(f"🏁 SUMMARY: {passed_count} PASSED, {failed_count} FAILED out of {len(cases)} total usecases.")

    return 0 if failed_count == 0 else 1


def main():
    parser = argparse.ArgumentParser(description="Agent Test Harness CLI: Mocked Connectors, Farms & Labels Runner")
    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # run command
    run_parser = subparsers.add_parser("run", help="Run one, filtered, or all test usecases")
    run_parser.add_argument("cases", nargs="*", help="Usecase ID(s) to run (default: all matching filters)")
    run_parser.add_argument("--farm", "-f", default=None, help="Run all usecases belonging to a specific farm setup (e.g. support_bot, dmytro, photo_studio, healing_room)")
    run_parser.add_argument("--connector", default=None, help="Run all usecases for a specific connector (e.g. telegram, shopify, wordpress, email, google, meta_ads, web)")
    run_parser.add_argument("--category", "-c", default=None, help="Filter execution to specific category (e.g. support, threads, multi_agent)")
    run_parser.add_argument("--label", "-l", default=None, help="Filter execution to specific label (e.g. rag, auto-split, error-handling)")
    run_parser.add_argument("--ai", choices=["mocked", "deepseek"], default="mocked", help="AI provider mode (default: mocked)")
    run_parser.add_argument("--conn", "--connectors", dest="conn", choices=["auto", "happy", "error"], default="auto", help="Connector mode (default: auto)")
    run_parser.add_argument("--deepseek-key", default=None, help="DeepSeek API key (or use DEEPSEEK_API_KEY env)")
    run_parser.add_argument("--no-confirm", action="store_true", help="Do not auto-confirm created drafts")

    # list command
    list_parser = subparsers.add_parser("list", help="List available usecase fixtures with category/label filter")
    list_parser.add_argument("--category", "-c", default=None, help="Filter by category")
    list_parser.add_argument("--label", "-l", default=None, help="Filter by label")
    list_parser.add_argument("--search", "-s", default=None, help="Search text query in title, task, or labels")

    # farms command
    subparsers.add_parser("farms", help="List all registered farm setups and topologies")

    # connectors command
    conn_parser = subparsers.add_parser("connectors", help="List all 54 connectors, tools, and happy/error test coverage")
    conn_parser.add_argument("connector_name", nargs="?", default=None, help="Inspect a specific connector")

    # findings command
    find_parser = subparsers.add_parser("findings", help="Inspect and update prioritized architectural findings & weaknesses backlog")
    find_parser.add_argument("finding_id", nargs="?", default=None, help="Finding ID (e.g. FIND-001)")
    find_parser.add_argument("--priority", "-p", choices=["p0", "p1", "p2", "p3"], default=None, help="Set priority")
    find_parser.add_argument("--status", "-s", choices=["open", "in_progress", "resolved"], default=None, help="Set status")
    find_parser.add_argument("--notes", default=None, help="Append notes")

    # categories command
    subparsers.add_parser("categories", help="List all usecase categories and test counts")

    # labels command
    subparsers.add_parser("labels", help="List all labels and test counts")

    # tag command
    tag_parser = subparsers.add_parser("tag", help="Smart classify, add, or remove labels on usecases")
    tag_parser.add_argument("case_id", nargs="?", default=None, help="Usecase ID to tag")
    tag_parser.add_argument("--category", "-c", default=None, help="Set category")
    tag_parser.add_argument("--add", nargs="+", default=[], help="Labels to add")
    tag_parser.add_argument("--remove", nargs="+", default=[], help="Labels to remove")
    tag_parser.add_argument("--auto", action="store_true", help="Automatically infer category & labels with AI rules")
    tag_parser.add_argument("--all", action="store_true", help="Apply to all usecases")

    # capture command
    cap_parser = subparsers.add_parser("capture", help="A real run of any farm → a fixture (read-only, redacted on the server)")
    cap_parser.add_argument("run_id", type=int, help="Run ID (./farm harness runs --farm X)")
    cap_parser.add_argument("--farm", "--tenant", dest="farm", default="local", help="local (this Mac) or a hosted farm name, e.g. my-farm")
    cap_parser.add_argument("--id", default=None, help="Custom fixture ID")
    runs_parser = subparsers.add_parser("runs", help="Recent runs of a farm to capture (⚠️ failed first)")
    runs_parser.add_argument("--farm", "--tenant", dest="farm", default="local", help="local · a hosted farm name · all (every hosted farm, problems only)")
    runs_parser.add_argument("-n", type=int, default=30)

    # ui command
    ui_parser = subparsers.add_parser("ui", help="Start the interactive web dashboard")
    ui_parser.add_argument("--port", type=int, default=8008, help="Web server port (default: 8008)")
    ui_parser.add_argument("--host", default="127.0.0.1", help="Host address (default: 127.0.0.1)")

    # rag command
    rag_parser = subparsers.add_parser("rag", help="Run extensive RAG benchmark suite and sufficiency assessment")
    rag_parser.add_argument("--query", "-q", default=None, help="Inspect a specific query instead of running full suite")

    args = parser.parse_args()

    if not args.command or args.command == "run":
        case_ids = getattr(args, "cases", None) or []
        farm_filter = getattr(args, "farm", None)
        conn_filter = getattr(args, "connector", None)
        if farm_filter:
            farm = get_farm(farm_filter)
            if not farm:
                print(f"❌ Unknown farm setup '{farm_filter}'. Run `./farm harness farms` to see available setups.")
                sys.exit(1)
            case_ids = farm.usecase_ids
            print(f"🏡 Selected Farm Setup: {farm.icon} {farm.name} ({len(case_ids)} tests)")
        elif conn_filter:
            c = get_single_connector_detail(conn_filter)
            if not c:
                print(f"❌ Unknown connector '{conn_filter}'. Run `./farm harness connectors` to see all 54 connectors.")
                sys.exit(1)
            case_ids = c["test_ids"]
            print(f"🔌 Selected Connector: {c['emoji']} {c['label']} ({len(case_ids)} tests)")

        cfg = RunConfig(
            ai_mode=AIMode(getattr(args, "ai", "mocked")),
            connector_mode=ConnectorMockMode(getattr(args, "conn", "auto")),
            deepseek_api_key=getattr(args, "deepseek_key", None) or _env_key("DEEPSEEK_API_KEY"),
            auto_confirm_actions=not getattr(args, "no_confirm", False),
            category=getattr(args, "category", None),
            label=getattr(args, "label", None)
        )
        exit_code = asyncio.run(run_cases(case_ids if case_ids else None, cfg))
        sys.exit(exit_code)

    elif args.command == "farms":
        farms = get_all_farms()
        print(f"\n🏡 Registered Business Farm Setups ({len(farms)}):")
        print("=" * 80)
        for f in farms:
            print(f"\n{f.icon} {f.name} (id: {f.id}) — [{f.business_type}]")
            print(f"   Description: {f.description}")
            agent_names = ", ".join(f"{a.icon} {a.name} ({a.role})" for a in f.agents)
            print(f"   Agents ({len(f.agents)}): {agent_names}")
            print(f"   RAG Docs: {len(f.knowledge_docs)} verified business knowledge documents")
            print(f"   Linked Tests ({len(f.usecase_ids)}): {', '.join(f.usecase_ids)}")
        print()

    elif args.command == "connectors":
        if getattr(args, "connector_name", None):
            c = get_single_connector_detail(args.connector_name)
            if not c:
                print(f"❌ Connector '{args.connector_name}' not found.")
                sys.exit(1)
            print(f"\n{c['emoji']} Connector: {c['label']} ({c['name']})")
            print("=" * 75)
            print(f"Description: {c['description']}")
            print(f"Scope: {'🔒 Owner Only' if c['owner_only'] else ('👥 Multi-User' if c['per_user'] else '⚡ Platform Builtin')}")
            print(f"Tools ({c['tools_count']}):")
            for t in c["tools"]:
                req_str = f" [required: {', '.join(t['required'])}]" if t['required'] else ""
                print(f"  • {t['name']:<24} (risk: {t['risk']:<7}){req_str} — {t['description']}")
            multi_str = f", {c.get('multi_tests', 0)} Multi" if c.get('multi_tests') else ""
            print(f"\nAssociated Test Suites ({c['tests_count']}): {c['happy_tests']} Happy, {c['error_tests']} Error{multi_str}")
            for t_info in c.get("tests", []):
                s_icon = "🟢" if t_info.get("suite") == "happy" else ("🔴" if t_info.get("suite") == "error" else "🔀")
                collab_str = f" [Collaborators: {', '.join(t_info['collaborators'])}]" if t_info.get("collaborators") else ""
                print(f"  {s_icon} [{t_info.get('suite', '').upper():<5}] {t_info['name']} ({t_info['id']}){collab_str}")
            print()
        else:
            conns = get_all_connectors_summary()
            print(f"\n🔌 Registered Farm Connectors ({len(conns)}):")
            print("=" * 80)
            for c in conns:
                parts = []
                if c['happy_tests']: parts.append(f"{c['happy_tests']}H")
                if c['error_tests']: parts.append(f"{c['error_tests']}E")
                if c.get('multi_tests'): parts.append(f"{c['multi_tests']}M")
                test_str = " / ".join(parts) if parts else "0 tests"
                print(f"{c['emoji']} {c['label']:<24} ({c['name']:<14}) : {c['tools_count']:>2} tools | Tests: {test_str:<12} — {c['description'][:45]}...")
            print()

    elif args.command == "findings":
        if getattr(args, "priority", None) or getattr(args, "status", None) or getattr(args, "notes", None):
            if not args.finding_id:
                print("❌ Please specify finding ID (e.g. FIND-001) to update.")
                sys.exit(1)
            updated = update_finding(args.finding_id, priority=args.priority, status=args.status, notes=args.notes)
            if updated:
                print(f"✅ Updated {updated.id}: priority={updated.priority}, status={updated.status}")
            else:
                print(f"❌ Finding '{args.finding_id}' not found.")
                sys.exit(1)
        else:
            summary = get_findings_summary()
            print(f"\n🎯 Architectural Findings & Weaknesses Backlog ({summary['total']}):")
            print("=" * 85)
            print(f"Active Priorities: P0 Blocker: {summary['active_by_priority']['p0']} | P1 High: {summary['active_by_priority']['p1']} | P2 Medium: {summary['active_by_priority']['p2']} | P3 Low: {summary['active_by_priority']['p3']}")
            print(f"Status: Open: {summary['open']} | In Progress: {summary['in_progress']} | Resolved: {summary['resolved']}")
            print("-" * 85)
            for f in summary["findings"]:
                p_badge = f"[{f['priority'].upper()}]"
                s_icon = "🟢" if f["status"] == "resolved" else ("🔵" if f["status"] == "in_progress" else "🟡")
                print(f"{s_icon} {p_badge:<5} {f['id']:<9} [{f['component']:<20}] {f['title']}")
                print(f"   Root Cause: {f['root_cause']}")
                print(f"   AI Patch:   {f['ai_patch_recommendation'][:90]}...")
                if f.get("reproduction_test"):
                    print(f"   Repro Test: ./farm harness run {f['reproduction_test']}")
                print()

    elif args.command == "list":
        cases = filter_usecases(category=args.category, label=args.label, query=args.search)
        header = f"\n📂 Available Usecase Fixtures ({len(cases)}):"
        if args.category:
            header += f" [Category: {args.category}]"
        if args.label:
            header += f" [Label: {args.label}]"
        if args.search:
            header += f" [Search: '{args.search}']"
        print(header)
        print("-" * 90)
        for c in cases:
            lbls = f" tags: {', '.join(c.labels)}" if c.labels else ""
            print(f"• {c.id:<28} [{c.category:<12}] [{c.agent:<16}] {c.name}")
            if lbls:
                print(f"  └─{lbls}")
        print()

    elif args.command == "categories":
        cats = get_categories_summary()
        print("\n🗂 Available Test Categories:")
        print("-" * 75)
        for c in cats:
            active_badge = f"{c['count']} tests" if c['count'] > 0 else "0 tests"
            print(f"{c['icon']} {c['name']:<18} ({c['id']:<14}) : {active_badge:<10} — {c['description']}")
        print()

    elif args.command == "labels":
        lbls = get_labels_summary()
        print(f"\n🏷 Available Labels ({len(lbls)}):")
        print("-" * 50)
        for l in lbls:
            print(f"• {l['name']:<25} ({l['count']} usecase{'s' if l['count'] > 1 else ''})")
        print()

    elif args.command == "tag":
        if args.all or not args.case_id:
            if args.auto:
                res = auto_tag_all_usecases()
                print(f"✅ Auto-tagged {res['updated_count']} of {res['total']} usecases.")
                for item in res["updated"]:
                    print(f"   • {item['id']}: category={item['category']}, labels={item['labels']}")
            else:
                print("❌ Please specify a usecase ID or use --all --auto")
                sys.exit(1)
        else:
            if args.auto:
                c = load_usecase(args.case_id)
                if not c:
                    print(f"❌ Usecase '{args.case_id}' not found.")
                    sys.exit(1)
                cat, tags = smart_classify_usecase(c)
                updated = update_usecase_tags(args.case_id, category=cat, add_labels=tags)
                print(f"✅ Smart auto-tagged '{args.case_id}': category={updated.category}, labels={updated.labels}")
            else:
                updated = update_usecase_tags(
                    args.case_id,
                    category=args.category,
                    add_labels=args.add,
                    remove_labels=args.remove
                )
                if updated:
                    print(f"✅ Updated '{args.case_id}': category={updated.category}, labels={updated.labels}")
                else:
                    print(f"❌ Usecase '{args.case_id}' not found.")
                    sys.exit(1)

    elif args.command == "runs" and args.farm == "all":
        from agent_harness.capture import problems_all_farms
        try:
            farms = problems_all_farms(args.n)
        except Exception as e:
            print(f"❌ {e}")
            sys.exit(1)
        for fname, rows in farms.items():
            print(f"\n🏡 {fname} — {len(rows)} run(s) to look at")
            for r in rows:
                if r.get("error"):
                    print(f"   ⚠️ {r['error']}")
                    continue
                print(f"   ⚠️ #{r['id']:<6} {str(r['started_at'])[:16]}  {r['agent']:<14} {r['status']:<8} {(r.get('flags') or ''):<28} {r['task'][:60]}")
        print("\n→ ./farm harness capture <id> --farm <farm>   (a fixture; redacted on the server)")

    elif args.command == "runs":
        from agent_harness.capture import recent_runs
        try:
            rows = recent_runs(args.farm, args.n)
        except Exception as e:
            print(f"❌ {e}")
            sys.exit(1)
        for r in rows:
            bad = r["status"] != "done" or r["errors"]
            bad = bad or r.get("flags")
            print(f"{'⚠️ ' if bad else '✅'} #{r['id']:<6} {str(r['started_at'])[:16]}  {r['agent']:<12} {r['source']:<9} {r['status']:<8} {(r.get('flags') or '')[:24]:<24} {r['task']}")
        print(f"\n→ ./farm harness capture <id> --farm {args.farm}")

    elif args.command == "capture":
        try:
            p = export_run_to_fixture(args.run_id, tenant=args.farm, custom_id=args.id)
        except Exception as e:
            print(f"❌ {e}")
            sys.exit(1)
        if p:
            c = load_usecase(p.stem)
            print(f"✅ farm «{args.farm}» run #{args.run_id} → {p}")
            if c:
                print(f"   {len(c.mock_ai_responses)} AI steps · {len(c.mock_connector_responses)} mocked tools · {len(c.setup.get('agents') or [])} farm agents")
                for e in (c.metadata.get("errors") or [])[:5]:
                    print(f"   ⚠️ {e}")
            print(f"   replay: ./farm harness run {p.stem}            (recorded AI, tools mocked)")
            print(f"           ./farm harness run {p.stem} --ai deepseek   (real AI, tools still mocked)")
            print("   then edit its assertions to what SHOULD happen (see metadata.todo)")
        else:
            print(f"❌ Failed to export run #{args.run_id}")
            sys.exit(1)

    elif args.command == "ui":
        from agent_harness.app import serve
        serve(host=args.host, port=args.port)

    elif args.command == "rag":
        from agent_harness.rag_benchmark import run_rag_benchmark_suite, inspect_rag_query
        if getattr(args, "query", None):
            res = asyncio.run(inspect_rag_query(args.query))
            print(f"\n🔬 RAG Query Inspection: '{args.query}'")
            print("=" * 75)
            print(f"Stems: {res['extracted_stems']}")
            print(f"FTS5 SQL Match: {res['fts_match_query']}")
            print(f"Stopwords Filtered: {res['stopwords_removed']}")
            print(f"\nRetrieved Chunks ({res['hits_count']}):")
            for h in res["hits"]:
                print(f"• [{h['verdict']}] {h['title']} (overlap: {h['overlap_ratio']}%, score: {h['score']})")
                print(f"  Matched stems: {h['matched_stems']}")
                print(f"  Snippet: {h['snippet'][:150]}...")
            print()
        else:
            print("\n🧪 Running Extensive RAG Benchmark Battery (15 Scenarios)...")
            report = asyncio.run(run_rag_benchmark_suite())
            print("=" * 80)
            print(f"Tests: {report.passed}/{report.total_tests} PASSED | Failed: {report.failed}")
            print(f"MRR (Mean Reciprocal Rank): {report.mrr} | Precision@1: {report.precision_at_1}% | Precision@3: {report.precision_at_3}%")
            print(f"False-Positive Rejection Rate: {report.false_positive_rejection_rate}% | Avg Latency: {report.avg_latency_ms}ms")
            print("-" * 80)
            for r in report.results:
                icon = "✅" if r.passed else "❌"
                rank_str = f"#{r.rank}" if r.rank else "None"
                print(f"{icon} [{r.category.upper():<14}] {r.name:<45} (Rank: {rank_str})")
                if not r.passed:
                    print(f"   └─ {r.details}")
            
            suf = report.sufficiency_assessment
            print("\n" + "=" * 80)
            print(f"🏆 Sufficiency Verdict: {suf['verdict']} (Grade: {suf['grade']})")
            print(f"Summary: {suf['summary']}")
            if suf.get("weaknesses"):
                print("\n⚠️ Identified Weaknesses:")
                for w in suf["weaknesses"]:
                    print(f" • [{w['severity'].upper()}] {w['title']}")
                    print(f"   {w['description']}")
            if suf.get("patches"):
                print("\n💡 Suggested Self-Healing Patches:")
                for p in suf["patches"]:
                    print(f"\n--- [Patch for {p['target_file']}]: {p['description']} ---")
                    print(p["patch"])
            print()


if __name__ == "__main__":
    main()
