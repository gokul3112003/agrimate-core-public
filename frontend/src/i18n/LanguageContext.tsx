'use client';

import React, { createContext, useCallback, useContext, useState } from 'react';
import { translations, Language, TranslationKeys } from './translations';

type LanguageContextType = {
    language: Language;
    setLanguage: (lang: Language) => void;
    t: (key: TranslationKeys) => string;
};

const LanguageContext = createContext<LanguageContextType | undefined>(undefined);

export const LanguageProvider = ({ children }: { children: React.ReactNode }) => {
    const [language, setLanguageState] = useState<Language>('en');

    // Stable identity, so consumers can list it as an effect dependency
    // without their effects re-running every time the provider re-renders.
    const setLanguage = useCallback((lang: Language) => {
        setLanguageState(lang);
        if (typeof window !== 'undefined') {
            localStorage.setItem('agrimate_lang', lang);
        }
    }, []);

    const t = (key: TranslationKeys) => {
        return translations[language][key] || translations['en'][key] || key;
    };

    // On mount, could try to load from localStorage, but for MVP keep it simple
    React.useEffect(() => {
        if (typeof window !== 'undefined') {
            const savedLang = localStorage.getItem('agrimate_lang') as Language;
            if (savedLang && translations[savedLang]) {
                // eslint-disable-next-line react-hooks/set-state-in-effect -- apply the saved language after mount; localStorage isn't available during SSR
                setLanguageState(savedLang);
            }
        }
    }, []);

    return (
        <LanguageContext.Provider value={{ language, setLanguage, t }}>
            {children}
        </LanguageContext.Provider>
    );
};

export const useLanguage = () => {
    const context = useContext(LanguageContext);
    if (context === undefined) {
        throw new Error('useLanguage must be used within a LanguageProvider');
    }
    return context;
};
