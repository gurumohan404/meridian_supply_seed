from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

NOTES_FILE = Path("challenge_09/outputs/notes.md")
BLOBS_DIR = Path("challenge_09/outputs/tool_blobs")
MEMORY_FILE = Path("challenge_09/outputs/customer_memory.json")

# Patterns that must NEVER be stored in long-term memory or notes
FORBIDDEN_SECRET_PATTERNS = [
    re.compile(r"\b(password|passwd|secret|api[_-]?key|bearer\s+[a-z0-9._\-]+|ssn|aadhaar|pan\s*card|cvv)\b", re.IGNORECASE),
]


def is_forbidden_memory(text: str) -> tuple[bool, str]:
    for pat in FORBIDDEN_SECRET_PATTERNS:
        m = pat.search(text or "")
        if m:
            return True, f"Blocked by never-store policy (matched '{m.group(0)}')."
    return False, ""


# --- Scratchpad (notes.md) ---

def read_scratchpad() -> str:
    if not NOTES_FILE.exists():
        return "(scratchpad empty)"
    return NOTES_FILE.read_text(encoding="utf-8")


def write_scratchpad(content: str, mode: str = "append") -> dict:
    blocked, reason = is_forbidden_memory(content)
    if blocked:
        return {"ok": False, "error": "FORBIDDEN_CONTENT", "message": reason}
    NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    if mode == "overwrite" or not NOTES_FILE.exists():
        header = "# Challenge 9 Scratchpad\n\n"
        NOTES_FILE.write_text(f"{header}- [{ts}] {content.strip()}\n", encoding="utf-8")
    else:
        with NOTES_FILE.open("a", encoding="utf-8") as f:
            f.write(f"- [{ts}] {content.strip()}\n")
    return {"ok": True, "notes_path": str(NOTES_FILE), "bytes": NOTES_FILE.stat().st_size}


# --- Tool-result hygiene (truncate, paginate, spill large payloads to file + handle) ---

def hygenize_tool_result(
    call_id: str,
    tool_name: str,
    raw_json: str,
    page: int = 1,
    page_size: int = 240,
    spill_threshold: int = 320,
) -> dict[str, Any]:
    raw_bytes = len(raw_json.encode("utf-8"))
    if raw_bytes <= spill_threshold:
        return {
            "tool": tool_name,
            "spilled": False,
            "total_bytes": raw_bytes,
            "page": 1,
            "total_pages": 1,
            "data": raw_json,
        }

    BLOBS_DIR.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", call_id)[:32]
    blob_path = BLOBS_DIR / f"{tool_name}_{safe_id}.json"
    blob_path.write_text(raw_json, encoding="utf-8")

    p_size = max(80, int(page_size))
    total_pages = max(1, (len(raw_json) + p_size - 1) // p_size)
    p_idx = max(1, min(int(page), total_pages))
    start = (p_idx - 1) * p_size
    end = start + p_size
    slice_txt = raw_json[start:end]

    return {
        "tool": tool_name,
        "spilled": True,
        "handle": str(blob_path),
        "total_bytes": raw_bytes,
        "page": p_idx,
        "total_pages": total_pages,
        "summary": f"Payload ({raw_bytes}B) written to {blob_path}; showing page {p_idx}/{total_pages}.",
        "slice": slice_txt,
    }


def read_tool_blob(handle: str, page: int = 1, page_size: int = 240) -> dict[str, Any]:
    h = (handle or "").strip()
    if not h or h in (".", "./", ".\\"):
        return {"ok": False, "error": "INVALID_HANDLE", "message": "Provide a valid spilled blob file path."}
    p = Path(h)
    if not p.exists() or not p.is_file():
        return {"ok": False, "error": "HANDLE_NOT_FOUND", "message": f"No blob file found at '{handle}'."}
# --- Long-term per-customer memory store (read / write / update + never-store guard) ---

def _load_customer_store() -> dict[str, dict[str, Any]]:
    if not MEMORY_FILE.exists():
        return {}
    try:
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_customer_store(data: dict[str, dict[str, Any]]) -> None:
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def customer_memory_op(
    action: str,
    customer_name: str,
    key: str = "preferences",
    value: str = "",
) -> dict[str, Any]:
    cust = (customer_name or "").strip()
    if not cust:
        return {"ok": False, "error": "MISSING_CUSTOMER", "message": "customer_name is required."}
    act = (action or "").strip().lower()
    store = _load_customer_store()
    cust_key = cust.lower()

    if act == "read":
        rec = store.get(cust_key)
        if not rec:
            return {"ok": True, "customer": cust, "found": False, "entries": {}}
        return {"ok": True, "customer": rec.get("customer_name", cust), "found": True, "entries": rec.get("entries", {})}

    if act in ("write", "update"):
        blocked, reason = is_forbidden_memory(f"{key} {value}")
        if blocked:
            return {"ok": False, "error": "FORBIDDEN_MEMORY", "message": reason}
        if not (value or "").strip():
            return {"ok": False, "error": "EMPTY_VALUE", "message": "value is required for write/update."}
        rec = store.get(cust_key) or {"customer_name": cust, "entries": {}}
        rec["entries"][(key or "note").strip()] = value.strip()
        rec["updated_at"] = datetime.now(timezone.utc).isoformat()
        store[cust_key] = rec
        _save_customer_store(store)
        return {"ok": True, "action": act, "customer": cust, "entries": rec["entries"]}

    return {"ok": False, "error": "INVALID_ACTION", "message": "Use action='read', 'write', or 'update'."}


# --- Compaction (preserve goal, decisions, open items, IDs; clear stale tool outputs; re-read notes.md) ---

def compact_messages(
    messages: list[dict[str, Any]],
    pinned_goal: str,
    keep_recent: int = 4,
) -> list[dict[str, Any]]:
    """
    Compact older turns into a compact summary while preserving:
      - pinned_goal (from step 1)
      - decisions made, open items, and IDs (e.g. MS-10422, MS-VLV-0200, Apex Industries)
      - current scratchpad (notes.md)
    Clears verbose raw tool outputs from older turns so context size stays bounded.
    """
    if len(messages) <= keep_recent + 2:
        return messages

    system_msg = messages[0]
    older = messages[1:-keep_recent]
    recent = messages[-keep_recent:]

    extracted_ids = sorted(set(re.findall(r"\b(?:MS-[A-Z0-9-]+|SKU-[A-Z0-9-]+)\b", " ".join(json.dumps(m) for m in older))))
    turn_notes: list[str] = []
    for m in older:
        role = m.get("role", "")
        if role == "tool":
            # Clear stale raw tool output to prevent context rot
            turn_notes.append("[tool output cleared during compaction]")
        elif role == "assistant" and m.get("content"):
            turn_notes.append(f"Decision/Note: {str(m['content'])[:110]}")
        elif role == "user" and m.get("content"):
            txt = str(m["content"])
            if "Compacted Summary" not in txt:
                turn_notes.append(f"Turn: {txt[:90]}")

    summary_block = (
        f"[Compacted Summary | Goal: {pinned_goal[:140]} | IDs: {', '.join(extracted_ids) if extracted_ids else 'none'}]\n"
        f"Notes/Open items: {' ; '.join(turn_notes[-6:])}\n"
        f"Scratchpad snapshot:\n{read_scratchpad()[:400]}"
    )

    compacted_user = {"role": "user", "content": summary_block}
    return [system_msg, compacted_user] + recent
