'use client';

import { useState, useEffect, useCallback, useSyncExternalStore } from 'react';
import { useLanguage } from '../i18n/LanguageContext';
import { Language } from '../i18n/translations';

const never = () => () => {};

export default function FarmerProfileSetup() {
  const { t, language, setLanguage } = useLanguage();

  const [formData, setFormData] = useState({
    fullName: '',
    village: '',
    district: '',
    landSize: '',
    cropsGrown: '',
    preferredLanguage: language,
    // Assuming 'phone' might be added to the form later,
    // initializing it here for localStorage compatibility.
    // If not, it will just be an unused field in formData.
    phone: '',
  });

  const [success, setSuccess] = useState(false);
  // False until this script runs in the browser. On a slow connection the form is on the screen seconds earlier, and the
  // browser would send it by itself then: name, village and district in the address, so in the history and in server logs.
  const ready = useSyncExternalStore(never, () => true, () => false);

  // Use local storage to persist offline data (PWA capability).
  // Memoised on setLanguage, which the LanguageProvider keeps stable, so the
  // restore effect below still runs only once on mount.
  const loadSavedData = useCallback(() => {
    try {
      if (typeof window !== 'undefined') {
        const saved = localStorage.getItem('agrimate_profileDraft');
        if (saved) {
          const parsed = JSON.parse(saved);
          // Map parsed data to formData structure
          setFormData(prevData => ({
            ...prevData,
            fullName: parsed.fullName || prevData.fullName,
            village: parsed.village || prevData.village, // Assuming village/district are part of location
            district: parsed.district || prevData.district, // Assuming village/district are part of location
            landSize: parsed.farmSize || prevData.landSize, // Map farmSize to landSize
            cropsGrown: parsed.crops || prevData.cropsGrown, // Map crops to cropsGrown
            phone: parsed.phone || prevData.phone, // Load phone if it exists
            preferredLanguage: parsed.language || prevData.preferredLanguage,
          }));
          // Also update the global language context if a preferred language is saved
          if (parsed.language) {
            setLanguage(parsed.language);
          }
        }
      }
    } catch (e) { console.error("Failed to load saved data from localStorage:", e) }
  }, [setLanguage]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- restore the saved draft after mount; reading localStorage during render breaks SSR hydration
    loadSavedData();
  }, [loadSavedData]); // loadSavedData is stable, so this runs once on component mount

  // Save to local storage on change of formData or language
  useEffect(() => {
    if (typeof window !== 'undefined') {
      // Construct the draft object from formData and current language
      const draft = {
        fullName: formData.fullName,
        village: formData.village,
        district: formData.district,
        farmSize: formData.landSize, // Map landSize to farmSize for storage
        crops: formData.cropsGrown, // Map cropsGrown to crops for storage
        phone: formData.phone,
        language: formData.preferredLanguage, // Use preferredLanguage from formData
      };
      localStorage.setItem('agrimate_profileDraft', JSON.stringify(draft));
    }
  }, [formData, language]); // Depend on formData and the global language context

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    // There is no profile endpoint yet: the draft is already saved to
    // localStorage on every change (effect above), and nothing is sent to a server.
    setSuccess(true);
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => {
    const { name, value } = e.target;

    setFormData({ ...formData, [name]: value });

    // Automatically switch the UI language if the user changes their preferred language
    if (name === 'preferredLanguage') {
      setLanguage(value as Language);
    }
  };

  if (success) {
    return (
      <div lang={language} className="sm:mx-auto sm:w-full sm:max-w-md text-center">
        <div className="bg-white py-8 px-4 shadow sm:rounded-lg sm:px-10">
          <h2 className="text-2xl font-bold text-green-600 mb-4">{t('successTitle')}</h2>
          <p className="text-gray-600">{t('successDesc')}</p>
        </div>
      </div>
    );
  }

  return (
    <div lang={language} className="sm:mx-auto sm:w-full sm:max-w-md">
      <h2 className="mt-6 text-center text-3xl font-extrabold text-gray-900">
        {t('setupProfileTitle')}
      </h2>
      <p className="mt-2 text-center text-sm text-gray-600">
        {t('setupProfileDesc')}
      </p>

      <div className="mt-8 bg-white py-8 px-4 shadow sm:rounded-lg sm:px-10">
        <form onSubmit={handleSubmit}>
          <fieldset disabled={!ready} className="space-y-6 min-w-0">

          <div>
            <label htmlFor="fullName" className="block text-sm font-medium text-gray-700">{t('fullName')}</label>
            <div className="mt-1">
              <input id="fullName" name="fullName" type="text" required
                value={formData.fullName} onChange={handleChange}
                className="appearance-none block w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm placeholder-gray-400 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label htmlFor="village" className="block text-sm font-medium text-gray-700">{t('village')}</label>
              <div className="mt-1">
                <input id="village" name="village" type="text" required
                  value={formData.village} onChange={handleChange}
                  className="appearance-none block w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm placeholder-gray-400 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm"
                />
              </div>
            </div>
            <div>
              <label htmlFor="district" className="block text-sm font-medium text-gray-700">{t('district')}</label>
              <div className="mt-1">
                <input id="district" name="district" type="text" required
                  value={formData.district} onChange={handleChange}
                  className="appearance-none block w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm placeholder-gray-400 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm"
                />
              </div>
            </div>
          </div>

          <div>
            <label htmlFor="landSize" className="block text-sm font-medium text-gray-700">{t('landSize')}</label>
            <div className="mt-1">
              <input id="landSize" name="landSize" type="number" step="0.1" required
                value={formData.landSize} onChange={handleChange}
                className="appearance-none block w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm placeholder-gray-400 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm"
              />
            </div>
          </div>

          <div>
            <label htmlFor="cropsGrown" className="block text-sm font-medium text-gray-700">{t('cropsGrown')}</label>
            <div className="mt-1">
              <input id="cropsGrown" name="cropsGrown" type="text" placeholder={t('cropsGrownPlaceholder')} required
                value={formData.cropsGrown} onChange={handleChange}
                className="appearance-none block w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm placeholder-gray-400 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm"
              />
            </div>
          </div>

          <div>
            <label htmlFor="preferredLanguage" className="block text-sm font-medium text-gray-700">{t('preferredLanguage')}</label>
            <div className="mt-1">
              <select
                id="preferredLanguage"
                name="preferredLanguage"
                value={formData.preferredLanguage}
                onChange={handleChange}
                className="block w-full pl-3 pr-10 py-2 text-base border-gray-300 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm rounded-md shadow-sm"
              >
                <option value="en">English</option>
                <option value="hi">Hindi (हिन्दी)</option>
                <option value="ta">Tamil (தமிழ்)</option>
                <option value="te">Telugu (తెలుగు)</option>
                <option value="pa">Punjabi (ਪੰਜਾਬੀ)</option>
                <option value="mr">Marathi (मराठी)</option>
              </select>
            </div>
          </div>

          <div>
            <button type="submit"
              className="w-full flex justify-center py-2 px-4 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-green-700 hover:bg-green-800 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-green-500"
            >
              {t('completeSetup')}
            </button>
          </div>
          </fieldset>
        </form>
      </div>
    </div>
  );
}
