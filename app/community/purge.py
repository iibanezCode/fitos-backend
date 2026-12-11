from sqlalchemy import delete, update

from app.community import reports
from app.models import CommunityBlock, CommunityProfile, CommunityReport, FriendRequest, Friendship, Notification


def purge_member_community(db, member_id):
    """Delete the community data of a member and anonymize their reports; the caller commits.

    Propose 15 MUST call this when it builds account deletion. Audit events hold only pseudonyms
    and stay. Reports keep id, reason, state, created_at and operator_emailed.
    """
    reports.sweep(db)
    db.execute(delete(Notification).where((Notification.member_id == member_id) | (Notification.actor_id == member_id)))
    db.execute(update(CommunityReport).where(
        (CommunityReport.reporter_id == member_id) | (CommunityReport.reported_id == member_id)
    ).values(reporter_id=None, reported_id=None, reported_handle=None, snapshot=None, note=None))
    db.execute(delete(CommunityBlock).where((CommunityBlock.blocker_id == member_id) | (CommunityBlock.blocked_id == member_id)))
    db.execute(delete(FriendRequest).where((FriendRequest.sender_id == member_id) | (FriendRequest.recipient_id == member_id)))
    db.execute(delete(Friendship).where((Friendship.member_low_id == member_id) | (Friendship.member_high_id == member_id)))
    db.execute(delete(CommunityProfile).where(CommunityProfile.member_id == member_id))
    db.flush()
