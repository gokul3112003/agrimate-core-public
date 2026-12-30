'use client';

import Link from 'next/link';

export default function OfflineFallback() {
    return (
        <div className="min-h-screen bg-green-50 flex flex-col items-center justify-center px-4">
            <div className="max-w-md w-full text-center p-8 bg-white rounded-xl shadow-lg border border-green-100">
                <div className="mb-6 flex justify-center">
                    <svg className="w-20 h-20 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M18.364 5.636a9 9 0 010 12.728m0 0l-2.829-2.829m2.829 2.829L21 21M15.536 8.464a5 5 0 010 7.072m0 0l-2.829-2.829m-4.243 2.829a4.978 4.978 0 01-1.414-2.83m-1.414 5.658a9 9 0 01-2.167-9.238L5.3 10M15.536 8.464L12 12m-2.829 2.829l-2.829-2.829m2.829 2.829L9 9m-3.7 1m10.236-8.236l-2.829 2.829m-4.243-2.829L12 12m-2.829-2.829l2.829 2.829"></path>
                    </svg>
                </div>
                <h2 className="text-2xl font-bold text-gray-900 mb-2">You are offline</h2>
                <p className="text-gray-600 mb-8">
                    Agrimate needs an internet connection for this feature. Please check your network and try again.
                </p>

                <button
                    onClick={() => window.location.reload()}
                    className="w-full bg-green-700 hover:bg-green-800 text-white font-medium py-3 px-4 rounded-md transition duration-150 ease-in-out"
                >
                    Try Again
                </button>

                <div className="mt-8 pt-6 border-t border-gray-100">
                    <p className="text-sm text-gray-500 mb-4">Saved Offline Data:</p>
                    <Link href="/" className="inline-flex items-center text-green-600 hover:text-green-800 font-medium">
                        <svg className="w-4 h-4 mr-2" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z"></path></svg>
                        Review Profile
                    </Link>
                </div>
            </div>
        </div>
    );
}
