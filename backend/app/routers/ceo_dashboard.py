"""FastAPI router for CPASS L5 CEO Executive Pipeline Dashboard.

Strictly read-only, L5_CEO-only analytics endpoints providing:
- Organisation-wide pipeline KPIs (distinct candidates)
- State-wise pipeline breakdown with organisation-wide total row
- Project-wise (sanction_order_number) pipeline breakdown for a selected state
"""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import threading
import time
from typing import Any
from unittest.mock import NonCallableMock

from fastapi import APIRouter, Depends, Query

from ..auth import CurrentUser, require_roles, resolve_state
from ..db import retry_read_query, supabase
from .audits import extract_review_stages
from .dashboard import REJECTED_STATUSES, _fetch_all_pages, is_candidate_submitted

router = APIRouter(prefix="/dashboard/ceo", tags=["ceo-dashboard"])

RETURNED_STATUSES = {
    "RETURNED_TO_L1",
    "RETURNED_TO_L2",
    "RETURNED_TO_L3",
    "RETURNED_TO_L4",
}


def _empty_metrics() -> dict[str, int]:
    return {
        "total_candidates": 0,
        "not_yet_uploaded": 0,
        "uploaded": 0,
        "ch_recommended": 0,
        "cops_verified": 0,
        "bl_approved": 0,
        "returned": 0,
        "pending": 0,
    }


def _empty_stage_metrics() -> dict[str, int]:
    return {
        "l2_received": 0,
        "l2_cleared": 0,
        "l2_pending": 0,
        "l2_returned": 0,
        "l3_received": 0,
        "l3_cleared": 0,
        "l3_pending": 0,
        "l3_returned": 0,
        "l4_received": 0,
        "l4_cleared": 0,
        "l4_pending": 0,
        "l4_returned": 0,
    }


def _classify_candidate_audit(audit: dict[str, Any] | None) -> dict[str, bool]:
    """Classify a single distinct candidate's audit into the 8 CEO pipeline metrics and L1-L4 stage metrics.

    Rules:
    - not_yet_uploaded = not uploaded (total_candidates - uploaded)
    - returned = currently_returned or currently_rejected (dashboard-level combination;
      historical rejections/returns that were resubmitted are excluded)
    - bl_approved = current final completed state (BL Approved, not returned/rejected)
    - pending = uploaded and not bl_approved and not returned (uploaded - bl_approved - returned)
    - Stage counts (uploaded, ch_recommended, cops_verified, bl_approved) are cumulative.
    - total_candidates == not_yet_uploaded + bl_approved + returned + pending.
    """
    if not audit:
        return {
            "not_yet_uploaded": True,
            "uploaded": False,
            "ch_recommended": False,
            "cops_verified": False,
            "bl_approved": False,
            "returned": False,
            "pending": False,
            **_empty_stage_metrics(),
        }

    uploaded = is_candidate_submitted(audit)
    if not uploaded:
        return {
            "not_yet_uploaded": True,
            "uploaded": False,
            "ch_recommended": False,
            "cops_verified": False,
            "bl_approved": False,
            "returned": False,
            "pending": False,
            **_empty_stage_metrics(),
        }

    stages = extract_review_stages(audit)
    cpass_st = (audit.get("cpass_status") or "").upper()
    audit_st = (audit.get("audit_status") or "").upper()
    signoff = audit.get("signoff_details") or {}
    active_ret = signoff.get("active_return") or {}

    ch_st = stages.get("ch_status") or "Pending"
    cops_st = stages.get("cops_status") or "Pending"
    bl_st = stages.get("bl_status") or "Pending"
    ceo_st = stages.get("ceo_status") or "Pending"

    currently_rejected = (
        cpass_st in REJECTED_STATUSES
        or audit_st in REJECTED_STATUSES
        or ch_st == "Rejected"
        or cops_st == "Rejected"
        or bl_st == "Rejected"
        or ceo_st == "Rejected"
    )

    currently_returned = (
        cpass_st in RETURNED_STATUSES
        or audit_st == "RETURNED_TO_L1"
        or ch_st in ("Returned to L1", "Returned")
        or bool(active_ret)
    )

    returned = currently_returned or currently_rejected

    bl_approved = (not returned) and (
        bl_st == "Approved"
        or ceo_st == "Approved"
        or cpass_st in ("BL_APPROVED", "APPROVED")
    )

    cops_verified = (
        cops_st == "Verified"
        or bl_approved
        or cpass_st in ("VERIFIED", "BL_APPROVED", "APPROVED")
    )

    ch_recommended = (
        ch_st == "Recommended"
        or cops_verified
        or cpass_st in ("L2_APPROVED", "VERIFIED", "BL_APPROVED", "APPROVED")
    )

    pending = (not bl_approved) and (not returned)

    # Attribute current return/rejection to the originating review stage (L2 CH, L3 COPS, L4 BL)
    ret_stage = str(active_ret.get("stage") or "").upper()
    ret_by_stage = str(active_ret.get("returned_by_stage") or "").upper()
    ret_dest = str(active_ret.get("destination") or "").upper()
    rejected_stage = str(signoff.get("rejected_stage") or "").lower()

    l2_rejected = currently_rejected and (
        ch_st == "Rejected" or rejected_stage == "ch" or cpass_st == "L2_REJECTED"
    )
    l3_rejected = currently_rejected and (
        cops_st == "Rejected" or rejected_stage == "cops" or cpass_st == "L3_REJECTED"
    )
    l4_rejected = currently_rejected and (
        bl_st == "Rejected" or rejected_stage == "bl" or cpass_st == "L4_REJECTED"
    )

    l3_returned_only = (
        ret_stage == "COPS"
        or ret_by_stage == "L3"
        or (not active_ret and cpass_st == "RETURNED_TO_L2")
    )
    l4_returned_only = (
        ret_stage == "BL"
        or ret_by_stage == "L4"
        or (not active_ret and cpass_st == "RETURNED_TO_L3")
    )
    l5_returned_only = ret_stage == "CEO" or ret_by_stage == "L5"
    l2_returned_only = (
        ret_stage == "CH"
        or ret_by_stage == "L2"
        or (
            currently_returned
            and not l3_returned_only
            and not l4_returned_only
            and not l5_returned_only
        )
    )

    l2_returned = l2_returned_only or l2_rejected
    l3_returned = l3_returned_only or l3_rejected
    l4_returned = l4_returned_only or l4_rejected

    returned_to_l1 = (
        cpass_st == "RETURNED_TO_L1"
        or audit_st == "RETURNED_TO_L1"
        or ch_st in ("Returned to L1", "Returned")
        or ret_dest == "L1"
    )

    l2_received = True
    l2_pending = (
        (not ch_recommended)
        and (not currently_rejected)
        and (not returned_to_l1)
        and (not l2_returned_only)
    )
    l2_cleared = ch_recommended or ((l3_returned or l4_returned) and not l2_pending)

    l3_received = ch_recommended or l3_returned or l4_returned
    l3_pending = (
        ch_recommended
        and (not cops_verified)
        and (not currently_rejected)
        and (not returned_to_l1)
        and (ret_dest != "L2")
        and (not l3_returned_only)
    )
    l3_cleared = cops_verified or (l4_returned and not l3_pending)

    l4_received = cops_verified or l4_returned
    l4_cleared = bl_approved
    l4_pending = (
        cops_verified
        and (not bl_approved)
        and (not currently_rejected)
        and (not returned_to_l1)
        and (ret_dest not in ("L2", "L3"))
        and (not l4_returned_only)
    )

    return {
        "not_yet_uploaded": False,
        "uploaded": True,
        "ch_recommended": ch_recommended,
        "cops_verified": cops_verified,
        "bl_approved": bl_approved,
        "returned": returned,
        "pending": pending,
        "l2_received": int(l2_received),
        "l2_cleared": int(l2_cleared),
        "l2_pending": int(l2_pending),
        "l2_returned": int(l2_returned),
        "l3_received": int(l3_received),
        "l3_cleared": int(l3_cleared),
        "l3_pending": int(l3_pending),
        "l3_returned": int(l3_returned),
        "l4_received": int(l4_received),
        "l4_cleared": int(l4_cleared),
        "l4_pending": int(l4_pending),
        "l4_returned": int(l4_returned),
    }


def _accumulate(bucket: dict[str, int], flags: dict[str, bool]) -> None:
    bucket["total_candidates"] += 1
    if flags["not_yet_uploaded"]:
        bucket["not_yet_uploaded"] += 1
    if flags["uploaded"]:
        bucket["uploaded"] += 1
    if flags["ch_recommended"]:
        bucket["ch_recommended"] += 1
    if flags["cops_verified"]:
        bucket["cops_verified"] += 1
    if flags["bl_approved"]:
        bucket["bl_approved"] += 1
    if flags["returned"]:
        bucket["returned"] += 1
    if flags["pending"]:
        bucket["pending"] += 1


def _sum_buckets(rows: list[dict[str, Any]]) -> dict[str, int]:
    total = _empty_metrics()
    for r in rows:
        for k in total:
            total[k] += int(r.get(k, 0))
    return total


_PIPELINE_CACHE_TTL_SECONDS = 20.0
_PIPELINE_CACHE_LOCK = threading.Lock()
_PIPELINE_CACHE: dict[str, Any] = {
    "expires_at": 0.0,
    "records": None,
    "available_states": None,
}


def _load_classified_records() -> tuple[list[tuple[str, str, dict[str, bool]]], list[str]]:
    """Fetch and classify distinct candidates + latest audits, with short-TTL caching for live DB."""
    is_mocked = isinstance(supabase, NonCallableMock)
    now = time.monotonic()

    if not is_mocked:
        with _PIPELINE_CACHE_LOCK:
            if _PIPELINE_CACHE["records"] is not None and now < _PIPELINE_CACHE["expires_at"]:
                return _PIPELINE_CACHE["records"], _PIPELINE_CACHE["available_states"]

    def _fetch_cands():
        return retry_read_query(
            lambda: _fetch_all_pages(
                lambda: supabase.table("ddugky_candidates")
                .select("candidate_id,state_name,sanction_order_number")
                .order("candidate_id", desc=False)
            )
        )

    def _fetch_audits():
        return retry_read_query(
            lambda: _fetch_all_pages(
                lambda: supabase.table("placement_audits")
                .select("id,candidate_id,cpass_status,audit_status,signoff_details,finalized_at,updated_at")
                .order("candidate_id", desc=False)
                .order("id", desc=False)
            )
        )

    if is_mocked:
        cand_rows = _fetch_cands()
        aud_rows = _fetch_audits()
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_cands = pool.submit(_fetch_cands)
            f_audits = pool.submit(_fetch_audits)
            cand_rows = f_cands.result()
            aud_rows = f_audits.result()

    # Deduplicate audits per candidate_id, keeping most recently updated record
    audit_map: dict[int, dict[str, Any]] = {}
    for aud in aud_rows:
        cid = aud.get("candidate_id")
        if cid is None:
            continue
        prev = audit_map.get(cid)
        if prev is None or str(aud.get("updated_at") or "") >= str(prev.get("updated_at") or ""):
            audit_map[cid] = aud

    seen_cids: set[int] = set()
    all_states_set: set[str] = set()
    records: list[tuple[str, str, dict[str, bool]]] = []

    for row in cand_rows:
        cid = row.get("candidate_id")
        if cid is None or cid in seen_cids:
            continue
        seen_cids.add(cid)

        raw_state = (row.get("state_name") or "").strip()
        cand_state = resolve_state(raw_state) or (raw_state.upper() if raw_state else "UNSPECIFIED")
        cand_project = (row.get("sanction_order_number") or "").strip() or "Unassigned"

        all_states_set.add(cand_state)
        flags = _classify_candidate_audit(audit_map.get(cid))
        records.append((cand_state, cand_project, flags))

    sorted_states = sorted(all_states_set)

    if not is_mocked:
        with _PIPELINE_CACHE_LOCK:
            _PIPELINE_CACHE["records"] = records
            _PIPELINE_CACHE["available_states"] = sorted_states
            _PIPELINE_CACHE["expires_at"] = time.monotonic() + _PIPELINE_CACHE_TTL_SECONDS

    return records, sorted_states


@router.get("/pipeline")
def get_ceo_pipeline(
    state: str | None = Query(None, description="Optional state filter"),
    project: str | None = Query(None, description="Optional sanction_order_number project filter"),
    user: CurrentUser = Depends(require_roles("L5_CEO")),
):
    """Return read-only organisation-wide, state-wise, and project-wise pipeline metrics for L5_CEO only."""
    records, sorted_states = _load_classified_records()

    selected_state = None
    if state and state.strip() and state.strip().upper() not in ("ALL", "ALL STATES"):
        selected_state = resolve_state(state.strip()) or state.strip().upper()

    selected_project = None
    if project and project.strip() and project.strip().upper() not in ("ALL", "ALL PROJECTS"):
        selected_project = project.strip()

    projects_for_state_set: set[str] = set()
    overall_bucket = _empty_metrics()
    stage_bucket = _empty_stage_metrics()
    state_buckets: dict[str, dict[str, int]] = defaultdict(_empty_metrics)
    project_buckets: dict[str, dict[str, int]] = defaultdict(_empty_metrics)

    for cand_state, cand_project, flags in records:
        if selected_state is None or cand_state == selected_state:
            projects_for_state_set.add(cand_project)

        # State-wise table: includes all states (filtered by project if a project is chosen)
        if selected_project is None or cand_project == selected_project:
            _accumulate(state_buckets[cand_state], flags)

        # Overall KPIs & stage summary: filtered by both selected_state and selected_project
        matches_state = selected_state is None or cand_state == selected_state
        matches_project = selected_project is None or cand_project == selected_project
        if matches_state and matches_project:
            _accumulate(overall_bucket, flags)
            for sk in stage_bucket:
                stage_bucket[sk] += int(flags.get(sk, 0))

        # Project-wise table: populated when a state is selected
        if selected_state is not None and cand_state == selected_state:
            if selected_project is None or cand_project == selected_project:
                _accumulate(project_buckets[cand_project], flags)

    state_wise = [
        {"state": st, **state_buckets[st]}
        for st in sorted(state_buckets.keys())
    ]
    state_wise_total = _sum_buckets(state_wise)

    project_wise = [
        {"project": proj, **project_buckets[proj]}
        for proj in sorted(project_buckets.keys())
    ] if selected_state is not None else []
    project_wise_total = _sum_buckets(project_wise) if selected_state is not None else _empty_metrics()

    stage_summary = [
        {
            "particulars": "Placement Executive",
            "total_received": overall_bucket["total_candidates"],
            "uploaded_cleared": overall_bucket["uploaded"],
            "pending": overall_bucket["not_yet_uploaded"],
            "returned": None,
        },
        {
            "particulars": "Centre Head",
            "total_received": stage_bucket["l2_received"],
            "uploaded_cleared": stage_bucket["l2_cleared"],
            "pending": stage_bucket["l2_pending"],
            "returned": stage_bucket["l2_returned"],
        },
        {
            "particulars": "COPS",
            "total_received": stage_bucket["l3_received"],
            "uploaded_cleared": stage_bucket["l3_cleared"],
            "pending": stage_bucket["l3_pending"],
            "returned": stage_bucket["l3_returned"],
        },
        {
            "particulars": "Business Leader",
            "total_received": stage_bucket["l4_received"],
            "uploaded_cleared": stage_bucket["l4_cleared"],
            "pending": stage_bucket["l4_pending"],
            "returned": stage_bucket["l4_returned"],
        },
    ]

    return {
        "filters": {
            "state": selected_state,
            "project": selected_project,
        },
        "available_states": sorted_states,
        "available_projects": sorted(projects_for_state_set),
        "overall": overall_bucket,
        "state_wise": state_wise,
        "state_wise_total": state_wise_total,
        "project_wise": project_wise,
        "project_wise_total": project_wise_total,
        "stage_summary": stage_summary,
    }
