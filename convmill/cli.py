"""Command line: inspect, validate, generate (A3). No machine commands.

    python -m convmill inspect  JOB.json
    python -m convmill validate JOB.json [--tools tool.tbl] [--json]
    python -m convmill suggest  JOB.json [--tools tool.tbl] [--apply] [--json]
    python -m convmill generate JOB.json --units inch|mm -o OUT.ngc [--tools tool.tbl]
                                [--overwrite] [--no-update-job]

Exit codes: 0 ok, 1 findings block generation, 2 usage or file error,
3 output conflict (the NGC exists and differs from the last generation).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

from convmill import __version__
from convmill.core.persistence import JobFileError
from convmill.core.units import fmt
from convmill.planning.schedule import describe


def _tools_path(value: str) -> str:
    """``--tools standard`` means the bundled ready-to-go table."""
    if value == "standard":
        from convmill.tools.table import standard_table_path
        return standard_table_path()
    return value


def cmd_tooltable(args) -> int:
    """List the bundled tool table, or write it (for the mill's LinuxCNC config)."""
    from convmill.tools.table import read_standard, records, standard_table_path
    if args.output:
        if os.path.exists(args.output) and not args.force:
            print(f"error: {args.output} exists (use --force to replace it)", file=sys.stderr)
            return 2
        shutil.copyfile(standard_table_path(), args.output)
        print(f"wrote {args.output}: every Z offset is 0, touch each tool off before use")
        return 0
    for t in records(read_standard()):
        print(f"{t.label:<26} {t.note}")
    return 0


def _workspace(args):
    from convmill.app import storage
    from convmill.app.workspace import Workspace
    from convmill.profiles.profile import ProfileStore
    ws = Workspace.open(args.job, ProfileStore(storage.profiles_dir()))
    if getattr(args, "profile", None):
        if ws.profiles.get(args.profile) is None:
            raise JobFileError(f"unknown profile {args.profile}")
        ws.job.profile_id = args.profile
    if getattr(args, "tools", None):
        ws.load_tools(_tools_path(args.tools))
    return ws


def cmd_inspect(args) -> int:
    ws = _workspace(args)
    job = ws.job
    out = {
        "name": job.name, "id": job.id, "schema_version": job.schema_version,
        "app_version": job.app_version, "display_units": job.display_units,
        "profile": job.profile_id, "order": job.order_mode,
        "placements": [p.work_offset for p in job.active_placements()],
        "features": [{"id": f.id, "kind": f.kind, "name": f.name} for f in job.features],
        "operations": [{"id": o.id, "kind": o.kind, "name": o.name, "enabled": o.enabled,
                        "tool": o.tool, "features": o.feature_ids} for o in job.operations],
        "tools_referenced": sorted({o.tool for o in job.operations if o.tool is not None}),
        "notes": ws.report.notes, "read_only": ws.report.read_only,
        "last_generated": {k: (job.generated or {}).get(k) for k in
                           ("revision", "path", "units", "output_digest")} if job.generated else None,
    }
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    u = job.display_units
    print(f"{job.name}  ({job.id}, schema {job.schema_version}, units {u})")
    print(f"Profile: {job.profile_id or 'none'} | Order: {job.order_mode} | "
          f"Offsets: {', '.join(out['placements']) or 'none'}")
    for n in ws.report.notes:
        print(f"  note: {n}")
    print(f"Features ({len(job.features)}):")
    for f in job.features:
        print(f"  {f.name:<24} {f.kind}")
    print(f"Toolpaths ({len(job.operations)}):")
    for i, o in enumerate(job.operations, 1):
        t = f"T{o.tool}" if o.tool is not None else "--"
        h = o.heights
        z = (f"Z {fmt(h.surface_z, 'length', u, False)} to {fmt(h.bottom_z, 'length', u, False)}"
             if h else "")
        flag = "" if o.enabled else " (suppressed)"
        print(f"  {i:02d} {o.name:<24} {o.kind:<14} {t:<4} {z}{flag}")
    return 0


def _print_findings(findings) -> None:
    for f in findings:
        mark = " (accepted)" if f.accepted else ""
        print(f"  [{f.severity.upper()}] {f.message}{mark}")


def cmd_validate(args) -> int:
    ws = _workspace(args)
    plan, findings = ws.check()
    if args.json:
        print(json.dumps({"complete": plan.complete,
                          "findings": [f.as_dict() for f in findings],
                          "schedule": describe(ws.job, plan.occurrences)}, indent=2))
    else:
        print(f"{ws.job.name}: {len(plan.occurrences)} scheduled toolpaths, "
              f"{'complete' if plan.complete else 'incomplete'}")
        for line in describe(ws.job, plan.occurrences):
            print("  " + line)
        print("Findings:" if findings else "No findings.")
        _print_findings(findings)
    return 1 if any(f.blocking for f in findings) else 0


def cmd_sheet(args) -> int:
    from convmill.assist import setup_sheet
    ws = _workspace(args)
    plan, findings = ws.check()
    gen = ws.job.generated or {}
    html = setup_sheet.render(ws.job, plan, findings, ws.tools, args.units,
                              program=gen.get("path", "") if isinstance(gen, dict) else "")
    with open(args.output, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"Setup sheet written to {args.output}")
    return 0


def cmd_generate(args) -> int:
    from convmill.app.workspace import GenerationBlocked, OutputConflict
    ws = _workspace(args)
    try:
        res = ws.generate(args.output, args.units, overwrite=args.overwrite)
    except GenerationBlocked as e:
        print("Generation blocked. Resolve or accept these first:", file=sys.stderr)
        _print_findings(e.findings)
        return 1
    except OutputConflict as e:
        print(str(e), file=sys.stderr)
        return 3
    if not args.no_update_job and not ws.report.read_only:
        ws.save()
    m, s = divmod(int(res.plan.seconds), 60)
    print(f"Wrote {res.path} (revision {res.revision}, {res.units}, "
          f"sha256 {res.digest[:12]}, est. {m} min {s:02d} s)")
    return 0


def cmd_suggest(args) -> int:
    """Suggested speeds and feeds per toolpath for the job's material.
    --apply writes them into the job (rpm, feeds and depth per pass)."""
    from convmill.app.edits import apply_cut_data, cut_data_for
    from convmill.planning.cutdata import material
    ws = _workspace(args)
    job = ws.job
    mat = material(job.material)
    if mat is None:
        print("The job has no workpiece material: set it in the job setup first",
              file=sys.stderr)
        return 1
    profile = ws.profile or ws.profiles.default()
    rows = []
    for i, op in enumerate(job.operations, 1):
        s = cut_data_for(job, op, ws.tools, profile)
        if s is None:
            continue
        if args.apply:
            if ws.report.read_only:
                print("error: the job is read only", file=sys.stderr)
                return 2
            apply_cut_data(job, op.id, ws.tools, profile)
        rows.append({"op": op.id, "name": op.name, "tool": op.tool, "rpm": s.rpm,
                     "feed_xy": s.feed_xy, "feed_plunge": s.feed_plunge,
                     "stepdown": s.stepdown, "sfm": round(s.sfm), "chip_load": s.chip_load,
                     "basis": s.basis, "assumptions": s.assumptions, "limits": s.limits})
        if not args.json:
            print(f"{i:02d} {op.name} (T{op.tool}): {s.summary()}")
            for line in s.basis + s.assumptions + s.limits:
                print(f"     {line}")
    if args.apply and rows:
        ws.save()
    if args.json:
        print(json.dumps({"material": mat.id, "applied": bool(args.apply),
                          "toolpaths": rows}, indent=2))
    elif not rows:
        print("No toolpath has a tool with a known diameter")
    return 0


def cmd_send(args) -> int:
    """Send to Edit without the GUI (SIM round trips, scripts): offer the
    job's last generated program to the running mill GUI and print its
    review_result. Exit 0 accepted, 1 rejected, 4 not sendable/unanswered."""
    import threading

    from convmill.app import handoff
    from convmill.link.peer import CamClient
    ws = _workspace(args)
    try:
        body = handoff.review_request(ws)
    except handoff.NotSendable as e:
        print(f"not sendable: {e}", file=sys.stderr)
        return 4
    done, box = threading.Event(), {}

    def state(s, detail):
        box["state"] = (s, detail)
        if s == "connected":
            done.set()

    def got(msg):
        if msg["kind"] == "review_result" and msg["body"]["request"] == body["request"]:
            box["result"] = msg["body"]
            done.set()

    client = CamClient(__version__, got, state, args.endpoint, retry=0.5)
    client.start()
    try:
        if not done.wait(args.timeout):
            print(f"mill not connected: {box.get('state', ('', 'timeout'))[1]}",
                  file=sys.stderr)
            return 4
        done.clear()
        client.send("open_for_review", body)
        print(f"offered {body['program']['path']} (revision {body['program']['revision']}, "
              f"sha256 {body['program']['digest'][:12]}); waiting for the mill...", flush=True)
        if not done.wait(args.answer_timeout):
            print("no review_result (the mill may still be showing its dialog)", file=sys.stderr)
            return 4
    finally:
        client.stop()
    res = box["result"]
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"{res['outcome']}{' (' + res['reason'] + ')' if res['reason'] else ''}: "
              f"{res['message']}")
    return 0 if res["outcome"] == "accepted" else 1


def cmd_review(args) -> int:
    """Offline review of any .ngc: checks and a summary (exit 1 on errors)."""
    from convmill.review import ngc
    with open(args.program, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    lim = ngc.Limits()
    if args.tools:
        from convmill.tools.table import read_table
        snap = read_table(args.tools)
        lim.tools = set(snap.tools)
        lim.radius = {n: t.diameter / 2 for n, t in snap.tools.items() if t.diameter}
    r = ngc.read(text, lim)
    for f in r.findings:
        print(f"{args.program}:{f.line}: {f.severity}: {f.message}")
    print(ngc.summary(r))
    return 1 if r.counts()["error"] else 0


def cmd_doctor(args) -> int:
    from convmill.runtime import FAIL, report, run_checks, worst
    checks = run_checks(gui=not args.headless)
    print(report(checks))
    return 1 if worst(checks) == FAIL else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="convmill", description="Conversational Mill CAM")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("inspect", cmd_inspect), ("validate", cmd_validate),
                     ("generate", cmd_generate)):
        p = sub.add_parser(name)
        p.add_argument("job")
        p.add_argument("--tools", help="LinuxCNC tool table (offline copy), or \"standard\" for the bundled one")
        p.add_argument("--profile", help="machine profile id")
        p.set_defaults(fn=fn)
        if name != "generate":
            p.add_argument("--json", action="store_true")
        else:
            p.add_argument("--units", required=True, choices=("inch", "mm"),
                           help="output units (explicit, A3)")
            p.add_argument("-o", "--output", required=True)
            p.add_argument("--overwrite", action="store_true",
                           help="replace an existing NGC even if it was edited")
            p.add_argument("--no-update-job", action="store_true",
                           help="do not record the generation in the job file")
    p = sub.add_parser("suggest", help="suggested speeds and feeds for the job's material")
    p.add_argument("job")
    p.add_argument("--tools", help="LinuxCNC tool table (offline copy), or \"standard\" for the bundled one")
    p.add_argument("--profile", help="machine profile id")
    p.add_argument("--apply", action="store_true",
                   help="write the suggestions into the job (rpm, feeds, depth per pass)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_suggest)
    p = sub.add_parser("sheet", help="write the operator setup sheet (HTML)")
    p.add_argument("job")
    p.add_argument("--tools", help="LinuxCNC tool table (offline copy), or \"standard\" for the bundled one")
    p.add_argument("--profile", help="machine profile id")
    p.add_argument("--units", choices=("inch", "mm"), help="default: the job's display units")
    p.add_argument("-o", "--output", required=True)
    p.set_defaults(fn=cmd_sheet)
    p = sub.add_parser("send", help="Send to Edit: offer the last generated program "
                                    "to the running mill GUI (never loads or starts it)")
    p.add_argument("job")
    p.add_argument("--endpoint", help="mill endpoint file (default: the usual one)")
    p.add_argument("--timeout", type=float, default=10.0, help="seconds to wait for the mill")
    p.add_argument("--answer-timeout", type=float, default=300.0,
                   help="seconds to wait for the operator's answer")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_send)
    p = sub.add_parser("review", help="offline review of a .ngc program: checks and summary")
    p.add_argument("program")
    p.add_argument("--tools", help="LinuxCNC tool table, to check tool numbers")
    p.set_defaults(fn=cmd_review)
    p = sub.add_parser("tooltable", help="list or write the bundled ready-to-go tool table")
    p.add_argument("-o", "--output", help="write the table here (e.g. the mill's tool.tbl)")
    p.add_argument("--force", action="store_true", help="replace an existing file")
    p.set_defaults(fn=cmd_tooltable)
    p = sub.add_parser("doctor", help="check this Python, PyQt5 and optional libraries")
    p.add_argument("--headless", action="store_true", help="skip the GUI (PyQt5) check")
    p.set_defaults(fn=cmd_doctor)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (JobFileError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
