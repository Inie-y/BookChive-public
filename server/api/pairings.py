"""Pairing names learned from tags (core/pairing_learn.py): GET /api/pairings, POST /api/pairings/<key> {decision}.

The owner confirms the ones too few authors use to be accepted by themselves, or drops a wrong one for good.
"""
from flask import Blueprint, jsonify, request
from flask.typing import ResponseReturnValue

from api.auth import _require_admin_for_remote_mutation
from core import library_index, pairing_learn

bp = Blueprint("pairings", __name__)


def _payload() -> dict:
    state = pairing_learn.load_state()
    return {"candidates": [{**c, "status": pairing_learn.status_of(c, state["decisions"])} for c in state["candidates"]]}


@bp.route("/api/pairings")
def pairings_list() -> ResponseReturnValue:
    pairing_learn.refresh(library_index.load_library_index())
    return jsonify(_payload())


@bp.route("/api/pairings/<key>", methods=["POST"])
def pairings_decide(key: str) -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    decision = str((request.get_json(silent=True) or {}).get("decision") or "")
    try:
        pairing_learn.decide(key, decision)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except KeyError:
        return jsonify({"error": "unknown pairing"}), 404
    changed = library_index.fill_tag_pairings()
    from api.books import _invalidate_library_cache
    _invalidate_library_cache()
    return jsonify({**_payload(), "changed": changed})
