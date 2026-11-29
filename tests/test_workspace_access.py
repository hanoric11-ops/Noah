"""v0.33.2: workspace queue + outbox + access-tiers + build_log (адаптация Sutando).

Проверяет 7 внедрённых пунктов:
- §2 workspace queue-протокол (tasks/results).
- §3 3-уровневая access-gating.
- §5 build_log.md трекер саморазвития.
- §7 outbox-доставка (CONFIRMED/NOT_DELIVERED/OUTCOME_UNKNOWN).
"""
from noah.workspace import (
    CONFIRMED, NOT_DELIVERED, OUTCOME_UNKNOWN,
    claim_outbox, claim_task, complete_task, list_results,
    mark_delivered, pending_outbox, write_task, ws_root,
)
from noah.access_tiers import (
    OWNER, UNVERIFIED, VERIFIED,
    can, register_owner, resolve_tier, verify_contact,
)
from noah.build_log import BuildLog


def test_workspace_task_flow(tmp_path):
    """§2: queue-протокол задач — write → claim → complete."""
    root = tmp_path / "ws"
    env = write_task(root, channel="telegram", tier="owner", payload="тест")
    assert env["status"] == "pending"
    claimed = claim_task(root)
    assert claimed is not None
    assert claimed["status"] == "claimed"
    res = complete_task(claimed, root=root, result="ответ")
    assert res["task_id"] == env["id"]
    assert res["delivery"] == "pending"
    assert any(r["id"] == res["id"] for r in list_results(root))


def test_outbox_delivery(tmp_path):
    """§7: outbox-доставка — claim → CONFIRMED."""
    root = tmp_path / "ws"
    env = write_task(root, tier="owner", payload="x")
    claimed = claim_task(root)
    res = complete_task(claimed, root=root, result="r")
    out = claim_outbox(root)
    assert out is not None
    md = mark_delivered(out, root=root, outcome=CONFIRMED)
    assert md["delivery"] == CONFIRMED
    assert len(pending_outbox(root)) == 0


def test_outbox_outcome_unknown_retries(tmp_path):
    """§7: OUTCOME_UNKNOWN — результат идёт в ретраи."""
    root = tmp_path / "ws"
    env = write_task(root, tier="owner", payload="x")
    claimed = claim_task(root)
    complete_task(claimed, root=root, result="r")
    out = claim_outbox(root)
    mark_delivered(out, root=root, outcome=OUTCOME_UNKNOWN)
    assert any(p["delivery"] == OUTCOME_UNKNOWN
               for p in pending_outbox(root))


def test_access_tiers_default_deny(tmp_path):
    """§3: default-deny — неизвестный = unverified, owner = full."""
    register_owner("owner-1", data_dir=tmp_path)
    verify_contact("friend-1", data_dir=tmp_path)
    assert resolve_tier("owner-1", data_dir=tmp_path) == OWNER
    assert resolve_tier("friend-1", data_dir=tmp_path) == VERIFIED
    assert resolve_tier("stranger", data_dir=tmp_path) == UNVERIFIED
    # capabilities
    assert can(OWNER, "can_selfdev") is True
    assert can(UNVERIFIED, "can_selfdev") is False
    assert can(VERIFIED, "can_manage_whitelist") is False


def test_build_log_cycle(tmp_path):
    """§5: build_log — next → start → done."""
    bl = BuildLog(tmp_path)
    bl.next("подготовить версию")
    assert bl.next_item() == "подготовить версию"
    bl.start("подготовить версию")
    snap = bl.snapshot()
    assert len(snap["in_flight"]) == 1
    bl.done("подготовить версию", "готово")
    snap2 = bl.snapshot()
    assert len(snap2["done"]) == 1
    assert len(snap2["next"]) == 0
    assert len(snap2["in_flight"]) == 0
