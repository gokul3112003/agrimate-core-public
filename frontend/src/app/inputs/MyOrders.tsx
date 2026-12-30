'use client';

import { useCallback, useEffect, useState } from 'react';
import { SignInNeeded, authFetch, errorText } from '@/lib/api';
import { orderCancellable } from '@/lib/session';
import { noAnswerText, noAnswerWriteText } from '@/lib/net';

type Order = {
    id: string;
    item_name: string;
    quantity: number;
    unit: string;
    total_cost: number;
    status: string;
    created_at: string;
};

/** The signed-in farmer's draft order requests. Nothing is sent to a supplier. */
export default function MyOrders({ version }: { version: number }) {
    const [orders, setOrders] = useState<Order[] | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [busyId, setBusyId] = useState<string | null>(null);

    const load = useCallback(async () => {
        try {
            const res = await authFetch('/api/inputs/orders/mine');
            if (!res.ok) { setError(await errorText(res)); return; }
            setOrders((await res.json()).orders);
            setError(null);
        } catch (e) {
            setError(e instanceof SignInNeeded ? e.message : noAnswerText(e));
        }
    }, []);

    useEffect(() => {
        // eslint-disable-next-line react-hooks/set-state-in-effect -- async fetch; state updates happen after await
        load();
    }, [load, version]);

    const cancel = async (id: string) => {
        setBusyId(id);
        setError(null);
        try {
            const res = await authFetch(`/api/inputs/orders/${id}/cancel`, { method: 'POST' });
            if (!res.ok) {
                setError(await errorText(res));
                await load();
                return;
            }
            const { order } = await res.json();
            setOrders((cur) => cur?.map((o) => (o.id === order.id ? order : o)) ?? null);
        } catch (e) {
            setError(e instanceof SignInNeeded ? e.message : noAnswerWriteText(e, 'reload the page to see the current state.'));
        } finally {
            setBusyId(null);
        }
    };

    const cell = 'px-3 py-2';
    return (
        <section className="mt-10" aria-labelledby="orders-title">
            <h2 id="orders-title" className="text-lg font-semibold text-gray-900 mb-1">Your order requests</h2>
            <p className="text-xs text-gray-500 mb-3">Drafts only: no supplier is connected, so nothing is sent, shipped or charged.</p>
            {error && <div role="alert" className="mb-3 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">{error}</div>}
            {orders === null ? (
                <p className="text-sm text-gray-500">Loading…</p>
            ) : orders.length === 0 ? (
                <p className="text-sm text-gray-500">No order requests yet.</p>
            ) : (
                <div className="overflow-x-auto bg-white shadow rounded-lg border border-gray-200">
                    <table className="min-w-full text-sm">
                        <thead className="bg-gray-50 text-left text-gray-600">
                            <tr><th className={cell}>Item</th><th className={cell}>Quantity</th><th className={cell}>Total</th><th className={cell}>Status</th><th className={cell}></th></tr>
                        </thead>
                        <tbody>
                            {orders.map((o) => (
                                <tr key={o.id} className="border-t border-gray-100" data-testid="my-order">
                                    <td className={`${cell} font-medium text-gray-900`}>{o.item_name}</td>
                                    <td className={cell}>{o.quantity} × {o.unit}</td>
                                    <td className={cell}>₹{o.total_cost.toFixed(2)}</td>
                                    <td className={cell}>{o.status === 'DRAFT' ? 'Draft' : o.status === 'CANCELLED' ? 'Cancelled' : o.status}</td>
                                    <td className={`${cell} text-right`}>
                                        {orderCancellable(o.status) && (
                                            <button disabled={busyId === o.id} onClick={() => cancel(o.id)} className="text-red-700 font-medium hover:underline disabled:text-gray-400">
                                                Cancel
                                            </button>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </section>
    );
}
