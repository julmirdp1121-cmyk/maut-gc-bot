"""
Auto GC Bot
----------------------------------------------------------------
- Auto detects GCs from Message Requests / Hidden Requests
- Approves them and starts watching
- After join / detect → sends preset welcome message once
- Per-GC ON / OFF:  bot on  /  bot off   (admins only)
- On any user message (when ON): replies with @username + preset
- *changepreset(text) → change preset for ALL GCs
- Fast poll for message detection

Commands (admin only):
  bot on              → enable auto-reply in THIS GC
  bot off             → disable auto-reply in THIS GC
  *changepreset(text) → set new preset message (global)
  *status             → show status for this GC
  *detect             → force scan requests + inbox groups now
"""

from instagrapi import Client
from instagrapi.exceptions import LoginRequired, ClientError
import time
import re
import threading

# ====================== SETTINGS ======================
SESSION_ID = "53382080635%3AXXjyKNMUGap9Fb%3A16%3AAYnOCWlMZlhwf5Ou-550K_u-A_5IRp7VcI4QmCLWaA"

ADMIN_IDS = [
    19541657640,
    54167384559,
    33870684316,
    51383401272,
]

# Default preset (message mat Kar Teri bahen chod dunga)
PRESET_MESSAGE = "⟨⟨https://ig.me/j/Ot-eJ4Xb5umxiDfA/  ⟨⟨ #AAYU.randike ⟩⟩ #𝙏𝙀𝙍𝘼 #𝘽𝘼𝘼𝙋 #𝘽𝙃𝙀 #𝙏𝙄𝙆𝘼 #𝙃 10 #𝘿𝙄𝙉 #𝙎𝙀 #𝙐𝙋𝘼𝙍❓"

# How often to scan pending requests (seconds)
REQUEST_SCAN_INTERVAL = 25

# How often to poll messages in active GCs (fast)
MSG_POLL_INTERVAL = 0.4

# How many messages to fetch per GC each poll
MSG_FETCH_AMOUNT = 8
# ======================================================

cl = Client()
cl.login_by_sessionid(SESSION_ID)
print("✅ Logged in with session id")

ADMIN_IDS = set(int(x) for x in ADMIN_IDS)
my_user_id = int(cl.user_id)

# thread_id → {"on": bool, "seen": set, "welcomed": bool, "title": str}
gc_state = {}
active_threads = set()
seen_global = set()

preset_lock = threading.Lock()
current_preset = PRESET_MESSAGE

_last_request_scan = 0
_running = True


def get_username(user_id: int) -> str:
    """Best-effort username lookup with cache-less fallback."""
    try:
        info = cl.user_info(user_id)
        uname = getattr(info, "username", None)
        if uname:
            return uname
    except Exception:
        pass
    return str(user_id)


def is_group_thread(t) -> bool:
    is_group = bool(getattr(t, "is_group", False))
    users = getattr(t, "users", None) or []
    ttype = str(getattr(t, "thread_type", "") or "").lower()
    return is_group or len(users) > 1 or "group" in ttype


def thread_title(t) -> str:
    return (
        getattr(t, "thread_title", None)
        or getattr(t, "title", None)
        or f"GC-{getattr(t, 'id', '?')}"
    )


def ensure_gc(thread_id: int, title: str = ""):
    """Register a GC if new. Returns True if newly added."""
    tid = int(thread_id)
    if tid in gc_state:
        if title and not gc_state[tid].get("title"):
            gc_state[tid]["title"] = title
        active_threads.add(tid)
        return False

    gc_state[tid] = {
        "on": True,          # default ON when newly joined
        "seen": set(),
        "welcomed": False,
        "title": title or f"GC-{tid}",
    }
    active_threads.add(tid)
    print(f"➕ New GC registered: {gc_state[tid]['title']} ({tid})")
    return True


def send_welcome(thread_id: int):
    """Send preset once when bot is added / GC first detected."""
    state = gc_state.get(thread_id)
    if not state or state.get("welcomed"):
        return
    try:
        with preset_lock:
            msg = current_preset
        cl.direct_send(msg, thread_ids=[thread_id])
        state["welcomed"] = True
        print(f"👋 Welcome sent → {state.get('title')} ({thread_id})")
    except Exception as e:
        print(f"Welcome fail {thread_id}: {e}")


def approve_pending_requests(amount: int = 30):
    """
    Scan message requests + pending inbox, approve group invites,
    register them and send welcome.
    """
    found = 0

    # Method 1: direct_requests (newer)
    try:
        if hasattr(cl, "direct_requests"):
            reqs = cl.direct_requests(amount=amount)
            for t in reqs or []:
                tid = int(getattr(t, "id", 0) or 0)
                if not tid:
                    continue
                if not is_group_thread(t):
                    # still approve 1:1 if you want — skip non-groups for this bot
                    continue
                try:
                    if hasattr(cl, "direct_request_approve"):
                        cl.direct_request_approve(tid)
                    title = thread_title(t)
                    is_new = ensure_gc(tid, title)
                    if is_new:
                        # preload seen so we don't reply to old msgs
                        try:
                            old = cl.direct_messages(tid, amount=15)
                            for m in old:
                                gc_state[tid]["seen"].add(m.id)
                                seen_global.add(m.id)
                        except Exception:
                            pass
                        send_welcome(tid)
                        found += 1
                except Exception as e:
                    print(f"Approve request fail {tid}: {e}")
    except Exception as e:
        print(f"direct_requests error: {e}")

    # Method 2: pending inbox (older / fallback)
    try:
        pending = cl.direct_pending_inbox(amount=amount)
        for t in pending or []:
            tid = int(getattr(t, "id", 0) or 0)
            if not tid:
                continue
            if not is_group_thread(t):
                continue
            try:
                # Approving pending: some versions use private endpoint
                if hasattr(cl, "direct_request_approve"):
                    cl.direct_request_approve(tid)
                else:
                    # Fallback: just open the thread (sometimes moves it)
                    try:
                        cl.direct_thread(tid, amount=1)
                    except Exception:
                        pass
                title = thread_title(t)
                is_new = ensure_gc(tid, title)
                if is_new:
                    try:
                        old = cl.direct_messages(tid, amount=15)
                        for m in old:
                            gc_state[tid]["seen"].add(m.id)
                            seen_global.add(m.id)
                    except Exception:
                        pass
                    send_welcome(tid)
                    found += 1
            except Exception as e:
                print(f"Pending approve fail {tid}: {e}")
    except Exception as e:
        print(f"pending_inbox error: {e}")

    return found


def scan_inbox_groups(amount: int = 40):
    """Also pick up groups already in main inbox that we don't track yet."""
    added = 0
    try:
        threads = cl.direct_threads(amount=amount)
        for t in threads or []:
            if not is_group_thread(t):
                continue
            tid = int(getattr(t, "id", 0) or 0)
            if not tid:
                continue
            title = thread_title(t)
            is_new = ensure_gc(tid, title)
            if is_new:
                try:
                    old = cl.direct_messages(tid, amount=15)
                    for m in old:
                        gc_state[tid]["seen"].add(m.id)
                        seen_global.add(m.id)
                except Exception:
                    pass
                send_welcome(tid)
                added += 1
    except Exception as e:
        print(f"inbox scan error: {e}")
    return added


def reply_with_preset(thread_id: int, message):
    """Always reply with @username + preset (even if user only replied to a msg)."""
    try:
        uid = int(message.user_id)
    except Exception:
        return

    uname = get_username(uid)
    with preset_lock:
        body = current_preset

    text = f"@{uname} {body}"
    try:
        # Prefer threaded reply under their message
        cl.direct_send(text, thread_ids=[thread_id], reply_to_message=message)
        print(f"↩️ Replied @{uname} in {thread_id}")
    except Exception:
        try:
            cl.direct_send(text, thread_ids=[thread_id])
            print(f"↩️ Sent @{uname} (no reply-to) in {thread_id}")
        except Exception as e:
            print(f"Reply fail {thread_id}: {e}")


def process_message(thread_id: int, message):
    global current_preset
    state = gc_state.get(thread_id)
    if not state:
        return

    mid = getattr(message, "id", None)
    if not mid or mid in state["seen"] or mid in seen_global:
        return
    state["seen"].add(mid)
    seen_global.add(mid)

    try:
        sender_id = int(message.user_id)
    except Exception:
        return

    if sender_id == my_user_id:
        return

    text = (getattr(message, "text", None) or "").strip()
    is_admin = sender_id in ADMIN_IDS
    lower = text.lower().strip()

    # ---------- ADMIN COMMANDS ----------
    if is_admin and text:
        if lower in ["bot on", "boton", "*bot on"]:
            state["on"] = True
            try:
                cl.direct_send("🟢 Bot ON in this GC", thread_ids=[thread_id])
            except Exception:
                pass
            print(f"🟢 ON → {state.get('title')}")
            return

        if lower in ["bot off", "botoff", "*bot off"]:
            state["on"] = False
            try:
                cl.direct_send("🔴 Bot OFF in this GC", thread_ids=[thread_id])
            except Exception:
                pass
            print(f"🔴 OFF → {state.get('title')}")
            return

        if lower in ["*status", "bot status", "*botstatus"]:
            try:
                with preset_lock:
                    p = current_preset
                cl.direct_send(
                    f"📊 Status [{state.get('title')}]\n"
                    f"Bot: {'🟢 ON' if state['on'] else '🔴 OFF'}\n"
                    f"Preset: {p[:80]}{'...' if len(p) > 80 else ''}\n"
                    f"Watching {len(active_threads)} GCs",
                    thread_ids=[thread_id],
                )
            except Exception:
                pass
            return

        if lower in ["*detect", "*scan", "*detectmode"]:
            try:
                cl.direct_send("🔍 Scanning requests + inbox...", thread_ids=[thread_id])
            except Exception:
                pass
            n1 = approve_pending_requests()
            n2 = scan_inbox_groups()
            try:
                cl.direct_send(
                    f"✅ Scan done\nRequests/new: {n1}\nInbox new: {n2}\nTotal GCs: {len(active_threads)}",
                    thread_ids=[thread_id],
                )
            except Exception:
                pass
            return

        if text.startswith("*changepreset(") or text.startswith("*preset("):
            match = re.search(r"\*(?:changepreset|preset)\s*\((.*)\)", text, re.DOTALL)
            if match:
                new_p = match.group(1).strip()
                if new_p:
                    with preset_lock:
                        current_preset = new_p
                    try:
                        cl.direct_send(
                            f"✅ Preset updated:\n{new_p[:120]}{'...' if len(new_p) > 120 else ''}",
                            thread_ids=[thread_id],
                        )
                    except Exception:
                        pass
                    print(f"📝 Preset → {new_p[:50]}")
                else:
                    try:
                        cl.direct_send(
                            "Usage: *changepreset(your new message)",
                            thread_ids=[thread_id],
                        )
                    except Exception:
                        pass
            return

    # ---------- AUTO REPLY ----------
    # Works for normal messages AND when someone replies to a message
    if not state.get("on"):
        return

    # Skip pure admin commands already handled above
    if text and (text.startswith("*") or lower.startswith("bot ")):
        return

    # Reply to any user activity: text msg, reply-to-msg, sticker/media with caption, etc.
    is_reply = bool(getattr(message, "reply", None) or getattr(message, "replied_to_message", None))
    has_content = bool(text) or is_reply or bool(getattr(message, "media", None))

    if not has_content:
        return

    reply_with_preset(thread_id, message)


def request_scanner_loop():
    """Background: periodically check pending / hidden requests."""
    global _last_request_scan
    while _running:
        try:
            now = time.time()
            if now - _last_request_scan >= REQUEST_SCAN_INTERVAL:
                _last_request_scan = now
                n = approve_pending_requests()
                if n:
                    print(f"🔍 Auto-approved / added {n} GC(s) from requests")
                # light inbox pass less often
                scan_inbox_groups(amount=20)
        except Exception as e:
            print(f"Request scanner error: {e}")
        time.sleep(5)


def main():
    global current_preset

    print("=" * 55)
    print("  Auto GC Bot – requests + per-GC on/off + preset reply")
    print("=" * 55)
    print(f"Admins : {list(ADMIN_IDS)}")
    print(f"Preset : {current_preset[:60]}")
    print("Commands:")
    print("  bot on / bot off")
    print("  *changepreset(text)")
    print("  *status")
    print("  *detect")
    print("-" * 55)

    # Initial scan
    print("🔍 Initial scan...")
    approve_pending_requests(amount=40)
    scan_inbox_groups(amount=50)
    print(f"✅ Watching {len(active_threads)} GC(s)")

    # Background request watcher
    t = threading.Thread(target=request_scanner_loop, daemon=True)
    t.start()

    while True:
        try:
            if not active_threads:
                time.sleep(2)
                continue

            for tid in list(active_threads):
                try:
                    msgs = cl.direct_messages(tid, amount=MSG_FETCH_AMOUNT)
                    for m in reversed(msgs):
                        process_message(tid, m)
                except LoginRequired:
                    print("❌ Session expired (LoginRequired)")
                    return
                except Exception as e:
                    err = str(e).lower()
                    if "login_required" in err:
                        print("❌ Session expired")
                        return
                    if "403" not in err:
                        print(f"Poll error {tid}: {e}")

            # Trim seen sets
            if len(seen_global) > 8000:
                seen_global.clear()
                for st in gc_state.values():
                    if len(st["seen"]) > 500:
                        st["seen"] = set(list(st["seen"])[-200:])

            time.sleep(MSG_POLL_INTERVAL)

        except KeyboardInterrupt:
            print("\nStopped by user")
            break
        except Exception as e:
            print(f"Loop error: {e}")
            time.sleep(3)


if __name__ == "__main__":
    main()
