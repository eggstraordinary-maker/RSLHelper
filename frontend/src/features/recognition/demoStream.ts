import { recognitionApi } from '../../services/api';
import { uuidPattern } from '../../shared/uuid';

const VERSION = 'demo-1';
const MAX_FRAME_BYTES = 256 * 1024;
const FRAME_INTERVAL_MS = 250;
const CONNECT_TIMEOUT_MS = 10_000;
const FRAME_TIMEOUT_MS = 5_000;

interface DemoEvents {
  ready(): void;
  result(sequence: number): void;
  error(): void;
}

export function startDemoStream(endpoint: string, video: HTMLVideoElement, events: DemoEvents): () => void {
  const abort = new AbortController();
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('2d');
  let socket: WebSocket | undefined;
  let timer: number | undefined;
  let sessionId: string | undefined;
  let sequence = 0;
  let awaitingResult = false;

  const stop = () => {
    abort.abort();
    window.clearTimeout(timer);
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close();
    canvas.width = canvas.height = 0;
  };
  const fail = () => {
    if (abort.signal.aborted) return;
    stop();
    events.error();
  };
  const schedule = (callback: () => void, delay: number) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(callback, delay);
  };
  const streamActive = () => video.srcObject instanceof MediaStream
    && video.srcObject.getVideoTracks().some(track => track.readyState === 'live');

  const capture = () => {
    if (abort.signal.aborted) return;
    if (socket?.readyState !== WebSocket.OPEN || !context || !streamActive()) { fail(); return; }
    if (!video.videoWidth || !video.videoHeight || video.readyState < 2) {
      fail();
      return;
    }
    const scale = Math.min(1, 640 / video.videoWidth, 480 / video.videoHeight);
    canvas.width = Math.max(1, Math.floor(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.floor(video.videoHeight * scale));
    try {
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
      schedule(fail, FRAME_TIMEOUT_MS);
      canvas.toBlob(frame => {
        if (abort.signal.aborted) return;
        if (socket?.readyState !== WebSocket.OPEN || !frame || !streamActive() ||
          frame.type !== 'image/jpeg' || frame.size > MAX_FRAME_BYTES || socket.bufferedAmount > 0) {
          fail();
          return;
        }
        try {
          awaitingResult = true;
          socket.send(frame);
          schedule(fail, FRAME_TIMEOUT_MS);
        } catch { fail(); }
      }, 'image/jpeg', 0.72);
    } catch { fail(); }
  };

  const handleMessage = (event: MessageEvent) => {
    if (abort.signal.aborted) return;
    try {
      if (typeof event.data !== 'string' || event.data.length > 512) { fail(); return; }
      const message: unknown = JSON.parse(event.data);
      if (!message || typeof message !== 'object') { fail(); return; }
      const fields = message as Record<string, unknown>;
      if (fields.protocol_version !== VERSION) { fail(); return; }
      if (!sessionId && fields.type === 'ready' &&
        typeof fields.session_id === 'string' && uuidPattern.test(fields.session_id)) {
        sessionId = fields.session_id;
        events.ready();
        schedule(capture, FRAME_INTERVAL_MS);
        return;
      }
      if (!awaitingResult || fields.type !== 'result' || fields.session_id !== sessionId ||
        fields.sequence !== sequence + 1 || fields.label !== 'demo' || fields.model_version !== 'dev-stub') {
        fail();
        return;
      }
      awaitingResult = false;
      sequence += 1;
      events.result(sequence);
      schedule(capture, FRAME_INTERVAL_MS);
    } catch { fail(); }
  };

  schedule(fail, CONNECT_TIMEOUT_MS);
  void recognitionApi.demoTicket(abort.signal).then(({ ticket, protocol_version }) => {
    if (abort.signal.aborted) return;
    if (protocol_version !== VERSION) { fail(); return; }
    const connection = new WebSocket(endpoint);
    socket = connection;
    const options = { signal: abort.signal };
    connection.addEventListener('open', () => {
      try {
        connection.send(JSON.stringify({ type: 'auth', protocol_version: VERSION, ticket }));
      } catch { fail(); }
    }, { ...options, once: true });
    connection.addEventListener('message', handleMessage, options);
    connection.addEventListener('close', fail, options);
    connection.addEventListener('error', fail, options);
  }).catch(fail);
  return stop;
}
