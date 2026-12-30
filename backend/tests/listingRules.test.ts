import { allowedFrom, canMove, EDITABLE, LISTING_STATUSES, ListingStatus } from '../src/listingRules';

// Every (from, to) pair, written out: the lifecycle is the contract, so the test lists it in full.
const ALLOWED: [ListingStatus, ListingStatus][] = [
    ['ACTIVE', 'PENDING_SALE'],
    ['PENDING_SALE', 'SOLD'],
    ['ACTIVE', 'CANCELLED'],
    ['PENDING_SALE', 'CANCELLED'],
];

describe('listing lifecycle', () => {
    for (const from of LISTING_STATUSES) {
        for (const to of LISTING_STATUSES) {
            const ok = ALLOWED.some(([f, t]) => f === from && t === to);
            it(`${from} -> ${to} is ${ok ? 'allowed' : 'refused'}`, () => {
                expect(canMove(from, to)).toBe(ok);
            });
        }
    }

    it('never moves back to ACTIVE', () => {
        expect(allowedFrom('ACTIVE')).toEqual([]);
    });

    it('treats SOLD and CANCELLED as final', () => {
        for (const to of LISTING_STATUSES) {
            expect(canMove('SOLD', to)).toBe(false);
            expect(canMove('CANCELLED', to)).toBe(false);
        }
    });

    it('lets only ACTIVE listings be edited', () => {
        expect(EDITABLE).toEqual(['ACTIVE']);
    });
});
