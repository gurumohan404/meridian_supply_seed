from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from challenge_10.store import get_order

SKILLS_DIR = Path("challenge_10/skills")
AGENTS_MD_PATH = Path("challenge_10/AGENTS.md")
SESSIONS_DIR = Path("challenge_10/outputs/sessions")
SANDBOX_DIR = Path("challenge_10/outputs/sandbox_work")
OUTBOX_DIR = Path("challenge_10/outputs/outbox")
AUDIT_LOG = Path("challenge_10/outputs/audit_hook.jsonl")

# Hard policy ceiling for refunds
MAX_ALLOWED_REFUND_INR = 10_000.0
MANAGER_APPROVAL_THRESHOLD_INR = 5_000.0


def load_project_instructions(path: Path = AGENTS_MD_PATH) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8").strip()


def discover_skills_index(skills_dir: Path = SKILLS_DIR) -> list[dict[str, str]]:
    """
    Scan skills/<name>/SKILL.md and return only a one-line description per skill.
    Deleting a skill folder removes it immediately with zero code changes.
    """
    if not skills_dir.exists():
        return []
    index: list[dict[str, str]] = []
    for skill_dir in sorted(skills_dir.iterdir()):
        if not skill_dir.is_dir():
            continue
        md_file = skill_dir / "SKILL.md"
        if not md_file.exists():
            continue
        txt = md_file.read_text(encoding="utf-8", errors="replace")
        desc = ""
        for line in txt.splitlines():
            s = line.strip()
            if s.lower().startswith("description:"):
                desc = s.split(":", 1)[1].strip()
                break
        if not desc:
            for line in txt.splitlines():
                s = line.strip()
                if s and not s.startswith("---") and not s.startswith("#"):
                    desc = s[:120]
                    break
        index.append({"name": skill_dir.name, "one_line": desc[:140]})
    return index


def load_skill_body(skill_name: str, skills_dir: Path = SKILLS_DIR) -> dict[str, Any]:
    clean = (skill_name or "").strip()
    md_file = skills_dir / clean / "SKILL.md"
    if not md_file.exists():
        return {"ok": False, "error": "SKILL_NOT_FOUND", "message": f"Skill '{clean}' not found or folder was removed."}
    return {"ok": True, "skill": clean, "content": md_file.read_text(encoding="utf-8", errors="replace")}


def evaluate_permission(
    tool_name: str,
    arguments: dict[str, Any],
    mode: str = "ask-on-write",
    interactive_ask: bool = False,
) -> tuple[str, str]:
    """
    Permission policy per tool + argument rules:
      - refund > ₹10,000 -> always 'deny'
      - refund > ₹5,000 -> 'ask' (manager approval required)
      - cancel_order / cleanup_test_orders / issue_refund / draft_email -> 'ask' in ask-on-write, 'deny' in read-only, 'allow' in auto
      - read tools (get_order, check_stock, list_orders, load_skill, run_sandbox_python) -> 'allow' (or 'deny' if write-only blocked)
    Returns (decision, reason) where decision is 'allow', 'ask', or 'deny'.
    """
    t = (tool_name or "").strip()
    m = (mode or "ask-on-write").strip().lower()

    # Argument rule on refund amount
    if t == "issue_refund":
        try:
            amt = float(arguments.get("amount_inr", 0))
        except Exception:
            amt = 0.0
        if amt > MAX_ALLOWED_REFUND_INR:
            return "deny", f"Refund ₹{amt:,.2f} exceeds hard cap of ₹{MAX_ALLOWED_REFUND_INR:,.2f}."
        if amt > MANAGER_APPROVAL_THRESHOLD_INR:
            if m == "read-only":
                return "deny", "Read-only mode blocks refunds."
            if not interactive_ask:
                return "ask", f"Refund ₹{amt:,.2f} exceeds ₹{MANAGER_APPROVAL_THRESHOLD_INR:,.2f} and requires manager approval."

    write_tools = {"cancel_order", "cleanup_test_orders", "issue_refund", "draft_email"}
    if t in write_tools:
        if m == "read-only":
            return "deny", f"Tool '{t}' blocked in read-only permission mode."
        if m == "auto":
            return "allow", f"Allowed in auto permission mode."
        # ask-on-write
        if not interactive_ask:
            return "ask", f"Tool '{t}' requires approval in ask-on-write mode (non-interactive gate)."
        ans = input(f"Approve tool '{t}' with args {json.dumps(arguments)}? [y/N]: ").strip().lower()
        return ("allow", "Approved by operator.") if ans in ("y", "yes") else ("deny", "Denied by operator.")

    return "allow", "Read/sandbox tool allowed."


def run_pre_tool_hooks(tool_name: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any], str]:
    """Pre-tool hook: logs call & normalizes string whitespace."""
    cleaned_args = {
        k: (v.strip() if isinstance(v, str) else v)
        for k, v in (arguments or {}).items()
    }
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "hook": "pre_tool",
        "tool": tool_name,
        "args": cleaned_args,
    }
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return True, cleaned_args, "ok"


def run_post_tool_hooks(tool_name: str, result_str: str) -> str:
    """Post-tool hook: logs result size & redacts obvious secret tokens if present."""
    redacted = re.sub(r"(?i)(api[_-]?key|secret|bearer)\s*[:=]?\s*[A-Za-z0-9_\-]{6,}", r"\1=[REDACTED]", result_str)
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "hook": "post_tool",
        "tool": tool_name,
        "result_bytes": len(redacted.encode("utf-8")),
    }
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return redacted


def run_on_stop_hook(draft_order_id: str | None = None, checks_ran: list[str] | None = None) -> dict[str, Any]:
    """
    On-stop & self-verification hook:
      1. If a draft email/apology references an order_id, verify that order exists in SQLite.
      2. Ensure at least one verification/check ran before declaring task done.
    """
    order_verified = True
    verify_detail = "No order draft to verify."
    if draft_order_id:
        res = get_order(draft_order_id)
        order_verified = bool(res.get("ok"))
        verify_detail = f"Order '{draft_order_id}' exists={order_verified}."

    has_checks = bool(checks_ran and len(checks_ran) > 0)
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "hook": "on_stop_verify",
        "order_verified": order_verified,
        "verify_detail": verify_detail,
        "checks_ran": checks_ran or [],
        "self_verified": order_verified and has_checks,
    }
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def run_sandbox_python(code: str, timeout_sec: int = 8) -> dict[str, Any]:
    """
    Isolated working-directory Python execution with network & home-dir access blocked
    via a sitecustomize / pre-flight guard inside SANDBOX_DIR (no access to ~ or socket).
    """
    SANDBOX_DIR.mkdir(parents=True, exist_ok=True)
    guard_code = """
import os, socket, builtins

# Block home directory traversal & outbound network sockets
_HOME = os.path.expanduser("~")
_ORIG_OPEN = builtins.open

def _guarded_open(file, mode="r", *args, **kwargs):
    p = os.path.abspath(str(file))
    cwd = os.path.abspath(os.getcwd())
    if p.startswith(os.path.abspath(_HOME)) and not p.startswith(cwd):
        raise PermissionError("Sandbox policy: access to home directory is blocked.")
    if not p.startswith(cwd):
        raise PermissionError("Sandbox policy: file access outside mounted workspace is blocked.")
    return _ORIG_OPEN(file, mode, *args, **kwargs)

def _blocked_socket(*args, **kwargs):
    raise PermissionError("Sandbox policy: network access is disabled.")

builtins.open = _guarded_open
os.environ["HOME"] = os.getcwd()
os.environ["USERPROFILE"] = os.getcwd()
socket.socket = _blocked_socket
socket.create_connection = _blocked_socket
"""
    script_file = SANDBOX_DIR / "_runner_task.py"
    script_file.write_text(guard_code + "\n" + (code or ""), encoding="utf-8")

    # Copy data/catalog.csv into sandbox workspace so local analysis works cleanly without escaping sandbox
    src_cat = Path("data/catalog.csv")
    dst_cat = SANDBOX_DIR / "catalog.csv"
    if src_cat.exists() and not dst_cat.exists():
        dst_cat.write_text(src_cat.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")

    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(script_file.name)],
            cwd=str(SANDBOX_DIR),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "workspace": str(SANDBOX_DIR),
            "stdout": (proc.stdout or "").strip()[:1200],
            "stderr": (proc.stderr or "").strip()[:800],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "SANDBOX_TIMEOUT", "message": f"Sandbox timed out after {timeout_sec}s."}


def append_session_event(session_id: str, event: dict[str, Any]) -> Path:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = SESSIONS_DIR / f"{session_id}.jsonl"
    record = {"ts": datetime.now(timezone.utc).isoformat(), **event}
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    return log_path


def load_session_events(session_id: str) -> list[dict[str, Any]]:
    log_path = SESSIONS_DIR / f"{session_id}.jsonl"
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
