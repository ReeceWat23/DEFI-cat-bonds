"""
Fail if the contract artifacts the UI ships are stale.

The UI deploys bonds and triggers from ui/src/artifacts/*.json, copies of
Foundry output from DEAL 000. If CatBond.sol changes and the copy isn't
refreshed, the UI would deploy OLD bytecode to mainnet. This compares each
artifact's ABI and creation/runtime bytecode (ignoring the compiler's
trailing metadata hash, which differs by build path) with a fresh build.

    python3 api/check_artifacts.py            # builds with forge, compares
    python3 api/check_artifacts.py --no-build # compares against existing out/
Refresh with:  (cd "DEAL 000" && forge build) then copy the two JSON files, e.g.
    cp "DEAL 000/out/CatBond.sol/CatBond.json" ui/src/artifacts/CatBond.json
    cp "DEAL 000/out/Setup.s.sol/Deal000Trigger.json" ui/src/artifacts/ManualTrigger.json
"""
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DEAL = os.path.join(ROOT, "DEAL 000")

# UI artifact -> Foundry output it is copied from
PAIRS = {
    "CatBond.json": "out/CatBond.sol/CatBond.json",
    "ManualTrigger.json": "out/Setup.s.sol/Deal000Trigger.json",   # Deal000Trigger is what Setup deploys
}


def _code(d, key):
    v = d[key]
    return v["object"] if isinstance(v, dict) else v


def strip_metadata(hex_code: str) -> str:
    """Drop the CBOR metadata blob (length = last 2 bytes) from solc bytecode."""
    h = hex_code[2:] if hex_code.startswith("0x") else hex_code
    if len(h) < 4:
        return h
    n = int(h[-4:], 16) * 2 + 4
    return h[:-n] if 0 < n < len(h) else h


def compare(ui_dir=None, out_dir=None) -> list[str]:
    ui_dir = ui_dir or os.path.join(ROOT, "ui", "src", "artifacts")
    out_dir = out_dir or DEAL
    problems = []
    for name, built in PAIRS.items():
        with open(os.path.join(ui_dir, name)) as f:
            ui = json.load(f)
        with open(os.path.join(out_dir, built)) as f:
            fresh = json.load(f)
        if ui["abi"] != fresh["abi"]:
            problems.append(f"{name}: ABI differs from {built}")
        for key in ("bytecode", "deployedBytecode"):
            if strip_metadata(_code(ui, key)) != strip_metadata(_code(fresh, key)):
                problems.append(f"{name}: {key} differs from {built}")
    return problems


def build():
    if not shutil.which("forge"):
        raise SystemExit("forge not found: install Foundry or pass --no-build")
    subprocess.run(["forge", "build"], cwd=DEAL, check=True, capture_output=True)


if __name__ == "__main__":
    if "--no-build" not in sys.argv:
        build()
    problems = compare()
    for p in problems:
        print("STALE", p)
    print("artifacts match the contracts" if not problems else "refresh ui/src/artifacts (see this file's docstring)")
    sys.exit(1 if problems else 0)
