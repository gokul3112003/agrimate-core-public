'use client';

import { useCallback, useEffect, useState } from 'react';
import { SignInNeeded, authFetch, errorText } from '@/lib/api';
import { LISTING_STATUS_LABEL, ListingAction, listingActions, positiveNumber } from '@/lib/session';
import { noAnswerText, noAnswerWriteText } from '@/lib/net';

type MyListing = {
    listing_id: string;
    crop_name: string;
    quantity_kg: number;
    price_per_kg: number;
    listing_status: string;
    created_at: string;
};

const ACTION_LABEL: Record<Exclude<ListingAction, 'edit'>, string> = {
    PENDING_SALE: 'Sale agreed',
    SOLD: 'Mark sold',
    CANCELLED: 'Cancel',
};

const STATUS_STYLE: Record<string, string> = {
    ACTIVE: 'bg-green-100 text-green-800',
    PENDING_SALE: 'bg-amber-100 text-amber-800',
    SOLD: 'bg-gray-200 text-gray-800',
    CANCELLED: 'bg-red-100 text-red-800',
};

/** The signed-in farmer's own listings, with the moves the backend allows. */
export default function MyListings({ version, onChanged }: { version: number; onChanged: () => void }) {
    const [items, setItems] = useState<MyListing[] | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [busyId, setBusyId] = useState<string | null>(null);
    const [editing, setEditing] = useState<string | null>(null);
    const [qty, setQty] = useState('');
    const [price, setPrice] = useState('');

    const load = useCallback(async () => {
        try {
            const res = await authFetch('/api/listings/mine');
            if (!res.ok) { setError(await errorText(res)); return; }
            setItems((await res.json()).listings);
            setError(null);
        } catch (e) {
            setError(e instanceof SignInNeeded ? e.message : noAnswerText(e));
        }
    }, []);

    useEffect(() => {
        // eslint-disable-next-line react-hooks/set-state-in-effect -- async fetch; state updates happen after await
        load();
    }, [load, version]);

    const replace = (l: MyListing) => setItems((cur) => cur?.map((x) => (x.listing_id === l.listing_id ? l : x)) ?? null);

    const move = async (id: string, status: Exclude<ListingAction, 'edit'>) => {
        if (status === 'CANCELLED' && !window.confirm('Cancel this listing? Buyers will no longer see it.')) return;
        setBusyId(id);
        setError(null);
        try {
            const res = await authFetch(`/api/listings/${id}/status`, { method: 'POST', body: JSON.stringify({ status }) });
            if (!res.ok) {
                setError(await errorText(res));
                if (res.status === 409 || res.status === 404) await load();
                return;
            }
            replace((await res.json()).listing);
            onChanged();
        } catch (e) {
            setError(e instanceof SignInNeeded ? e.message : noAnswerWriteText(e, 'reload the page to see the current state.'));
        } finally {
            setBusyId(null);
        }
    };

    const startEdit = (l: MyListing) => {
        setEditing(l.listing_id);
        setQty(String(l.quantity_kg));
        setPrice(String(l.price_per_kg));
        setError(null);
    };

    const saveEdit = async (id: string) => {
        const q = positiveNumber(qty, 1_000_000);
        const p = positiveNumber(price, 100_000);
        if (q === null || p === null) {
            setError('Quantity must be 1 to 1,000,000 kg and price more than ₹0 and at most ₹100,000 per kg.');
            return;
        }
        setBusyId(id);
        try {
            const res = await authFetch(`/api/listings/${id}`, { method: 'PATCH', body: JSON.stringify({ quantity_kg: q, price_per_kg: p }) });
            if (!res.ok) {
                setError(await errorText(res));
                if (res.status === 409 || res.status === 404) { setEditing(null); await load(); }
                return;
            }
            replace((await res.json()).listing);
            setEditing(null);
            onChanged();
        } catch (e) {
            setError(e instanceof SignInNeeded ? e.message : noAnswerWriteText(e, 'reload the page to see the current state.'));
        } finally {
            setBusyId(null);
        }
    };

    const cell = 'px-3 py-2';
    return (
        <section className="mb-10" aria-labelledby="mine-title">
            <h2 id="mine-title" className="text-lg font-semibold text-gray-900 mb-3">Your listings</h2>
            {error && <div role="alert" className="mb-3 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">{error}</div>}
            {items === null ? (
                <p className="text-sm text-gray-500">Loading…</p>
            ) : items.length === 0 ? (
                <p className="text-sm text-gray-500">You have no listings yet. Use “Sell Crop” to add one.</p>
            ) : (
                <div className="overflow-x-auto bg-white shadow rounded-lg border border-gray-200">
                    <table className="min-w-full text-sm">
                        <thead className="bg-gray-50 text-left text-gray-600">
                            <tr><th className={cell}>Crop</th><th className={cell}>Quantity</th><th className={cell}>Price</th><th className={cell}>Status</th><th className={cell}></th></tr>
                        </thead>
                        <tbody>
                            {items.map((l) => {
                                const actions = listingActions(l.listing_status);
                                const busy = busyId === l.listing_id;
                                const isEditing = editing === l.listing_id;
                                return (
                                    <tr key={l.listing_id} className="border-t border-gray-100" data-testid="my-listing">
                                        <td className={`${cell} font-medium text-gray-900`}>{l.crop_name}</td>
                                        <td className={cell}>
                                            {isEditing ? (
                                                <input aria-label="Quantity in kg" type="number" min="1" value={qty} onChange={(e) => setQty(e.target.value)} className="w-24 border border-gray-300 rounded px-2 py-1" />
                                            ) : `${l.quantity_kg} kg`}
                                        </td>
                                        <td className={cell}>
                                            {isEditing ? (
                                                <input aria-label="Price per kg in rupees" type="number" step="0.5" min="0.5" value={price} onChange={(e) => setPrice(e.target.value)} className="w-24 border border-gray-300 rounded px-2 py-1" />
                                            ) : `₹${l.price_per_kg}/kg`}
                                        </td>
                                        <td className={cell}>
                                            <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_STYLE[l.listing_status] ?? ''}`}>
                                                {LISTING_STATUS_LABEL[l.listing_status] ?? l.listing_status}
                                            </span>
                                        </td>
                                        <td className={`${cell} whitespace-nowrap text-right space-x-2`}>
                                            {isEditing ? (
                                                <>
                                                    <button disabled={busy} onClick={() => saveEdit(l.listing_id)} className="text-green-700 font-medium hover:underline disabled:text-gray-400">Save</button>
                                                    <button disabled={busy} onClick={() => setEditing(null)} className="text-gray-600 hover:underline">Discard</button>
                                                </>
                                            ) : actions.map((a) => a === 'edit' ? (
                                                <button key={a} disabled={busy} onClick={() => startEdit(l)} className="text-gray-700 hover:underline disabled:text-gray-400">Edit</button>
                                            ) : (
                                                <button key={a} disabled={busy} onClick={() => move(l.listing_id, a)}
                                                    className={`${a === 'CANCELLED' ? 'text-red-700' : 'text-green-700'} font-medium hover:underline disabled:text-gray-400`}>
                                                    {ACTION_LABEL[a]}
                                                </button>
                                            ))}
                                        </td>
                                    </tr>
                                );
                            })}
                        </tbody>
                    </table>
                </div>
            )}
        </section>
    );
}
