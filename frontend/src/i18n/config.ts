// src/i18n/config.ts
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import LanguageDetector from 'i18next-browser-languagedetector';

// Импорты переводов
import ruCommon from '../locales/ru/common.json';
import ruAuth from '../locales/ru/auth.json';
import ruDictionary from '../locales/ru/dictionary.json';
import ruLearning from '../locales/ru/learning.json';

import enCommon from '../locales/en/common.json';
import enAuth from '../locales/en/auth.json';
import enDictionary from '../locales/en/dictionary.json';
import enLearning from '../locales/en/learning.json';
import ruAdmin from '../locales/ru/admin.json';
import enAdmin from '../locales/en/admin.json';
import ruSupport from '../locales/ru/support.json';
import enSupport from '../locales/en/support.json';
import ruCamera from '../locales/ru/camera.json';
import enCamera from '../locales/en/camera.json';

i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .on('languageChanged', language => {
    document.documentElement.lang = i18n.resolvedLanguage ?? language;
  })
  .init({
    resources: {
      ru: {
        common: ruCommon,
        auth: ruAuth,
        dictionary: ruDictionary,
        learning: ruLearning,
        admin: ruAdmin,
        support: ruSupport,
        camera: ruCamera,
      },
      en: {
        common: enCommon,
        auth: enAuth,
        dictionary: enDictionary,
        learning: enLearning,
        admin: enAdmin,
        support: enSupport,
        camera: enCamera,
      },
    },
    fallbackLng: 'ru',
    debug: import.meta.env.DEV,
    
    ns: ['common', 'auth', 'dictionary', 'learning', 'admin', 'support', 'camera'],
    defaultNS: 'common',
    
    interpolation: {
      escapeValue: false,
    },
    
    detection: {
      order: ['cookie', 'localStorage', 'navigator'],
      lookupCookie: 'lang',
      lookupLocalStorage: 'lang',
      caches: ['cookie', 'localStorage'],
    },
  });

export default i18n;
