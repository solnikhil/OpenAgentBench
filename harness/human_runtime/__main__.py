"""python -m harness.human_runtime --seat <pseudonym> | --task <id> --participant <pseudonym>"""
import argparse
import json
import sys
from pathlib import Path

from harness.agent.loop import FRAMINGS
from harness.human_runtime.seats import SeatError, load_pilot, seat_slots, task_slot
from harness.human_runtime.server import Runtime, serve
from harness.paths import data_root

DEFAULT_PILOT = Path("pilots") / "human-calibration-20261119.json"


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python -m harness.human_runtime",
        description="Serve a local page where a person plays a task through the same agent loop, "
                    "world and grader as a model. No model is called.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--seat", metavar="PSEUDONYM",
                        help="Solver pseudonym in the pilot file, for example participant-19a.")
    target.add_argument("--task", metavar="TASK_ID", help="Any task id, outside a pilot.")
    parser.add_argument("--pilot", type=Path, help=f"Seat file for --seat. Default: {DEFAULT_PILOT.as_posix()}")
    parser.add_argument("--slot", metavar="SEAT_NN", help="With --seat, serve one slot only, for example seat-03.")
    parser.add_argument("--suite", help="With --task, the suite to look in. Default: every suite.")
    parser.add_argument("--participant", help="With --task, the pseudonym to record. Never a real name.")
    parser.add_argument("--out", type=Path, help="Where sessions are written. Default: the pilot's out, "
                                                 "else runs/humans.")
    parser.add_argument("--framing", choices=sorted(FRAMINGS), help="Default: the pilot's framing, else legacy-v1.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765, help="0 picks a free port.")
    parser.add_argument("--allow-repeat", action="store_true",
                        help="Let a task with a recorded session be started again. Earlier artifacts are kept.")
    parser.add_argument("--list", action="store_true",
                        help="Print the slot to task mapping for the operator and exit.")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    root = data_root()
    out, framing = args.out, args.framing
    try:
        if args.seat:
            if args.suite or args.participant:
                parser.error("--suite and --participant belong to --task")
            pilot_path = args.pilot or root / DEFAULT_PILOT
            pilot = load_pilot(pilot_path)
            if pilot.get("surface", "api") != "api":
                raise SeatError("this runtime serves the api surface only")
            participant = args.seat
            slots = seat_slots(pilot, participant, root, args.slot)
            out = out or Path(pilot.get("out") or "runs/humans")
            framing = framing or pilot.get("framing") or "legacy-v1"
        else:
            if args.pilot or args.slot:
                parser.error("--pilot and --slot belong to --seat")
            if not args.participant or not args.participant.strip():
                parser.error("--task needs --participant (a pseudonym)")
            participant = args.participant
            slots = task_slot(args.task, args.suite, root)
            out = out or Path("runs/humans")
            framing = framing or "legacy-v1"
    except SeatError as exc:
        parser.error(str(exc))
    if args.list:
        for item in slots:
            task = item["task"]
            print(json.dumps({"slot": item["slot"], "label": item["label"], "task_id": task.metadata["id"],
                              "task_version": task.metadata.get("version"), "task_hash": task.digest}))
        return 0
    runtime = Runtime(participant, slots, out, framing=framing, allow_repeat=args.allow_repeat,
                      log=lambda line: print(line, flush=True))
    return serve(runtime, args.host, args.port)


if __name__ == "__main__":
    sys.exit(main())
