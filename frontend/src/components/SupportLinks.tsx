import React from 'react';
import { NavLink } from 'react-router-dom';
import { useTranslation } from 'react-i18next';

const linkClass = 'rounded-sm py-1 font-medium text-indigo-700 underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-indigo-600 aria-[current=page]:font-semibold';

export default function SupportLinks() {
  const { t } = useTranslation();
  return <nav aria-label={t('support_navigation')} className="inline-flex flex-wrap gap-x-4 gap-y-1 text-sm">
    <NavLink to="/help" className={linkClass}>{t('help')}</NavLink>
    <NavLink to="/privacy" className={linkClass}>{t('privacy')}</NavLink>
  </nav>;
}
