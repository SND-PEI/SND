"""Subscriber documents for MongoDB, in the format open5gs-dbctl (v2.8.0) writes.

Written as MongoDB Extended JSON so mongoimport keeps the number types.
Every session uses the values dbctl's `add` writes (noticed some descrepancies between styles), 
extra DNNs included.
"""

import json

from worker.config_generator.derive import by_slice


def _int(n: int) -> dict:
    return {"$numberInt": str(n)}


def _ambr(downlink_mbps: int | None = None, uplink_mbps: int | None = None) -> dict:
    """Speed limits, written in bit/s (unit 0); None = 1 Gbps."""
    return {
        "downlink": {"value": _int((downlink_mbps or 1000) * 1_000_000), "unit": _int(0)},
        "uplink": {"value": _int((uplink_mbps or 1000) * 1_000_000), "unit": _int(0)},
    }


def _session(dnn, ue) -> dict:
    session = {
        "name": dnn.name,
        "type": _int(3),  # IPv4v6
        "qos": {
            "index": _int(9),
            "arp": {
                "priority_level": _int(8),
                "pre_emption_capability": _int(1),
                "pre_emption_vulnerability": _int(2),
            },
        },
        "ambr": _ambr(ue.downlink_mbps, ue.uplink_mbps),
        "pcc_rule": [],
    }
    if dnn.name in ue.fixed_ips:
        session["ue"] = {"ipv4": ue.fixed_ips[dnn.name]}
    # Without this the UPF drops the packets of the devices behind the UE.
    behind = [n.subnet for n in dnn.networks_behind if n.imsi == ue.imsi]
    if behind:
        session["ipv4_framed_routes"] = behind
    return session


def subscriber(ue) -> dict:
    slices = []
    for (sst, sd), dnns in by_slice(ue.dnns).items():
        slice_ = {"sst": _int(sst), "default_indicator": True}
        if sd:
            slice_["sd"] = sd
        slice_["session"] = [_session(d, ue) for d in dnns]
        slices.append(slice_)

    # imeisv and security.sqn are left out: the core fills them on first registration.
    return {
        "schema_version": _int(1),
        "imsi": ue.imsi,
        "msisdn": [],
        "imeisv": [],
        "mme_host": [],
        "mm_realm": [],
        "purge_flag": [],
        "slice": slices,
        "security": {"k": ue.key, "op": None, "opc": ue.opc, "amf": "8000"},
        "ambr": _ambr(),  # of the whole UE: no limit here, UERANSIM doesn't apply it right
        "access_restriction_data": _int(32),
        "network_access_mode": _int(0),
        "subscriber_status": _int(0),
        "operator_determined_barring": _int(0),
        "subscribed_rau_tau_timer": _int(12),
        "__v": _int(0),
    }


def subscribers_json(ues) -> str:
    """All subscribers as one JSON array (mongoimport --jsonArray)."""
    return json.dumps([subscriber(ue) for ue in ues], indent=2) + "\n"
