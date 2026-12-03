"""The UI's contract artifacts must match the contracts in DEAL 000. Run: pytest api/test_artifacts.py"""
import os
import shutil

import pytest

import check_artifacts as ca


@pytest.mark.skipif(not os.path.isdir(os.path.join(ca.DEAL, "out")), reason="DEAL 000 hasn't been built (forge build)")
def test_ui_artifacts_match_a_fresh_build():
    if shutil.which("forge"):
        ca.build()
    assert ca.compare() == []


def test_metadata_suffix_is_ignored_but_code_changes_are_not():
    code = "6080604052" + "aa" * 10
    meta = "a264697066735822" + "11" * 34 + "64736f6c63430008" + "1a" + "0033"   # trailing length 0x0033 = 51 bytes
    a, b = "0x" + code + meta, "0x" + code + meta.replace("11", "22")
    assert ca.strip_metadata(a) == ca.strip_metadata(b) == code
    assert ca.strip_metadata("0x" + code.replace("aa", "bb") + meta) != code


def test_compare_flags_a_changed_abi(tmp_path):
    import json
    ui = tmp_path / "ui"; ui.mkdir()
    out = tmp_path / "out"
    for name, built in ca.PAIRS.items():
        os.makedirs(out / os.path.dirname(built), exist_ok=True)
        art = {"abi": [], "bytecode": {"object": "0x6080"}, "deployedBytecode": {"object": "0x6080"}}
        json.dump(art, open(ui / name, "w"))
        json.dump(dict(art, abi=[{"type": "function", "name": "x"}]) if name == "CatBond.json" else art, open(out / built, "w"))
    problems = ca.compare(str(ui), str(out))
    assert len(problems) == 1 and "ABI" in problems[0]
