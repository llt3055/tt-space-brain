#!/usr/bin/env python3
"""Count distinct replica and capture flip-flops in a Yosys/OpenLane Verilog netlist."""

import argparse
import re
import sys
from pathlib import Path


TOP = "tt_um_space_brain"
REPLICAS = ("u_core_a", "u_core_b", "u_core_c")
CAPTURES = ("u_capture_a", "u_capture_b", "u_capture_c")
CAPTURE_FFS = 12    # two synchronizer flops, the edge detector, the pulse and eight data bits
TOTAL_FFS = 87      # 3 x 17 in the replicas and 3 x 12 in the capture paths, none anywhere else
IDENT = r"(?:\\\S+|[A-Za-z_$][\w$]*)"
MODULE = re.compile(rf"\bmodule\s+({IDENT})[^;]*;(.*?)\bendmodule\b", re.S)
INSTANCE = re.compile(rf"\s*({IDENT})(?=\s|#)\s*(?:#\s*\(.*\)\s*)?({IDENT})\s*\((.*)\)\s*", re.S)
REPLICA = re.compile(r"(?<![\w$])(u_core_[abc])(?=$|[.\s/:\[_$])")
CAPTURE = re.compile(r"(?<![\w$])(u_capture_[abc])(?=$|[.\s/:\[_$])")
STATE_Q_PIN = re.compile(
    r"\.(?:Q|QN|Q_N)\s*\(\s*\\?(u_core_[abc])[./](?:prev_sample|v_mem|spike)"
    r"(?:\s*\[[^\[\]]+\])?\s*\)"
)
YOSYS_FF = re.compile(r"\$(?:_?(?:a|s|al)?dff(?:[a-z]*)(?:_[a-z0-9]+_)?)", re.I)


def read_modules(netlist):
    """Extract the cell instances from Yosys write_verilog module bodies."""
    netlist = re.sub(r"/\*.*?\*/|//[^\n]*|\(\*.*?\*\)", "", netlist, flags=re.S)
    modules = {}
    for module, body in MODULE.findall(netlist):
        instances = []
        for statement in body.split(";"):
            match = INSTANCE.fullmatch(statement)
            if match:
                cell, name, ports = match.groups()
                instances.append((cell.lstrip("\\"), name.lstrip("\\"), ports))
        modules[module.lstrip("\\")] = instances
    return modules


def is_flip_flop(cell):
    if YOSYS_FF.fullmatch(cell):
        return True
    if cell.startswith(("sky130_", "gf180mcu_")):
        library_name = cell.split("__", 1)[-1].lower()
        return library_name.startswith(("df", "edf", "sdf"))
    return bool(re.fullmatch(r"(?:s?dff\w*|fd(?:ce|pe|re|se|cpe|rse)(?:_1)?)", cell, re.I))


def count_flops(modules, top):
    """Return (flops per replica, flops per capture path, flops in the whole design)."""
    matches = {replica: set() for replica in REPLICAS}
    captures = {capture: set() for capture in CAPTURES}
    every = set()

    def walk(module, path, ancestors):
        if module in ancestors:
            raise ValueError(f"recursive module instantiation at {'/'.join(path)}")
        instance_names = set()
        for cell, name, ports in modules[module]:
            cell_path = (*path, name)
            if name in instance_names:
                raise ValueError(f"duplicate instance name {'/'.join(cell_path)}")
            instance_names.add(name)
            if is_flip_flop(cell):
                every.add(cell_path)
                replica_names = set(REPLICA.findall("/".join(cell_path)))
                capture_names = set(CAPTURE.findall("/".join(cell_path)))
                if len(capture_names) == 1 and not replica_names:
                    captures[capture_names.pop()].add(cell_path)
                    continue
                if not replica_names:
                    # Shared CDC outputs can take on a replica's input name after
                    # flattening. Use only replica-owned state nets as a fallback.
                    replica_names = set(STATE_Q_PIN.findall(ports))
                if len(replica_names) == 1:
                    matches[replica_names.pop()].add(cell_path)
            elif cell in modules:
                walk(cell, cell_path, (*ancestors, module))

    walk(top, (), ())
    return (
        {replica: len(cells) for replica, cells in matches.items()},
        {capture: len(cells) for capture, cells in captures.items()},
        len(every),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path, help="synthesized Verilog netlist (*.nl.v)")
    parser.add_argument("--top", help=f"top module (defaults to {TOP} or the sole root module)")
    parser.add_argument("--expected-ffs", type=int, metavar="N", help="require exactly N FF instances per replica")
    parser.add_argument("--expected-capture-ffs", type=int, metavar="N", default=CAPTURE_FFS,
                        help=f"require exactly N FF instances per capture path (default {CAPTURE_FFS})")
    parser.add_argument("--expected-total-ffs", type=int, metavar="N", default=TOTAL_FFS,
                        help=f"require exactly N FF instances in the whole design (default {TOTAL_FFS})")
    args = parser.parse_args()
    if args.expected_ffs is not None and args.expected_ffs < 1:
        parser.error("--expected-ffs must be positive")
    if args.expected_capture_ffs < 1 or args.expected_total_ffs < 1:
        parser.error("--expected-capture-ffs and --expected-total-ffs must be positive")

    try:
        modules = read_modules(args.netlist.read_text(encoding="utf-8"))
        top = args.top or TOP
        if args.top is None and top not in modules:
            children = {cell for instances in modules.values() for cell, _, _ in instances}
            roots = modules.keys() - children
            if len(roots) == 1:
                top = roots.pop()
        if top not in modules:
            raise ValueError(f"top module {top!r} was not found")
        counts, captures, total = count_flops(modules, top)
    except (OSError, ValueError) as error:
        print(f"FAIL {args.netlist}: {error}", file=sys.stderr)
        return 1

    passed = all(counts.values())
    expectation = ""
    if args.expected_ffs is not None:
        passed = all(count == args.expected_ffs for count in counts.values())
        expectation = f", expected {args.expected_ffs} FF instances per replica"
    # A flop shared between replicas, or one that synthesis merged or moved out of
    # its replica, shows up as a wrong capture count or a wrong total.
    passed = passed and all(count == args.expected_capture_ffs for count in captures.values())
    passed = passed and total == args.expected_total_ffs
    expectation += f", {args.expected_capture_ffs} per capture path, {args.expected_total_ffs} in total"
    status = "PASS" if passed else "FAIL"
    print(f"{status} {args.netlist} ({top}{expectation})")
    for replica, count in counts.items():
        print(f"  {replica}: {count} FF instances")
    for capture, count in captures.items():
        print(f"  {capture}: {count} FF instances")
    print(f"  whole design: {total} FF instances")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
