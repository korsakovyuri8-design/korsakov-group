"""Removing one booking from a trip at the traveller's own request.

The journey model never drops evidence by itself: a document that turns out wrong is
corrected by a later document. This is the one deliberate exception, and it is a
deletion in the full sense, not a hidden flag: the item, every observation made for
it, the issues raised about it and each source record that described nothing else
are erased, as when a whole trip is deleted. What other items say is untouched.

Consequences worth knowing:
- Every record of the item goes, later change and cancellation notices included.
  Importing the original confirmation again therefore brings the booking back as
  first confirmed; the later notices must be imported again as well.
- Stated plans and guest statements are not removed here: other state is derived
  from them and they have their own editing routes.
- A booking Atlas itself placed with a provider (it carries a transaction) is not
  removable: erasing it would hide a real order.
"""
from __future__ import annotations

import json

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import TripIssue, TripItem, TripObservation, TripSourceRecord
from app.journey.reconcile import reconcile

NOT_REMOVABLE_KINDS = frozenset({"plan", "statement"})


class NotRemovable(Exception):
    """The item exists but must not be erased this way."""


def remove_item(session: Session, trip_id: str, identity: str) -> bool:
    """Erase one item of the trip. False when the trip has no such item. The caller commits."""
    item = session.scalar(select(TripItem).where(TripItem.trip_id == trip_id, TripItem.identity == identity))
    if item is None:
        return False
    if item.kind in NOT_REMOVABLE_KINDS or (item.details or {}).get("transport_transaction"):
        raise NotRemovable(item.kind)
    records = set(session.scalars(select(TripObservation.record_id).where(TripObservation.item_id == item.id)))
    session.execute(delete(TripObservation).where(TripObservation.item_id == item.id))
    mention = json.dumps(identity, ensure_ascii=False)
    for issue in list(session.scalars(select(TripIssue).where(TripIssue.trip_id == trip_id))):
        if issue.item_id == item.id or mention in json.dumps(issue.detail or {}, ensure_ascii=False):
            session.delete(issue)
    session.flush()
    for record_id in records:
        still_used = session.scalar(select(TripObservation.id).where(TripObservation.record_id == record_id).limit(1))
        if still_used is None:
            session.execute(delete(TripSourceRecord).where(TripSourceRecord.id == record_id,
                                                           TripSourceRecord.trip_id == trip_id))
    session.delete(item)
    session.flush()
    reconcile(session, trip_id)   # statements compared against this booking are compared afresh
    return True
