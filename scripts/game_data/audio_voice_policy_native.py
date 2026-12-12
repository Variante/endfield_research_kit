"""Recover enum names for typed voice configuration getters on the selected build.

The caller supplies a BodyIndex inside the measured Audio operation with its
entry and exit gates. Getter return types and primitive-backed enum defaults
establish stored labels only. No native execution or scheduling is inferred.
"""
from __future__ import annotations

import struct

from scripts.game_data.il2cpp import protocol
from scripts.game_data.il2cpp.body_claims import BodyIndex


def voice_policy_labels(index: BodyIndex) -> dict:
    """Withhold labels if the selected getters or enum defaults drift."""
    registration = index.image.registration
    md = index.metadata
    labels = {}
    for owner, key in (
        ("SpeakerChannelData", "speakerType"),
        ("ResponsiveDialogTriggerData", "cdType"),
        ("ResponsiveDialogTriggerData", "interruptType"),
        ("ResponsiveDialogTriggerData", "voLimitType"),
        ("ResponsiveDialogTriggerData", "invalidStates"),
        ("VoiceTriggerRuntimeRuleData", "operation"),
    ):
        try:
            typ = index.types["Beyond.Cfg." + owner]
            getter, = (m for m in md.methods_for(typ)
                       if md.string(m.name_index) == "get_" + key and m.parameter_count == 0)
            if not 0 <= getter.return_type < int(registration["typesCount"]):
                raise ValueError("return type outside registration")
            va = index.pe.u64_at_va(int(registration["types"], 16) + 8 * getter.return_type)
            name = protocol.runtime_type_name(index.pe, md, va)
            if not name.startswith("Beyond.GEnums."):
                raise ValueError(f"unexpected return type {name}")
            members = protocol.native_enum_members(md, index.enum_defaults, index.pe, registration, name)
            values = {str(m["id"]): m["name"] for m in members}
            if not values or len(values) != len(members):
                raise ValueError("empty or ambiguous enum")
            labels[key] = {"type": name, "values": values}
        except (KeyError, ValueError, RuntimeError, IndexError, struct.error) as exc:
            return {"status": "unavailable", "reason": f"{owner}.get_{key}: {str(exc)[:180]}"}
    return {"status": "validated", "fields": labels}
