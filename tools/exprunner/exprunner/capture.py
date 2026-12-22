"""Associate PhotonVision camera names with the capture devices reported by a Pi."""
from __future__ import annotations

from . import settings as S
from .pv import PvError, find_modes, mode_matches


def resolve_devices(session, pi, cameras):
    """Use explicit device names or an unambiguous match to the active PhotonVision format.

    A video mode index belongs to one camera's format list. It is not a Linux device number.
    Cache format lists, never the active index or the device chosen from it.
    """
    nodes = session.link.video_modes(pi)
    explicit = session.plan.video_nodes
    if len(cameras) == 1 and not explicit.keys() & cameras.keys() and "video_node" in next(iter(cameras.values())):
        return
    pending = {rb["_unique_name"] for cam, rb in cameras.items()
               if cam not in explicit and rb.get("_unique_name") and "video_mode_index" in rb}
    if any((pi, uid) not in session.formats for uid in pending):
        for host in session.pi_hosts.get(pi) or [pi + ".local"]:
            try:
                with session.pv(host) as pv:
                    pv.drain()
                    for uid in pending:
                        session.formats[pi, uid] = find_modes(pv.messages, uid)
                break
            except PvError as exc:
                session.out(f"  {pi}: cannot read camera formats at {host}: {exc}")

    assignments = {}
    for cam, rb in cameras.items():
        rb.pop("video_node", None)
        rb.pop(S.MODE_KEY, None)
        if cam in explicit:
            assignments[cam] = explicit[cam]
        else:
            formats = session.formats.get((pi, rb.get("_unique_name")), {})
            mode = formats.get(rb.get("video_mode_index"))
            matches = [node for node, actual in nodes.items() if mode and mode_matches(mode, actual)]
            if len(matches) == 1:
                assignments[cam] = matches[0]
    for cam, rb in cameras.items():
        node = assignments.get(cam)
        if node in nodes and list(assignments.values()).count(node) == 1:
            rb.update(video_node=node, camera_mode=nodes[node])
        else:
            rb["_device_error"] = (f"cannot identify {pi}/{cam} capture device. "
                                   f"Reported modes: {nodes}. Verify and set video_nodes in the plan.")


def problem(rb, require_calibration, mode=None):
    if not rb.get("_unique_name"):
        return "missing camera publisher"
    if rb.get("_settings_ok") is False:
        return "publisher couldn't read PhotonVision settings (PvSettingsOk is false)"
    if rb.get("_device_error"):
        return rb["_device_error"]
    if require_calibration:
        try:
            width, height, _, _ = S.parse_mode(mode or rb.get(S.MODE_KEY))
        except S.SettingsError:
            return "cannot verify calibration without a capture mode"
        size = f"{width}x{height}"
        if size not in rb.get("calibrated_resolutions", []):
            return f"no reported PhotonVision calibration for {size}"
    return None
