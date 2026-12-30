/**
 * Listing lifecycle (ADR-0010):
 *
 *   ACTIVE -> PENDING_SALE -> SOLD
 *   ACTIVE | PENDING_SALE -> CANCELLED
 *
 * The same table drives the SQL guard (`WHERE status = ANY($allowed)`), so two
 * concurrent requests can't both move a listing: the second finds it already moved.
 */
export const LISTING_STATUSES = ['ACTIVE', 'PENDING_SALE', 'SOLD', 'CANCELLED'] as const;
export type ListingStatus = typeof LISTING_STATUSES[number];

const FROM: Record<ListingStatus, ListingStatus[]> = {
    ACTIVE: [],
    PENDING_SALE: ['ACTIVE'],
    SOLD: ['PENDING_SALE'],
    CANCELLED: ['ACTIVE', 'PENDING_SALE'],
};

/** States a listing may be in for a move to `to`. Empty means `to` is never a target. */
export function allowedFrom(to: ListingStatus): ListingStatus[] {
    return FROM[to];
}

export function canMove(from: ListingStatus, to: ListingStatus): boolean {
    return FROM[to].includes(from);
}

/** Only ACTIVE listings can have quantity or price edited. */
export const EDITABLE: ListingStatus[] = ['ACTIVE'];
