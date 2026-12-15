import React, { useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { RecognitionDemo } from '../features/recognition';
import { getRecognitionDemoEndpoint } from '../services/recognitionConfig';
import RecognitionAvailability from './RecognitionAvailability';

type CameraState = 'idle' | 'starting' | 'active' | 'denied' | 'missing' | 'disconnected' | 'unsupported' | 'insecure' | 'error';
type Consent = 'pending' | 'accepted' | 'declined';

export default function CameraView() {
  const { t } = useTranslation(['camera', 'support']);
  const conditionsId = useId();
  const video = useRef<HTMLVideoElement>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const action = useRef<HTMLButtonElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const generation = useRef(0);
  const mounted = useRef(false);
  const starting = useRef(false);
  const [state, setState] = useState<CameraState>('idle');
  const [consent, setConsent] = useState<Consent>('pending');
  const inUse = state === 'active' || state === 'starting';
  const showConditions = !inUse && consent !== 'declined';
  const demoEndpoint = state === 'active' ? getRecognitionDemoEndpoint() : null;
  const statusKey = consent === 'declined' ? 'declined' : demoEndpoint ? 'activeDemo' : state;

  const release = () => {
    if (stream.current) {
      stream.current.getTracks().forEach(track => {
        track.onended = null;
        track.stop();
      });
      stream.current = null;
    }
    if (video.current) video.current.srcObject = null;
  };

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      generation.current += 1;
      starting.current = false;
      release();
    };
  }, []);

  const stop = () => {
    generation.current += 1;
    starting.current = false;
    release();
    status.current?.focus();
    setState('idle');
  };

  const reportError = (next: CameraState) => {
    if (document.activeElement === action.current) status.current?.focus();
    setState(next);
  };

  const start = async () => {
    if (consent !== 'accepted' || starting.current || stream.current) return;
    setConsent('pending');
    if (!window.isSecureContext) { reportError('insecure'); return; }
    if (!navigator.mediaDevices?.getUserMedia) { reportError('unsupported'); return; }
    const request = ++generation.current;
    starting.current = true;
    setState('starting');
    try {
      const acquired = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false,
      });
      if (!mounted.current || request !== generation.current) {
        acquired.getTracks().forEach(track => track.stop());
        return;
      }
      stream.current = acquired;
      acquired.getTracks().forEach(track => {
        track.onended = () => {
          if (mounted.current && request === generation.current) {
            generation.current += 1;
            starting.current = false;
            release();
            reportError('disconnected');
          }
        };
      });
      if (!video.current) { release(); return; }
      video.current.srcObject = acquired;
      await video.current.play();
      if (mounted.current && request === generation.current) setState('active');
    } catch (error) {
      if (!mounted.current || request !== generation.current) return;
      release();
      // DOMException and errors from another realm need not inherit this Error.
      const name = typeof error === 'object' && error !== null && 'name' in error
        && typeof error.name === 'string' ? error.name : '';
      reportError(name === 'NotAllowedError' || name === 'SecurityError' ? 'denied'
        : name === 'NotFoundError' || name === 'DevicesNotFoundError' ? 'missing'
        : name === 'NotReadableError' || name === 'TrackStartError' || name === 'AbortError' ? 'disconnected' : 'error');
    } finally {
      if (request === generation.current) starting.current = false;
    }
  };

  return <section className="space-y-3 rounded-lg border bg-white p-4" aria-label={t('region')}>
    <RecognitionAvailability />
    <video ref={video} hidden={state !== 'active'} autoPlay playsInline muted aria-label={t('preview')}
      className="w-full max-w-md rounded-lg border" />
    <p ref={status} tabIndex={-1} role="status">{t(`status.${statusKey}`)}</p>
    {showConditions && <fieldset className="min-w-0 space-y-3 rounded-md border p-3" aria-describedby={conditionsId}>
      <legend className="font-medium">{t('consent.title')}</legend>
      <div id={conditionsId} className="space-y-2 text-sm text-gray-700">
        <p>{t('support:privacy.camera.description')}</p>
        <p>{t('consent.scope')}</p>
      </div>
      <Link to="/privacy" className="text-sm text-indigo-700 underline underline-offset-2">{t('consent.readPrivacy')}</Link>
      <label className="flex items-start gap-2 text-sm font-medium">
        <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-indigo-600" checked={consent === 'accepted'}
          onChange={event => setConsent(event.target.checked ? 'accepted' : 'pending')} />
        {t('consent.agree')}
      </label>
    </fieldset>}
    <div className="flex flex-wrap gap-2">
      {consent !== 'declined' && <button
        ref={action}
        type="button"
        onClick={inUse ? stop : () => void start()}
        disabled={!inUse && consent !== 'accepted'}
        className={inUse ? 'rounded border px-3 py-2' : 'rounded bg-indigo-600 px-3 py-2 text-white disabled:bg-gray-200 disabled:text-gray-600'}
      >{t(inUse ? (state === 'starting' ? 'cancelStart' : 'stop') : 'start')}</button>}
      {!inUse && <button type="button" className="rounded border px-3 py-2" onClick={() => {
        setConsent(consent === 'declined' ? 'pending' : 'declined');
        setState('idle');
        status.current?.focus();
      }}>{t(consent === 'declined' ? 'consent.review' : 'consent.decline')}</button>}
    </div>
    {demoEndpoint && <RecognitionDemo endpoint={demoEndpoint} video={video} />}
  </section>;
}
