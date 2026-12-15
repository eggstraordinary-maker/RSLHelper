import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { startDemoStream } from './demoStream';

export function RecognitionDemo({ endpoint, video }: {
  endpoint: string;
  video: React.RefObject<HTMLVideoElement>;
}) {
  const { t } = useTranslation('camera');
  const close = useRef<(() => void) | null>(null);
  const [allowed, setAllowed] = useState(false);
  const [state, setState] = useState<'idle' | 'connecting' | 'waiting' | 'result' | 'error'>('idle');
  const [sequence, setSequence] = useState(0);
  const running = state === 'connecting' || state === 'waiting' || state === 'result';

  useEffect(() => () => { close.current?.(); }, []);

  const start = () => {
    if (!allowed || !video.current || close.current) return;
    setAllowed(false);
    setState('connecting');
    close.current = startDemoStream(endpoint, video.current, {
      ready: () => setState('waiting'),
      result: value => { setSequence(value); setState('result'); },
      error: () => { close.current = null; setState('error'); },
    });
  };

  const stop = () => {
    close.current?.();
    close.current = null;
    setState('idle');
  };

  return <section aria-label={t('demo.title')} className="space-y-3 rounded-md border p-3">
    <h3 className="font-medium">{t('demo.title')}</h3>
    <p className="text-sm">{t('demo.description')}</p>
    {!running && <label className="flex items-start gap-2 text-sm">
      <input type="checkbox" className="mt-0.5 size-4 shrink-0" checked={allowed}
        onChange={event => setAllowed(event.target.checked)} />
      {t('demo.agree')}
    </label>}
    {state !== 'idle' && <p role={state === 'error' ? 'alert' : state === 'result' ? undefined : 'status'}>
      {t(`demo.${state}`, { sequence })}
    </p>}
    <button type="button" className="rounded border px-3 py-2 disabled:opacity-50"
      disabled={!running && !allowed} onClick={running ? stop : start}>
      {t(running ? 'demo.stop' : 'demo.start')}
    </button>
  </section>;
}
