"""Which PO each person posts their GR on, and what needs a new PO."""

from __future__ import annotations

from collections.abc import Collection

from ap.model import PurchaseOrder, Share

from .util import CENT


def where_to_post(
    shares: list[Share], pos: list[PurchaseOrder], given: Collection[str] = ()
) -> None:
    """Sets every GR to post against the room on its POs, and fills ``post_on``, ``in_approval``
    and ``needs_new``. ``shares``: in turn, the ones who go first in front. The room is used up
    across all of them. ``given``: the POs a line was given to, which others may be on too, so a
    person's own POs go first. That a PO or PR is not in the PO list says nothing about its room."""
    known = {p.number: p for p in pos}
    room = {n: max(p.room, 0) for n, p in known.items()}
    group_room: dict[tuple[str, str], float] = {}
    for s in shares:
        group, need = (s.key.split("|")[1], s.group), s.to_post
        group_room.setdefault(group, s.room)
        mine = sorted((po for po in s.pos if po in known), key=lambda po: po in given)
        s.post_on, s.in_approval, s.needs_new = {}, {}, 0.0
        for po in mine:
            if known[po].usable:
                take = round(min(need, room[po], group_room[group]), 2)
                if take > CENT:
                    s.post_on[po], need = take, round(need - take, 2)
                    room[po] = round(room[po] - take, 2)
                    group_room[group] = round(group_room[group] - take, 2)
        for po in mine:
            if not known[po].usable and known[po].lane == "approval":
                take = round(min(need, room[po]), 2)
                if take > CENT:
                    s.in_approval[po], need = take, round(need - take, 2)
                    room[po] = round(room[po] - take, 2)
        if need > CENT and len(mine) == len(s.pos):
            s.needs_new = need
