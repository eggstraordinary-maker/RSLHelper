import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { recognitionApi } from '../services/api';
import { getRecognitionConfig } from '../services/recognitionConfig';

export default function RecognitionAvailability() {
  const { t } = useTranslation('camera');
  const [state, setState] = useState<'checking' | 'unavailable' | 'disconnected'>('checking');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState('checking');
    void recognitionApi.status().then(status => {
      if (cancelled) return;
      const config = getRecognitionConfig();
      // A status endpoint/configured URL alone cannot enable an absent adapter.
      setState(status.reason === 'provider_unavailable' || (config.valid && !status.available)
        ? 'disconnected' : 'unavailable');
    }).catch(() => { if (!cancelled) setState('disconnected'); });
    return () => { cancelled = true; };
  }, [retry]);

  return <div className="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" role="status">
    {state === 'checking' ? t('recognition.checking') : <>
      <p className="font-medium">{t('recognition.unavailable')}</p>
      <p>{t(state === 'disconnected' ? 'recognition.disconnected' : 'recognition.notConnected')}</p>
      <button type="button" className="mt-2 underline" onClick={() => setRetry(value => value + 1)}>{t('recognition.retry')}</button>
    </>}
  </div>;
}
