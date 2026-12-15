/** Recognition transport settings. The test stream has its own explicit opt-in. */
export function getRecognitionConfig() {
  const endpoint = (import.meta.env.VITE_RECOGNITION_URL || '').trim();
  const transport = import.meta.env.VITE_RECOGNITION_TRANSPORT || 'websocket';
  let valid = false;
  try {
    const url = new URL(endpoint);
    valid = transport === 'websocket' && ['ws:', 'wss:'].includes(url.protocol)
      && !url.username && !url.password;
  } catch { /* An absent or invalid endpoint keeps recognition unavailable. */ }
  return { endpoint, transport, valid };
}

export function getRecognitionDemoEndpoint(): string | null {
  if (!import.meta.env.DEV || import.meta.env.VITE_RECOGNITION_DEMO !== 'true') return null;
  const loopback = ['localhost', '127.0.0.1'];
  if (!loopback.includes(window.location.hostname)) return null;
  const { endpoint, valid } = getRecognitionConfig();
  if (!valid) return null;
  const url = new URL(endpoint);
  return url.protocol === 'ws:' && loopback.includes(url.hostname) && url.pathname === '/recognize'
    && !url.search && !url.hash ? endpoint : null;
}
