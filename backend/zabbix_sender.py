"""
WPEX Orchestrator — Zabbix Sender
Periodically polls every wpex relay container for stats and pushes
metrics into Zabbix via Zabbix API (host/item management) and
ZabbixSender (data ingestion on port 10051).

Metrics pushed per relay:
  wpex.bytes_rx            — cumulative bytes received across all peers
  wpex.bytes_tx            — cumulative bytes sent across all peers
  wpex.active_peers        — number of currently connected peers
  wpex.total_peers         — total peers known to the relay
  wpex.handshake_success   — handshake success rate (%)
  wpex.total_handshakes    — total handshake attempts
  wpex.uptime_seconds      — relay process uptime in seconds
"""

import os
import logging
import requests
from datetime import datetime
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from pyzabbix import ZabbixSender, ZabbixMetric
from fastapi import APIRouter

logger = logging.getLogger("zabbix_sender")

# ── Configuration ────────────────────────────────────────────────────
ZABBIX_HOST      = os.environ.get("ZABBIX_HOST", "host.docker.internal")
ZABBIX_API_URL   = os.environ.get("ZABBIX_URL", f"http://{ZABBIX_HOST}:8080")
ZABBIX_SENDER_PORT = int(os.environ.get("ZABBIX_SENDER_PORT", "10051"))
ZABBIX_USER      = os.environ.get("ZABBIX_USER", "Admin")
ZABBIX_PASS      = os.environ.get("ZABBIX_PASS", "zabbix")
POLL_INTERVAL    = int(os.environ.get("ZABBIX_POLL_INTERVAL", "60"))

HOST_GROUP_NAME  = "WPEX Relays"

# ── Metric definitions ────────────────────────────────────────────────
ITEM_DEFS = [
    {"key": "wpex.bytes_rx",          "name": "Bytes Received (total)",       "units": "B", "value_type": 3},
    {"key": "wpex.bytes_tx",          "name": "Bytes Sent (total)",           "units": "B", "value_type": 3},
    {"key": "wpex.active_peers",      "name": "Active Peers",                 "units": "",  "value_type": 3},
    {"key": "wpex.total_peers",       "name": "Total Peers",                  "units": "",  "value_type": 3},
    {"key": "wpex.handshake_success", "name": "Handshake Success Rate",       "units": "%", "value_type": 0},
    {"key": "wpex.total_handshakes",  "name": "Total Handshakes",             "units": "",  "value_type": 3},
    {"key": "wpex.uptime_seconds",    "name": "Relay Uptime",                 "units": "s", "value_type": 0},
    {"key": "wpex.active_sessions",   "name": "Active Sessions",             "units": "",  "value_type": 3},
]

# ── State ─────────────────────────────────────────────────────────────
_last_sync = {
    "time": None,
    "status": "never",
    "hosts_pushed": 0,
    "errors": [],
}

router = APIRouter(prefix="/api/zabbix/sender", tags=["zabbix_sender"])


# ── Zabbix JSON-RPC client (raw requests, no py-zabbix ZabbixAPI) ────
_req_id = 0

def _zbx_call(method: str, params: dict, auth: Optional[str] = None) -> dict:
    """Make a Zabbix API JSON-RPC call, raise on error."""
    global _req_id
    _req_id += 1
    payload = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
        "auth": auth,
        "id": _req_id,
    }
    r = requests.post(
        f"{ZABBIX_API_URL}/api_jsonrpc.php",
        json=payload,
        timeout=10,
        verify=False,
    )
    r.raise_for_status()
    data = r.json()
    if "error" in data:
        raise Exception(data["error"].get("data", data["error"]))
    return data["result"]


def _zbx_login() -> str:
    """Authenticate and return auth token."""
    return _zbx_call("user.login", {"user": ZABBIX_USER, "password": ZABBIX_PASS})


def _ensure_host_group(auth: str) -> str:
    groups = _zbx_call("hostgroup.get", {"filter": {"name": [HOST_GROUP_NAME]}, "output": ["groupid"]}, auth)
    if groups:
        return groups[0]["groupid"]
    res = _zbx_call("hostgroup.create", {"name": HOST_GROUP_NAME}, auth)
    return res["groupids"][0]


def _ensure_host(auth: str, host_name: str, groupid: str) -> str:
    hosts = _zbx_call("host.get", {"filter": {"host": [host_name]}, "output": ["hostid"]}, auth)
    if hosts:
        return hosts[0]["hostid"]
    res = _zbx_call("host.create", {
        "host": host_name,
        "name": host_name,
        "groups": [{"groupid": groupid}],
        "interfaces": [{
            "type": 1, "main": 1, "useip": 1,
            "ip": "127.0.0.1", "dns": "", "port": "10050",
        }],
    }, auth)
    return res["hostids"][0]


def _ensure_items(auth: str, hostid: str) -> None:
    """Ensure all metric items exist for this host (Zabbix trapper type=2)."""
    existing = _zbx_call("item.get", {
        "hostids": hostid,
        "search": {"key_": "wpex."},
        "output": ["itemid", "key_"],
    }, auth)
    existing_keys = {i["key_"] for i in existing}

    for item in ITEM_DEFS:
        if item["key"] not in existing_keys:
            _zbx_call("item.create", {
                "hostid": hostid,
                "name": item["name"],
                "key_": item["key"],
                "type": 2,
                "value_type": item["value_type"],
                "units": item["units"],
                "delay": 0,
            }, auth)
            logger.debug(f"Created Zabbix item {item['key']} for host {hostid}")


# ── Stats fetch helpers ───────────────────────────────────────────────
def _fetch_relay_stats(container_name: str) -> Optional[dict]:
    """Fetch /stats from a wpex relay container via K8s internal DNS."""
    try:
        r = requests.get(f"http://{container_name}.wpex.svc.cluster.local:8080/stats", timeout=3)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def _extract_metrics(stats: dict) -> dict:
    """Parse wpex stats JSON into flat metrics dict."""
    peers = stats.get("peers", [])
    # peers can be a list (from /stats) or dict (from /api/v1/stats)
    if isinstance(peers, dict):
        peers = list(peers.values())
    
    active_peers = sum(1 for p in peers if isinstance(p, dict) and p.get("status") in (1, "connected"))
    bytes_rx = sum((p.get("bytes_received", 0) or 0) for p in peers if isinstance(p, dict))
    bytes_tx = sum((p.get("bytes_sent", 0) or 0) for p in peers if isinstance(p, dict))
    
    # Use the authoritative cumulative counter from the top-level stats.
    # Per-peer bytes are reset when peers are cleaned up, but total_bytes_transferred is never reset.
    total_bytes_transferred = stats.get("total_bytes_transferred", 0) or 0
    # If per-peer sum is available and larger, prefer it (handles edge cases)
    if (bytes_rx + bytes_tx) > total_bytes_transferred:
        total_bytes_transferred = bytes_rx + bytes_tx
    # Distribute evenly as rx/tx if only total is available
    if total_bytes_transferred > 0 and bytes_rx == 0 and bytes_tx == 0:
        bytes_rx = total_bytes_transferred // 2
        bytes_tx = total_bytes_transferred - bytes_rx

    total_hs = stats.get("total_handshakes", 0)
    success_hs = stats.get("successful_handshakes", 0)
    success_rate = round((success_hs / total_hs * 100), 2) if total_hs > 0 else 0.0
    uptime = stats.get("uptime_seconds", 0)
    active_sessions = stats.get("active_sessions", active_peers)

    return {
        "wpex.bytes_rx":          bytes_rx,
        "wpex.bytes_tx":          bytes_tx,
        "wpex.active_peers":      active_peers,
        "wpex.active_sessions":   active_sessions,
        "wpex.total_peers":       len(peers),
        "wpex.handshake_success": success_rate,
        "wpex.total_handshakes":  total_hs,
        "wpex.uptime_seconds":    uptime,
    }


# ── Main collection job ───────────────────────────────────────────────
def collect_and_push():
    """
    For each wpex relay server in the DB:
      1. Fetch /api/v1/stats
      2. Register host + items in Zabbix (idempotent)
      3. Send metrics via ZabbixSender (trapper protocol, port 10051)
    """
    from database import get_db

    errors = []
    pushed = 0

    # Connect to Zabbix API
    try:
        auth = _zbx_login()
        groupid = _ensure_host_group(auth)
    except Exception as e:
        msg = f"Zabbix API unreachable: {e}"
        logger.error(msg)
        _last_sync.update({"time": datetime.now().isoformat(), "status": "error", "hosts_pushed": 0, "errors": [msg]})
        return

    # Load servers from DB
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT name FROM servers")
        server_names = [row[0] for row in cur.fetchall()]
        conn.close()
    except Exception as e:
        logger.error(f"DB read failed: {e}")
        _last_sync.update({"time": datetime.now().isoformat(), "status": "error", "hosts_pushed": 0, "errors": [str(e)]})
        return

    # Cleanup any Zabbix hosts that no longer correspond to a DB server
    try:
        existing = _zbx_call("host.get", {"groupids": [groupid], "output": ["hostid", "host"]}, auth)
        valid_names = {f"wpex-{n}" for n in server_names}
        for h in existing:
            hn = h.get("host")
            if hn and hn.startswith("wpex-") and hn not in valid_names:
                logger.info(f"Deleting orphaned Zabbix host {hn}")
                _zbx_call("host.delete", [h.get("hostid")], auth)
    except Exception as e:
        logger.warning(f"Failed to cleanup orphaned Zabbix hosts: {e}")

    # Prepare ZabbixSender once (connects to port 10051)
    sender = ZabbixSender(zabbix_server=ZABBIX_HOST, zabbix_port=ZABBIX_SENDER_PORT)

    for name in server_names:
        container_name = f"wpex-{name}"

        # Fetch stats from relay
        stats = _fetch_relay_stats(container_name)
        if stats is None:
            logger.debug(f"No stats from {container_name}, skipping")
            continue

        try:
            # Ensure Zabbix host + items exist
            hostid = _ensure_host(auth, container_name, groupid)
            _ensure_items(auth, hostid)

            # Build and send metrics
            metrics = _extract_metrics(stats)
            zbx_metrics = [
                ZabbixMetric(container_name, key, str(val))
                for key, val in metrics.items()
            ]
            result = sender.send(zbx_metrics)
            logger.info(f"Pushed {len(zbx_metrics)} metrics for {container_name}: {result}")
            pushed += 1

        except Exception as e:
            err = f"{container_name}: {e}"
            logger.error(f"Failed to push metrics for {container_name}: {e}")
            errors.append(err)

    _last_sync.update({
        "time": datetime.now().isoformat(),
        "status": "ok" if not errors else "partial",
        "hosts_pushed": pushed,
        "errors": errors,
    })
    logger.info(f"Zabbix sync done — {pushed}/{len(server_names)} hosts pushed")


# ── Scheduler ─────────────────────────────────────────────────────────
_scheduler = BackgroundScheduler(daemon=True)


def start_scheduler():
    """Start the background polling scheduler."""
    _scheduler.add_job(
        collect_and_push,
        "interval",
        seconds=POLL_INTERVAL,
        id="zabbix_collector",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    _scheduler.start()
    logger.info(f"Zabbix collector started — polling every {POLL_INTERVAL}s → {ZABBIX_API_URL}")


# ── REST endpoints ─────────────────────────────────────────────────────
@router.post("/trigger")
def manual_trigger():
    """Manually trigger a Zabbix sync and return the result."""
    collect_and_push()
    return _last_sync


@router.get("/status")
def sync_status():
    """Return the last sync status."""
    return _last_sync
