"""`python -m aurel` / the `aurel` command: the interactive agent (aurel/harness), the single-file CLI (aurel/cli.py) and commands
that need the rest of this repo:

  aurel             the interactive agent in this folder · aurel -p "…" [--json] one task · aurel -c continue (aurel/harness/start.py)
  aurel do "…"      the same as aurel -p "…" (the single file keeps its own small `do`)
  aurel models · aurel keys   the AI models you can use, the default, your own provider keys (aurel/harness/modelcmds.py)
  aurel doctor      is everything in order: install, workspace, model, sandbox, settings files (aurel/harness/doctor.py)
  aurel update      is there a newer aurel, and the command that upgrades it (aurel/harness/update.py)
  aurel link …      connect THIS computer to your workspace (FarmLink: local AI tools as chats / agent tools) — aurel/farmlink.py
  aurel harness …   run the offline agent test harness against a bots_farm checkout (AUREL_FARM_DIR) — agent_harness/
                    (a developer tool: only in a git checkout of aurel-cli, not in the installed package)
"""
import os
import runpy
import subprocess
import sys
from pathlib import Path

from . import cli
from .harness import doctor, modelcmds, start, theme, update, wscmds

ROOT = Path(__file__).resolve().parent.parent
MORE = f"""{doctor.USAGE:<37} is everything in order (install, workspace, model, sandbox, TLS/CA, settings)
aurel update [--cached|--apply [--yes]] check for a newer aurel (or upgrade with --apply · alias: aurel upgrade)
aurel ws · aurel ask AGENT "…"       the workspace at a glance · one message to an agent
aurel rag [bases|search|ask|add|doc|use|guide|mcp]
                                      query, answer, manage and bridge workspace RAG knowledge bases
aurel workflows [show|run|runs|watch] list, run (name=value inputs, --test) and follow workflows
aurel routines · connections · db [TABLE] · logs · credit       more of the workspace (aurel ws --help)
aurel governance connections [--agent A] · governance set AGENT CONNECTOR level=… · aurel iam
                                      per-connection policies of an agent · change one · agent identities (IAM)
aurel link …                          connect THIS computer to the workspace (FarmLink) · aurel --version
"""


def c_link(a: list) -> None:
    f = Path(__file__).resolve().parent / "farmlink.py"
    if not f.is_file():
        cli.die("aurel/farmlink.py is missing — reinstall aurel")
    sys.argv = [str(f)] + a
    runpy.run_path(str(f), run_name="__main__")


def c_harness(a: list) -> None:
    if not (ROOT / "agent_harness").is_dir():
        cli.die("`aurel harness` is a developer tool that lives only in the aurel-cli repository: "
                "git clone https://github.com/nekrasovdmytro/aurel-cli && cd aurel-cli && python3 -m aurel harness …")
    farm = os.environ.get("AUREL_FARM_DIR", "")
    if not farm or not (Path(farm) / "agent.py").is_file():
        cli.die("The harness runs the real agent loop: set AUREL_FARM_DIR to a bots_farm checkout (it imports agent.py, connectors/, …).")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), farm, os.environ.get("PYTHONPATH", "")])}
    sys.exit(subprocess.call([sys.executable, "-m", "agent_harness.cli", *a], cwd=str(ROOT), env=env))


def c_do(a: list) -> None:
    goal = " ".join(x for x in a if x != "--yes")
    if not goal:
        cli.die('aurel do "what to do"')
    sys.exit(start.main(["-p", goal] + (["--yes"] if "--yes" in a else [])))


cli.CMDS.update({"link": c_link, "harness": c_harness, "do": c_do, "models": modelcmds.c_models, "keys": modelcmds.c_keys,
                 "doctor": doctor.c_doctor, "update": update.c_update, "upgrade": update.c_upgrade})
cli.CMDS.update({n: wscmds.cli_command(n) for n in ("ws", "ask", "rag", "workflows", "approvals", "governance", "iam", "routines", "connections", "db", "logs",
                                                       "credit")})


def main(argv=None) -> None:
    a = list(sys.argv[1:] if argv is None else argv)
    if a[:1] in (["-h"], ["--help"], ["help"]):
        print(start.__doc__.split("\n\n", 1)[1] + "\n" + modelcmds.USAGE + "\n" + MORE + "\n" + cli.__doc__.split("\n\n", 2)[2])
        return
    if a[:1] == ["--no-color"] and len(a) > 1 and not start.wants_harness(a[1:]):
        theme.set_override(False)
        cli.main(a[1:])
        return
    if start.wants_harness(a):
        try:
            code = start.main(a)
        except KeyboardInterrupt:
            code = 130
        sys.exit(code)
    cli.main(a)


if __name__ == "__main__":
    main()
