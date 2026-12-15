// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { recognitionApi } from '../../services/api';
import { startDemoStream } from './demoStream';

vi.mock('../../services/api', () => ({ recognitionApi: { demoTicket: vi.fn() } }));
const session = '11111111-1111-4111-8111-111111111111';
const demoTicket = { ticket: 'fixture-ticket', protocol_version: 'demo-1', expires_in: 60 } as const;
const sockets: FixtureSocket[] = [];

class FixtureSocket extends EventTarget {
  static OPEN = 1;
  static CLOSING = 2;
  readyState = 0;
  bufferedAmount = 0;
  send = vi.fn<(message: string | Blob) => void>();
  close = vi.fn(() => {
    this.readyState = 3;
    this.dispatchEvent(new Event('close'));
  });

  constructor() {
    super();
    sockets.push(this);
  }

  open() {
    this.readyState = FixtureSocket.OPEN;
    this.dispatchEvent(new Event('open'));
  }

  message(fields: object) {
    this.dispatchEvent(new MessageEvent('message', {
      data: JSON.stringify({ protocol_version: 'demo-1', session_id: session, ...fields }),
    }));
  }
}

class FixtureMediaStream {
  getVideoTracks() { return [{ readyState: 'live' }]; }
}

function begin() {
  const video = document.createElement('video');
  Object.defineProperties(video, {
    srcObject: { value: new FixtureMediaStream() },
    videoWidth: { value: 1280 },
    videoHeight: { value: 720 },
    readyState: { value: 4 },
  });
  const events = { ready: vi.fn(), result: vi.fn(), error: vi.fn() };
  const stop = startDemoStream('ws://localhost:8081/recognize', video, events);
  return { stop, events };
}

describe('recognition demo frame transport', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    sockets.length = 0;
    vi.mocked(recognitionApi.demoTicket).mockReset().mockResolvedValue(demoTicket);
    vi.stubGlobal('WebSocket', FixtureSocket);
    vi.stubGlobal('MediaStream', FixtureMediaStream);
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
      { drawImage: vi.fn() } as unknown as CanvasRenderingContext2D,
    );
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(callback => {
      callback(new Blob(['synthetic'], { type: 'image/jpeg' }));
    });
  });
  afterEach(() => {
    vi.clearAllTimers();
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('sends one binary frame at a time after the service accepts the ticket', async () => {
    const { stop, events } = begin();
    await vi.advanceTimersByTimeAsync(0);
    const socket = sockets[0];
    socket.open();
    expect(socket.send).toHaveBeenCalledWith(JSON.stringify({
      type: 'auth', protocol_version: 'demo-1', ticket: demoTicket.ticket,
    }));
    await vi.advanceTimersByTimeAsync(1000);
    expect(socket.send).toHaveBeenCalledTimes(1);
    socket.message({ type: 'ready' });
    await vi.advanceTimersByTimeAsync(250);
    expect(socket.send.mock.calls[1][0]).toBeInstanceOf(Blob);
    await vi.advanceTimersByTimeAsync(500);
    expect(socket.send).toHaveBeenCalledTimes(2);
    socket.message({ type: 'result', label: 'demo', model_version: 'dev-stub', sequence: 1 });
    expect(events.result).toHaveBeenCalledWith(1);
    await vi.advanceTimersByTimeAsync(250);
    expect(socket.send).toHaveBeenCalledTimes(3);
    stop();
    await vi.advanceTimersByTimeAsync(6000);
    expect(socket.close).toHaveBeenCalledOnce();
    expect(events.error).not.toHaveBeenCalled();
  });

  it('aborts ticket issuance and ignores a late resolution when the page is left', async () => {
    let resolve!: (value: typeof demoTicket) => void;
    vi.mocked(recognitionApi.demoTicket).mockReturnValue(new Promise(done => { resolve = done; }));
    const { stop, events } = begin();
    const signal = vi.mocked(recognitionApi.demoTicket).mock.calls[0][0];
    stop();
    resolve(demoTicket);
    await vi.advanceTimersByTimeAsync(0);
    expect(signal.aborted).toBe(true);
    expect(sockets).toHaveLength(0);
    expect(events.error).not.toHaveBeenCalled();
  });

  it('closes on a result from another session instead of applying it', async () => {
    const { events } = begin();
    await vi.advanceTimersByTimeAsync(0);
    const socket = sockets[0];
    socket.open();
    socket.message({ type: 'ready' });
    await vi.advanceTimersByTimeAsync(250);
    socket.message({ type: 'result', session_id: 'other-session', label: 'demo', model_version: 'dev-stub', sequence: 1 });
    expect(events.result).not.toHaveBeenCalled();
    expect(events.error).toHaveBeenCalledOnce();
    expect(socket.close).toHaveBeenCalledOnce();
  });

  it('releases the connection if the response stops arriving', async () => {
    const { events } = begin();
    await vi.advanceTimersByTimeAsync(0);
    const socket = sockets[0];
    socket.open();
    socket.message({ type: 'ready' });
    await vi.advanceTimersByTimeAsync(5250);
    expect(socket.close).toHaveBeenCalledOnce();
    expect(events.error).toHaveBeenCalledOnce();
  });
});
