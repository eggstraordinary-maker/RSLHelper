// @vitest-environment jsdom
import React from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createInstance } from 'i18next';
import { I18nextProvider, initReactI18next } from 'react-i18next';
import { MemoryRouter } from 'react-router-dom';
import ruCamera from '../locales/ru/camera.json';
import ruSupport from '../locales/ru/support.json';
import CameraView from './CameraView';

vi.mock('./RecognitionAvailability', () => ({ default: () => <div>Recognition unavailable</div> }));
const getUserMedia = vi.fn();
const track = () => ({ stop: vi.fn(), onended: null as (() => void) | null });
const media = (tracks = [track()]) => ({ getTracks: () => tracks }) as unknown as MediaStream;
const startButton = () => screen.getByRole('button', { name: ruCamera.start }) as HTMLButtonElement;
const agreement = () => screen.getByRole('checkbox', { name: ruCamera.consent.agree }) as HTMLInputElement;
const start = () => {
  fireEvent.click(agreement());
  fireEvent.click(startButton());
};
const i18n = createInstance();
const renderCamera = () => render(
  <I18nextProvider i18n={i18n}><MemoryRouter><CameraView /></MemoryRouter></I18nextProvider>,
);
const initialMediaDevices = Object.getOwnPropertyDescriptor(navigator, 'mediaDevices');

describe('camera lifecycle', () => {
  beforeEach(async () => {
    await i18n.use(initReactI18next).init({
      lng: 'ru', fallbackLng: 'ru', resources: { ru: { camera: ruCamera, support: ruSupport } },
    });
    getUserMedia.mockReset();
    vi.stubGlobal('isSecureContext', true);
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia } });
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue();
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    if (initialMediaDevices) Object.defineProperty(navigator, 'mediaDevices', initialMediaDevices);
    else Reflect.deleteProperty(navigator, 'mediaDevices');
  });

  it('requests video only after consent and an explicit start, and stops all tracks', async () => {
    const tracks = [track(), track()];
    const secondTracks = [track()];
    getUserMedia.mockResolvedValueOnce(media(tracks)).mockResolvedValueOnce(media(secondTracks));
    const view = renderCamera();
    expect(screen.getByText(ruSupport.privacy.camera.description)).toBeTruthy();
    expect(agreement().checked).toBe(false);
    expect(startButton().disabled).toBe(true);
    fireEvent.click(startButton());
    expect(getUserMedia).not.toHaveBeenCalled();
    fireEvent.click(agreement());
    expect(startButton().disabled).toBe(false);
    expect(getUserMedia).not.toHaveBeenCalled();
    fireEvent.click(startButton());
    await screen.findByRole('button', { name: 'Выключить камеру' });
    expect(getUserMedia).toHaveBeenCalledOnce();
    expect(getUserMedia).toHaveBeenCalledWith(expect.objectContaining({ audio: false, video: expect.any(Object) }));
    fireEvent.click(screen.getByRole('button', { name: 'Выключить камеру' }));
    tracks.forEach(item => expect(item.stop).toHaveBeenCalledTimes(1));
    expect(agreement().checked).toBe(false);
    expect(startButton().disabled).toBe(true);
    expect(document.activeElement).toBe(screen.getByText(ruCamera.status.idle));
    start();
    await screen.findByRole('button', { name: 'Выключить камеру' });
    view.unmount();
    expect(secondTracks[0].stop).toHaveBeenCalledOnce();
  });

  it('discards checked consent on refusal and requires a new choice on reopening', () => {
    renderCamera();
    expect(screen.getByRole('link', { name: ruCamera.consent.readPrivacy }).getAttribute('href')).toBe('/privacy');
    fireEvent.click(agreement());
    fireEvent.click(screen.getByRole('button', { name: ruCamera.consent.decline }));
    expect(screen.getByText(ruCamera.status.declined)).toBeTruthy();
    expect(screen.queryByRole('checkbox')).toBeNull();
    expect(screen.queryByRole('button', { name: ruCamera.start })).toBeNull();
    expect(getUserMedia).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: ruCamera.consent.review }));
    expect(agreement().checked).toBe(false);
    expect(startButton().disabled).toBe(true);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it.each([
    ['NotAllowedError', /Доступ к камере запрещён/],
    ['NotFoundError', /Камера не найдена/],
    ['NotReadableError', /Камера отключена или занята/],
  ])('distinguishes %s and offers retry', async (name, message) => {
    getUserMedia.mockRejectedValue(new DOMException('test', name));
    renderCamera();
    start();
    await screen.findByText(message);
    expect(startButton().disabled).toBe(true);
  });

  it.each(['cancel', 'unmount'])('stops a stream that arrives after %s', async action => {
    const tracks = [track()];
    let resolve!: (stream: MediaStream) => void;
    getUserMedia.mockReturnValue(new Promise<MediaStream>(done => { resolve = done; }));
    const view = renderCamera();
    start();
    if (action === 'cancel') fireEvent.click(screen.getByRole('button', { name: 'Отменить запуск камеры' }));
    else view.unmount();
    await act(async () => { resolve(media(tracks)); });
    expect(tracks[0].stop).toHaveBeenCalledTimes(1);
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });

  it('releases the other tracks when the camera disconnects', async () => {
    const tracks = [track(), track()];
    getUserMedia.mockResolvedValue(media(tracks));
    renderCamera();
    start();
    await screen.findByRole('button', { name: 'Выключить камеру' });
    act(() => { tracks[0].onended?.(); });
    expect(screen.getByText(/Камера отключена или занята/)).toBeTruthy();
    tracks.forEach(item => expect(item.stop).toHaveBeenCalledTimes(1));
  });

  it('does not request camera access in an insecure context', () => {
    vi.stubGlobal('isSecureContext', false);
    renderCamera();
    start();
    expect(screen.getByText(/HTTPS или localhost/)).toBeTruthy();
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it.each([
    ['mediaDevices is absent', undefined],
    ['getUserMedia is absent', {}],
  ])('explains unsupported browsers when %s', (_description, devices) => {
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: devices });
    renderCamera();
    start();
    expect(screen.getByText('Этот браузер не поддерживает доступ к камере.')).toBeTruthy();
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    expect(startButton().disabled).toBe(true);
  });

  it('releases all tracks after playback fails and allows a fresh successful start', async () => {
    const failedTracks = [track(), track()];
    const nextTracks = [track()];
    getUserMedia.mockResolvedValueOnce(media(failedTracks)).mockResolvedValueOnce(media(nextTracks));
    vi.mocked(HTMLMediaElement.prototype.play).mockRejectedValueOnce(new Error('Playback failed'));
    renderCamera();
    start();
    await screen.findByText('Не удалось включить камеру. Повторите попытку.');
    failedTracks.forEach(item => {
      expect(item.stop).toHaveBeenCalledTimes(1);
      expect(item.onended).toBeNull();
    });
    expect((screen.getByLabelText('Просмотр камеры') as HTMLVideoElement).srcObject).toBeNull();

    start();
    await screen.findByRole('button', { name: 'Выключить камеру' });
    expect(getUserMedia).toHaveBeenCalledTimes(2);
    expect(nextTracks[0].stop).not.toHaveBeenCalled();
    expect(screen.queryByText('Не удалось включить камеру. Повторите попытку.')).toBeNull();
  });

  it('shows a retryable generic error for an unknown camera failure', async () => {
    getUserMedia.mockRejectedValueOnce(new Error('Unknown device failure')).mockResolvedValueOnce(media());
    renderCamera();
    start();
    await screen.findByText('Не удалось включить камеру. Повторите попытку.');
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    start();
    await screen.findByRole('button', { name: 'Выключить камеру' });
    expect(getUserMedia).toHaveBeenCalledTimes(2);
  });

  it('cancels permission acquisition without unmounting and stops the late stream', async () => {
    const cancelledTracks = [track(), track()];
    let resolve!: (stream: MediaStream) => void;
    getUserMedia.mockReturnValueOnce(new Promise<MediaStream>(done => { resolve = done; }));
    renderCamera();
    start();
    fireEvent.click(screen.getByRole('button', { name: 'Отменить запуск камеры' }));
    expect(screen.getByText('Камера выключена.')).toBeTruthy();
    await act(async () => { resolve(media(cancelledTracks)); });
    cancelledTracks.forEach(item => expect(item.stop).toHaveBeenCalledTimes(1));
    expect(screen.getByText('Камера выключена.')).toBeTruthy();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    expect((screen.getByLabelText('Просмотр камеры') as HTMLVideoElement).srcObject).toBeNull();

    const nextTracks = [track()];
    getUserMedia.mockResolvedValueOnce(media(nextTracks));
    start();
    await screen.findByRole('button', { name: 'Выключить камеру' });
    expect(nextTracks[0].stop).not.toHaveBeenCalled();
  });

  it('does not replace or stop a new active stream when a cancelled acquisition resolves later', async () => {
    const cancelledTracks = [track()];
    const currentTracks = [track()];
    const currentStream = media(currentTracks);
    let resolveCancelled!: (stream: MediaStream) => void;
    getUserMedia
      .mockReturnValueOnce(new Promise<MediaStream>(done => { resolveCancelled = done; }))
      .mockResolvedValueOnce(currentStream);
    renderCamera();
    start();
    fireEvent.click(screen.getByRole('button', { name: 'Отменить запуск камеры' }));
    start();
    await screen.findByRole('button', { name: 'Выключить камеру' });

    await act(async () => { resolveCancelled(media(cancelledTracks)); });
    expect(cancelledTracks[0].stop).toHaveBeenCalledTimes(1);
    expect(currentTracks[0].stop).not.toHaveBeenCalled();
    expect((screen.getByLabelText('Просмотр камеры') as HTMLVideoElement).srcObject).toBe(currentStream);
    expect(screen.getByRole('button', { name: 'Выключить камеру' })).toBeTruthy();
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
  });
});
