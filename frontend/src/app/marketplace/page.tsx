'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { API_URL, SignInNeeded, authFetch, errorText } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { fetchWithTimeout, noAnswerText, noAnswerWriteText } from '@/lib/net';
import MyListings from './MyListings';

type Listing = {
    listing_id: string;
    seller_name: string | null;
    crop_name: string;
    quantity_kg: number;
    price_per_kg: number;
    listing_status: string;
    created_at: string;
};

export default function Marketplace() {
    const [listings, setListings] = useState<Listing[]>([]);
    const [loading, setLoading] = useState(true);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [showAddModal, setShowAddModal] = useState(false);
    const [formError, setFormError] = useState<string | null>(null);

    // New Listing Form State
    const [newCrop, setNewCrop] = useState('');
    const [newQuantity, setNewQuantity] = useState('');
    const [newPrice, setNewPrice] = useState('');
    const [submitting, setSubmitting] = useState(false);
    const { user } = useAuth();
    const [mineVersion, setMineVersion] = useState(0);

    const fetchListings = async () => {
        try {
            const res = await fetchWithTimeout(`${API_URL}/api/listings`);
            if (!res.ok) {
                setLoadError(await errorText(res));
                return;
            }
            const data = await res.json();
            setListings(data.listings);
            setLoadError(null);
        } catch (e) {
            // No sample listings: an unreachable backend must not look like a live market.
            setLoadError(noAnswerText(e));
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        // eslint-disable-next-line react-hooks/set-state-in-effect -- async fetch on mount; state updates happen after await
        fetchListings();
    }, []);

    const handleAddSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setFormError(null);

        setSubmitting(true);
        try {
            const res = await authFetch('/api/listings', {
                method: 'POST',
                body: JSON.stringify({
                    crop_type: newCrop.trim(),
                    quantity_kg: Number(newQuantity),
                    price_per_kg: Number(newPrice)
                })
            });
            if (!res.ok) {
                setFormError(await errorText(res));
                return;
            }
            // Show only what the backend saved.
            const data = await res.json();
            setListings([data.listing, ...listings]);
            setMineVersion((v) => v + 1);
            setShowAddModal(false);
            setNewCrop('');
            setNewQuantity('');
            setNewPrice('');
        } catch (err) {
            setFormError(err instanceof SignInNeeded
                ? `${err.message} Nothing was saved.`
                : noAnswerWriteText(err, 'look under your listings before you post it again.'));
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 w-full">
            <div className="flex justify-between items-center mb-6">
                <div>
                    <h1 className="text-3xl font-bold text-gray-900">Crop Marketplace</h1>
                    <p className="mt-1 text-sm text-gray-500">Connect directly with buyers and sell your produce</p>
                </div>
                {!user ? (
                    <Link href="/sign-in?next=/marketplace"
                        className="inline-flex items-center px-4 py-2 rounded-md shadow-sm text-sm font-medium text-white bg-green-700 hover:bg-green-800">
                        Sign in to sell
                    </Link>
                ) : (
                <button
                    onClick={() => setShowAddModal(true)}
                    className="inline-flex items-center px-4 py-2 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-green-700 hover:bg-green-800 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-green-500"
                >
                    <svg className="-ml-1 mr-2 h-5 w-5" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor">
                        <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
                    </svg>
                    Sell Crop
                </button>
                )}
            </div>

            {user && <MyListings version={mineVersion} onChanged={fetchListings} />}

            <h2 className="text-lg font-semibold text-gray-900 mb-3">Active listings</h2>

            {loadError && (
                <div role="alert" className="mb-6 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">
                    Listings could not be loaded: {loadError}
                </div>
            )}

            {!loading && !loadError && listings.length === 0 && (
                <p className="py-12 text-center text-sm text-gray-500">No active listings yet.</p>
            )}

            {loading ? (
                <div className="flex justify-center py-12">
                    <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-green-600"></div>
                </div>
            ) : (
                <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
                    {listings.map((listing) => (
                        <div key={listing.listing_id} className="bg-white overflow-hidden shadow rounded-lg border border-gray-200 hover:shadow-md transition">
                            <div className="p-5">
                                <div className="flex justify-between items-start">
                                    <div>
                                        <h3 className="text-lg leading-6 font-medium text-gray-900">{listing.crop_name}</h3>
                                        <p className="mt-1 max-w-2xl text-sm text-gray-500">Seller: {listing.seller_name ?? 'name not set'}</p>
                                    </div>
                                    <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-green-100 text-green-800">
                                        Active
                                    </span>
                                </div>
                                <dl className="mt-4 grid grid-cols-2 gap-4">
                                    <div>
                                        <dt className="text-sm font-medium text-gray-500">Quantity</dt>
                                        <dd className="mt-1 text-lg font-semibold text-gray-900">{listing.quantity_kg} kg</dd>
                                    </div>
                                    <div>
                                        <dt className="text-sm font-medium text-gray-500">Price</dt>
                                        <dd className="mt-1 text-lg font-semibold text-gray-900">₹{listing.price_per_kg}/kg</dd>
                                    </div>
                                </dl>
                            </div>
                            <div className="bg-gray-50 px-5 py-3 border-t border-gray-200">
                                <button disabled title="Buyer messaging is not built yet" className="w-full text-center text-sm font-medium text-gray-400 cursor-not-allowed">
                                    Contact seller (not built yet)
                                </button>
                            </div>
                        </div>
                    ))}
                </div>
            )}

            {/* Add Listing Modal */}
            {showAddModal && (
                <div className="fixed z-10 inset-0 overflow-y-auto" aria-labelledby="modal-title" role="dialog" aria-modal="true">
                    <div className="flex items-end justify-center min-h-screen pt-4 px-4 pb-20 text-center sm:block sm:p-0">
                        <div className="fixed inset-0 bg-gray-500/75 transition-opacity" aria-hidden="true" onClick={() => setShowAddModal(false)}></div>
                        <span className="hidden sm:inline-block sm:align-middle sm:h-screen" aria-hidden="true">&#8203;</span>
                        <div className="relative inline-block align-bottom bg-white rounded-lg text-left overflow-hidden shadow-xl transform transition-all sm:my-8 sm:align-middle sm:max-w-lg sm:w-full">
                            <form onSubmit={handleAddSubmit}>
                                <div className="bg-white px-4 pt-5 pb-4 sm:p-6 sm:pb-4">
                                    <h3 className="text-lg leading-6 font-medium text-gray-900 mb-4" id="modal-title">
                                        Create New Listing
                                    </h3>

                                    {formError && (
                                        <div role="alert" className="mb-4 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">
                                            {formError}
                                        </div>
                                    )}

                                    <div className="space-y-4">
                                        <div>
                                            <label htmlFor="crop" className="block text-sm font-medium text-gray-700">Crop Name</label>
                                            <input type="text" id="crop" required value={newCrop} onChange={(e) => setNewCrop(e.target.value)} className="mt-1 block w-full border border-gray-300 rounded-md shadow-sm py-2 px-3 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm" placeholder="e.g. Wheat" />
                                        </div>
                                        <div>
                                            <label htmlFor="qty" className="block text-sm font-medium text-gray-700">Total Quantity (kg)</label>
                                            <input type="number" id="qty" min="1" required value={newQuantity} onChange={(e) => setNewQuantity(e.target.value)} className="mt-1 block w-full border border-gray-300 rounded-md shadow-sm py-2 px-3 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm" placeholder="500" />
                                        </div>
                                        <div>
                                            <label htmlFor="price" className="block text-sm font-medium text-gray-700">Price per kg (₹)</label>
                                            <input type="number" step="0.5" min="0.5" id="price" required value={newPrice} onChange={(e) => setNewPrice(e.target.value)} className="mt-1 block w-full border border-gray-300 rounded-md shadow-sm py-2 px-3 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm" placeholder="25.50" />
                                        </div>
                                    </div>
                                </div>
                                <div className="bg-gray-50 px-4 py-3 sm:px-6 sm:flex sm:flex-row-reverse">
                                    <button type="submit" disabled={submitting} className={`w-full inline-flex justify-center rounded-md border border-transparent shadow-sm px-4 py-2 text-base font-medium text-white sm:ml-3 sm:w-auto sm:text-sm ${submitting ? 'bg-green-400' : 'bg-green-700 hover:bg-green-800 focus:ring-2 focus:ring-offset-2 focus:ring-green-500'}`}>
                                        {submitting ? 'Posting...' : 'Post Listing'}
                                    </button>
                                    <button type="button" onClick={() => setShowAddModal(false)} className="mt-3 w-full inline-flex justify-center rounded-md border border-gray-300 shadow-sm px-4 py-2 bg-white text-base font-medium text-gray-700 hover:bg-gray-50 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-indigo-500 sm:mt-0 sm:ml-3 sm:w-auto sm:text-sm">
                                        Cancel
                                    </button>
                                </div>
                            </form>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
