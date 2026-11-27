import React, { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import LanguageSwitcher from '../components/LanguageSwitcher';
import SupportLinks from '../components/SupportLinks';

const sectionClass = 'space-y-3 rounded-lg border bg-white p-4 sm:p-6';
const linkClass = 'rounded-sm font-medium text-indigo-700 underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-indigo-600';

export default function SupportPage({ page }: { page: 'help' | 'privacy' }) {
  const { t } = useTranslation(['support', 'common']);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => { heading.current?.focus(); }, [page]);

  return <div className="min-h-screen bg-gray-50 text-gray-800">
    <header className="border-b bg-white">
      <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        <Link to="/" className="text-lg font-semibold">{t('common:app_title')}</Link>
        <LanguageSwitcher />
      </div>
    </header>
    <main className="mx-auto max-w-3xl space-y-4 px-4 py-6 leading-relaxed">
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold focus:outline-none">{t(`common:${page}`)}</h1>
      <SupportLinks />
      <p>{t(`${page}.intro`)}</p>
      {page === 'help' ? <>
        <section className={sectionClass}>
          <h2 className="text-lg font-semibold">{t('help.guide.title')}</h2>
          <ol className="list-decimal space-y-2 pl-5">
            <li>{t('help.guide.dictionary')}</li>
            <li>{t('help.guide.learning')}</li>
            <li>{t('help.guide.progress')}</li>
          </ol>
        </section>
        <section className={sectionClass}>
          <h2 className="text-lg font-semibold">{t('help.faq.title')}</h2>
          <dl className="space-y-3">
            <div>
              <dt className="font-medium">{t('help.faq.recognitionQuestion')}</dt>
              <dd>{t('help.faq.recognitionAnswer')}</dd>
            </div>
            <div>
              <dt className="font-medium">{t('help.faq.cameraQuestion')}</dt>
              <dd>{t('help.faq.cameraAnswer')}</dd>
            </div>
          </dl>
        </section>
      </> : <>
        <section className={sectionClass}>
          <h2 className="text-lg font-semibold">{t('privacy.account.title')}</h2>
          <p>{t('privacy.account.description')}</p>
          <p>{t('privacy.account.controls')}</p>
          <Link to="/profile" className={linkClass}>{t('privacy.account.openProfile')}</Link>
        </section>
        <section className={sectionClass}>
          <h2 className="text-lg font-semibold">{t('privacy.browser.title')}</h2>
          <p>{t('privacy.browser.description')}</p>
        </section>
        <section className={sectionClass}>
          <h2 className="text-lg font-semibold">{t('privacy.camera.title')}</h2>
          <p>{t('privacy.camera.description')}</p>
          <p>{t('privacy.camera.controls')}</p>
        </section>
      </>}
      <Link to="/dictionary" className={linkClass}>{t('openDictionary')}</Link>
    </main>
  </div>;
}
