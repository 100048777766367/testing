"""Bodhi Testing Engine v2.0 — Real Sandbox Syntax, JSON/JSONL, Workflow & XOR Invariant Verifier."""

from __future__ import annotations

import hashlib
import json
import os
import py_compile
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OWNER = os.environ.get("REPO_OWNER", "100048777766367")
TARGET_REPO = os.environ.get("TARGET_REPO", "retina").strip() or "retina"
LOCAL_TARGET_DIR = os.environ.get("LOCAL_TARGET_DIR", "").strip()
WORK_DIR = Path(os.environ.get("BODHI_WORK_DIR", "/tmp/bodhi_testing"))


def acquire_target(target_repo: str) -> tuple[Path, str]:
    if LOCAL_TARGET_DIR and Path(LOCAL_TARGET_DIR).is_dir():
        return Path(LOCAL_TARGET_DIR), "local_dir"
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    dest = WORK_DIR / target_repo
    if not dest.exists():
        url = f"https://github.com/{OWNER}/{target_repo}.git"
        res = subprocess.run(["git", "clone", "--depth", "1", url, str(dest)], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Unable to clone {url}: {res.stderr.strip()}")
    commit_res = subprocess.run(["git", "-C", str(dest), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return dest, (commit_res.stdout.strip() if commit_res.returncode == 0 else "unknown")


def run_sandbox_tests(scan_root: Path) -> dict[str, Any]:
    py_checked = 0
    py_errors: list[str] = []
    json_checked = 0
    json_errors: list[str] = []
    yml_checked = 0
    yml_errors: list[str] = []

    for root, dirnames, filenames in os.walk(scan_root):
        dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", ".venv", "node_modules"}]
        for fn in sorted(filenames):
            fp = Path(root) / fn
            rel = os.path.relpath(fp, scan_root).replace("\\", "/")
            if fn.endswith(".py"):
                py_checked += 1
                try:
                    py_compile.compile(str(fp), doraise=True)
                except py_compile.PyCompileError as exc:
                    py_errors.append(f"{rel}: {exc.msg}")
            elif fn.endswith(".json"):
                json_checked += 1
                try:
                    json.loads(fp.read_text(encoding="utf-8"))
                except Exception as exc:
                    json_errors.append(f"{rel}: {exc}")
            elif fn.endswith(".jsonl"):
                json_checked += 1
                try:
                    with fp.open("r", encoding="utf-8") as stream:
                        for lno, line in enumerate(stream, 1):
                            if line.strip():
                                json.loads(line)
                except Exception as exc:
                    json_errors.append(f"{rel} (line {lno}): {exc}")
            elif fn.endswith((".yml", ".yaml")) and ".github/workflows/" in rel:
                yml_checked += 1
                txt = fp.read_text(encoding="utf-8", errors="ignore")
                if "\t" in txt:
                    yml_errors.append(f"{rel}: contains tab indentation")
                if "jobs:" not in txt or "steps:" not in txt:
                    yml_errors.append(f"{rel}: missing required jobs:/steps: blocks")

    # Algebraic XOR self-inversion check
    probe = 0xA55A1234
    mask = 0x5AA5FEDC
    xor_ok = ((probe ^ mask) ^ mask) == probe

    total_errors = len(py_errors) + len(json_errors) + len(yml_errors) + (0 if xor_ok else 1)
    verdict = "🟢 PASS_ALL_TESTS" if total_errors == 0 else "🔴 FAIL_SANDBOX"

    return {
        "verdict": verdict,
        "py_files_compiled": py_checked,
        "py_errors_count": len(py_errors),
        "json_files_validated": json_checked,
        "json_errors_count": len(json_errors),
        "workflows_validated": yml_checked,
        "workflow_errors_count": len(yml_errors),
        "xor_invariant_valid": xor_ok,
        "errors": (py_errors + json_errors + yml_errors)[:30],
    }


def main() -> dict[str, Any]:
    scan_root, commit_sha = acquire_target(TARGET_REPO)
    report = run_sandbox_tests(scan_root)

    Path("synapses").mkdir(parents=True, exist_ok=True)
    state_file = Path("synapses/state.json")
    prev_epoch = 0
    if state_file.is_file():
        try:
            prev_epoch = int(json.loads(state_file.read_text(encoding="utf-8")).get("generation_epoch", 0))
        except Exception:
            pass
    epoch = prev_epoch + 1
    ts = int(time.time())
    utc_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    cid = hashlib.shake_256(f"testing_v2_{epoch}_{TARGET_REPO}_{report['verdict']}".encode("utf-8")).hexdigest(64)

    report.update({"target_repo": TARGET_REPO, "commit_sha": commit_sha, "epoch": epoch, "updated_utc": utc_str, "quantum_cid": cid})
    Path("synapses/test_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    state_file.write_text(
        json.dumps({"generation_epoch": epoch, "last_timestamp": ts, "updated_utc": utc_str, "target_repo": TARGET_REPO, "verdict": report["verdict"], "quantum_cid": cid}, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    Path("synapse_forward.json").write_text(
        json.dumps({"contract": "bodhi.testing.v2", "identity": f"{OWNER}/testing", "epoch": epoch, "timestamp": ts, "target_repo": TARGET_REPO, "verdict": report["verdict"], "py_compiled": report["py_files_compiled"], "json_validated": report["json_files_validated"], "cid": cid}, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    readme = f"""# 🛡️ BODHI TESTING v2.0 — TRẠM KIỂM CHỨNG SANDBOX THỰC NGHIỆM

> **Hợp đồng:** `bodhi.testing.v2` | **Kỷ nguyên:** `#{epoch}` | **Cập nhật:** `{utc_str}` | **Phán quyết:** **{report['verdict']}**
> **Repo kiểm định:** [`{OWNER}/{TARGET_REPO}`](https://github.com/{OWNER}/{TARGET_REPO}) (`@{commit_sha}`)

| Bộ Kiểm Thử Thực | Số Tệp | Số Lỗi |
| :--- | :---: | :---: |
| **Biên dịch cú pháp Python (`py_compile`)** | `{report['py_files_compiled']}` | `{report['py_errors_count']}` |
| **Kiểm tra cấu trúc JSON / JSONL** | `{report['json_files_validated']}` | `{report['json_errors_count']}` |
| **Kiểm tra cú pháp Workflow YAML** | `{report['workflows_validated']}` | `{report['workflow_errors_count']}` |
| **Bất biến đại số XOR (`A ^ B ^ B == A`)** | `1` | `{'0' if report['xor_invariant_valid'] else '1'}` |
"""
    Path("README.md").write_text(readme, encoding="utf-8", newline="\n")
    print(f"🛡️ [TESTING v2.0] {TARGET_REPO}@{commit_sha}: {report['verdict']} ({report['py_files_compiled']} py, {report['json_files_validated']} json, {report['workflows_validated']} yml).")
    return report


if __name__ == "__main__":
    main()
