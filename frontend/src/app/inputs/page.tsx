'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { API_URL, SignInNeeded, authFetch, errorText } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { fetchWithTimeout, noAnswerText, noAnswerWriteText } from '@/lib/net';
import MyOrders from './MyOrders';

type InputProduct = {
    input_id: string;
    name: string;
    category: string;
    price: number;
    unit: string;
    supplier: string;
    image_url: string;
};

export default function InputsStore() {
    const [products, setProducts] = useState<InputProduct[]>([]);
    const [loading, setLoading] = useState(true);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [catalogueNote, setCatalogueNote] = useState<string | null>(null);
    const [orderError, setOrderError] = useState<string | null>(null);
    const [orderMessage, setOrderMessage] = useState<string | null>(null);

    // Order Modal State
    const [showOrderModal, setShowOrderModal] = useState(false);
    const [selectedProduct, setSelectedProduct] = useState<InputProduct | null>(null);
    const [quantity, setQuantity] = useState(1);
    const [submitting, setSubmitting] = useState(false);
    const [orderSuccess, setOrderSuccess] = useState<{ item: string, qty: number, total: number } | null>(null);
    const { user } = useAuth();
    const [ordersVersion, setOrdersVersion] = useState(0);

    const fetchProducts = async () => {
        try {
            const res = await fetchWithTimeout(`${API_URL}/api/inputs`);
            if (!res.ok) {
                setLoadError(await errorText(res));
                return;
            }
            const data = await res.json();
            setProducts(data.inputs);
            setCatalogueNote(data.sample ? (data.note ?? 'Sample catalogue.') : null);
            setLoadError(null);
        } catch (e) {
            setLoadError(noAnswerText(e));
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        // eslint-disable-next-line react-hooks/set-state-in-effect -- async fetch on mount; state updates happen after await
        fetchProducts();
    }, []);

    const openOrderModal = (product: InputProduct) => {
        setSelectedProduct(product);
        setQuantity(1);
        setOrderSuccess(null);
        setOrderError(null);
        setShowOrderModal(true);
    };

    const handleOrderSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!selectedProduct) return;
        setOrderError(null);

        if (!Number.isInteger(quantity) || quantity < 1 || quantity > 1000) {
            setOrderError('Quantity must be a whole number from 1 to 1000.');
            return;
        }
        setSubmitting(true);
        try {
            const res = await authFetch('/api/inputs/order', {
                method: 'POST',
                body: JSON.stringify({
                    input_id: selectedProduct.input_id,
                    quantity: quantity
                })
            });
            if (!res.ok) {
                setOrderError(await errorText(res));
                return;
            }
            const data = await res.json();
            setOrderSuccess(data.invoice);
            setOrderMessage(data.message ?? null);
            setOrdersVersion((v) => v + 1);
        } catch (err) {
            // No pretend confirmation when the request did not go through.
            setOrderError(err instanceof SignInNeeded
                ? `${err.message} No order was saved.`
                : noAnswerWriteText(err, 'look under your requests before you send it again.'));
        } finally {
            setSubmitting(false);
        }
    };

    const closeOrderModal = () => {
        setShowOrderModal(false);
        setOrderSuccess(null);
        setOrderMessage(null);
        setOrderError(null);
        setSelectedProduct(null);
    };

    return (
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 w-full">
            <div className="mb-6">
                <h1 className="text-3xl font-bold text-gray-900">Inputs Store</h1>
                <p className="mt-1 text-sm text-gray-500">Request seeds, fertilizers and farm equipment</p>
            </div>

            {catalogueNote && (
                <div className="mb-6 p-3 bg-yellow-50 text-yellow-900 border border-yellow-300 rounded text-sm">
                    {catalogueNote}
                </div>
            )}

            {loadError && (
                <div role="alert" className="mb-6 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">
                    The catalogue could not be loaded: {loadError}
                </div>
            )}

            {loading ? (
                <div className="flex justify-center py-12">
                    <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-green-600"></div>
                </div>
            ) : (
                <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
                    {products.map((product) => (
                        <div key={product.input_id} className="bg-white overflow-hidden shadow rounded-lg border border-gray-200 flex flex-col h-full hover:shadow-lg transition cursor-pointer">
                            <div className="p-5 flex-grow">
                                {/* Image placeholder: the sample catalogue has no product photos */}
                                <div className="w-full h-40 bg-gray-100 rounded-md mb-4 flex items-center justify-center text-gray-400">
                                    <svg className="w-12 h-12" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z"></path></svg>
                                </div>

                                <div className="mb-2">
                                    <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-blue-100 text-blue-800">
                                        {product.category}
                                    </span>
                                </div>
                                <h3 className="text-lg font-bold text-gray-900 leading-tight mb-1">{product.name}</h3>
                                <p className="text-sm text-gray-500 mb-3">By {product.supplier}</p>

                                <div className="mt-auto">
                                    <div className="text-xl font-extrabold text-green-700">₹{product.price.toFixed(2)}</div>
                                    <div className="text-xs text-gray-500">per {product.unit}</div>
                                </div>
                            </div>
                            <div className="bg-gray-50 px-5 py-4 border-t border-gray-200 mt-auto">
                                {user ? (
                                <button
                                    onClick={() => openOrderModal(product)}
                                    className="w-full flex justify-center py-2 px-4 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-green-700 hover:bg-green-800 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-green-500"
                                >
                                    Request this
                                </button>
                                ) : (
                                <Link href="/sign-in?next=/inputs" className="w-full flex justify-center py-2 px-4 rounded-md text-sm font-medium text-green-800 bg-green-50 border border-green-200 hover:bg-green-100">
                                    Sign in to request
                                </Link>
                                )}
                            </div>
                        </div>
                    ))}
                </div>
            )}

            {user && <MyOrders version={ordersVersion} />}

            {/* Order Modal */}
            {showOrderModal && selectedProduct && (
                <div className="fixed z-10 inset-0 overflow-y-auto" aria-labelledby="modal-title" role="dialog" aria-modal="true">
                    <div className="flex items-end justify-center min-h-screen pt-4 px-4 pb-20 text-center sm:block sm:p-0">
                        <div className="fixed inset-0 bg-gray-500/75 transition-opacity" aria-hidden="true" onClick={closeOrderModal}></div>
                        <span className="hidden sm:inline-block sm:align-middle sm:h-screen" aria-hidden="true">&#8203;</span>
                        <div className="relative inline-block align-bottom bg-white rounded-lg text-left overflow-hidden shadow-xl transform transition-all sm:my-8 sm:align-middle sm:max-w-md sm:w-full">

                            {orderSuccess ? (
                                <div className="bg-white px-4 pt-5 pb-4 sm:p-6 sm:pb-4 text-center">
                                    <div className="mx-auto flex items-center justify-center h-12 w-12 rounded-full bg-green-100 mb-4">
                                        <svg className="h-6 w-6 text-green-600" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 13l4 4L19 7"></path></svg>
                                    </div>
                                    <h3 className="text-lg leading-6 font-medium text-gray-900 mb-2">Order request saved</h3>
                                    <p className="text-sm text-gray-500 mb-4">{orderMessage ?? 'Saved as a draft. No supplier is connected yet.'}</p>

                                    <div className="bg-gray-50 p-4 rounded text-left mt-4 text-sm">
                                        <div className="flex justify-between mb-2">
                                            <span className="text-gray-500">Item:</span>
                                            <span className="font-medium">{orderSuccess.item}</span>
                                        </div>
                                        <div className="flex justify-between mb-2">
                                            <span className="text-gray-500">Quantity:</span>
                                            <span className="font-medium">{orderSuccess.qty} x {selectedProduct.unit}</span>
                                        </div>
                                        <div className="flex justify-between border-t border-gray-200 pt-2 mt-2">
                                            <span className="text-gray-900 font-bold">Total:</span>
                                            <span className="font-bold text-green-700">₹{orderSuccess.total.toFixed(2)}</span>
                                        </div>
                                    </div>

                                    <button
                                        onClick={closeOrderModal}
                                        className="mt-6 w-full inline-flex justify-center rounded-md border border-transparent shadow-sm px-4 py-2 bg-green-700 text-base font-medium text-white hover:bg-green-800 sm:text-sm"
                                    >
                                        Done
                                    </button>
                                </div>
                            ) : (
                                <form onSubmit={handleOrderSubmit}>
                                    <div className="bg-white px-4 pt-5 pb-4 sm:p-6 sm:pb-4">
                                        {orderError && (
                                            <div role="alert" className="mb-4 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">
                                                {orderError}
                                            </div>
                                        )}
                                        <h3 className="text-xl leading-6 font-bold text-gray-900 mb-1" id="modal-title">
                                            {selectedProduct.name}
                                        </h3>
                                        <p className="text-sm text-gray-500 border-b pb-4 mb-4">Sold by: {selectedProduct.supplier}</p>

                                        <div className="flex justify-between items-center mb-6">
                                            <div className="text-2xl font-extrabold text-gray-900">₹{selectedProduct.price.toFixed(2)}</div>
                                            <div className="text-sm text-gray-500">per {selectedProduct.unit}</div>
                                        </div>

                                        <div className="mb-4">
                                            <label htmlFor="qty" className="block text-sm font-medium text-gray-700 mb-1">Order Quantity</label>
                                            <div className="flex items-center">
                                                <button type="button" onClick={() => setQuantity(Math.max(1, quantity - 1))} className="px-3 py-2 border border-gray-300 rounded-l-md bg-gray-50 hover:bg-gray-100">-</button>
                                                <input type="number" id="qty" min="1" max="1000" step="1" required value={quantity} onChange={(e) => setQuantity(Number(e.target.value))} className="block w-20 text-center border-y border-gray-300 py-2 focus:outline-none" />
                                                <button type="button" onClick={() => setQuantity(Math.min(1000, quantity + 1))} className="px-3 py-2 border border-gray-300 rounded-r-md bg-gray-50 hover:bg-gray-100">+</button>
                                            </div>
                                        </div>

                                        <div className="bg-blue-50 p-3 rounded-md border border-blue-100 flex justify-between items-center text-sm">
                                            <span className="font-medium text-blue-800">Total Amount:</span>
                                            <span className="font-bold text-blue-900 text-lg">₹{(selectedProduct.price * quantity).toFixed(2)}</span>
                                        </div>
                                    </div>
                                    <div className="bg-gray-50 px-4 py-3 sm:px-6 sm:flex sm:flex-row-reverse">
                                        <button type="submit" disabled={submitting} className={`w-full inline-flex justify-center rounded-md border border-transparent shadow-sm px-4 py-2 text-base font-medium text-white sm:ml-3 sm:w-auto sm:text-sm ${submitting ? 'bg-green-400' : 'bg-green-700 hover:bg-green-800'}`}>
                                            {submitting ? 'Processing...' : 'Confirm Request'}
                                        </button>
                                        <button type="button" onClick={closeOrderModal} className="mt-3 w-full inline-flex justify-center rounded-md border border-gray-300 shadow-sm px-4 py-2 bg-white text-base font-medium text-gray-700 hover:bg-gray-50 sm:mt-0 sm:ml-3 sm:w-auto sm:text-sm">
                                            Cancel
                                        </button>
                                    </div>
                                </form>
                            )}
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
