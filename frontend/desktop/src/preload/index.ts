/**
 * Preload：把主进程能力以受控 API 暴露给渲染进程。
 *
 * 渲染进程拿不到 token、Node API 或文件系统；所有网络请求都在主进程完成。
 */

import { contextBridge, ipcRenderer } from 'electron'

import type { DesktopApi } from '../shared/api'

const api: DesktopApi = {
  appInfo: () => ipcRenderer.invoke('app:info'),

  getSettings: () => ipcRenderer.invoke('settings:get'),
  updateSettings: (patch) => ipcRenderer.invoke('settings:update', patch),

  testConnection: (address, prefix = '') => ipcRenderer.invoke('connection:test', address, prefix),
  normalizeServer: (address, prefix = '') => ipcRenderer.invoke('server:normalize', address, prefix),

  getCaptcha: (address, prefix) => ipcRenderer.invoke('auth:captcha', address, prefix),
  login: (input) => ipcRenderer.invoke('auth:login', input),
  restoreSession: () => ipcRenderer.invoke('auth:restore'),
  logout: () => ipcRenderer.invoke('auth:logout'),
  getSession: () => ipcRenderer.invoke('auth:session'),
  getAuthPauseReason: () => ipcRenderer.invoke('auth:pauseReason'),

  listMeetings: (params = {}) => ipcRenderer.invoke('meeting:list', params),
  getMeeting: (meetingId) => ipcRenderer.invoke('meeting:detail', meetingId),
  createMeeting: (input) => ipcRenderer.invoke('meeting:create', input),
  seriesPending: (seriesKey, excludeMeetingId) =>
    ipcRenderer.invoke('meeting:seriesPending', seriesKey, excludeMeetingId),
  updateMeeting: (input) => ipcRenderer.invoke('meeting:update', input),
  pushChannels: () => ipcRenderer.invoke('push:channels'),
  listTranscripts: (meetingId) => ipcRenderer.invoke('meeting:transcripts', meetingId),
  getMinutes: (meetingId) => ipcRenderer.invoke('meeting:minutes', meetingId),
  updateMinutes: (minutesId, input) => ipcRenderer.invoke('minutes:update', minutesId, input),
  pushMinutes: (minutesId, input) => ipcRenderer.invoke('minutes:push', minutesId, input),
  renameSpeaker: (meetingId, input) => ipcRenderer.invoke('transcript:rename', meetingId, input),
  listRecordings: (meetingId) => ipcRenderer.invoke('meeting:recordings', meetingId),

  listActions: (params = {}) => ipcRenderer.invoke('action:list', params),
  updateAction: (action) => ipcRenderer.invoke('action:update', action),

  listLocalMeetings: () => ipcRenderer.invoke('local:list'),
  queueSnapshot: () => ipcRenderer.invoke('queue:snapshot'),
  syncQueue: () => ipcRenderer.invoke('queue:sync'),

  checkFile: (fileName, fileSize, mime) => ipcRenderer.invoke('file:check', fileName, fileSize, mime),

  captureCapabilities: () => ipcRenderer.invoke('recording:capabilities'),
  recordingStatus: () => ipcRenderer.invoke('recording:status'),
  startRecording: (input) => ipcRenderer.invoke('recording:start', input),
  pauseRecording: () => ipcRenderer.invoke('recording:pause'),
  resumeRecording: () => ipcRenderer.invoke('recording:resume'),
  stopRecording: () => ipcRenderer.invoke('recording:stop'),
  cancelRecording: () => ipcRenderer.invoke('recording:cancel'),
  sendMicFrame: (frame) => ipcRenderer.send('recording:frame', frame),

  listLocalRecordings: () => ipcRenderer.invoke('upload:list'),
  uploadSnapshot: () => ipcRenderer.invoke('upload:snapshot'),
  syncUploads: () => ipcRenderer.invoke('upload:sync'),
  retryUpload: (localRecordingId) => ipcRenderer.invoke('upload:retry', localRecordingId),

  reminderStatus: () => ipcRenderer.invoke('reminders:status'),
  refreshReminders: () => ipcRenderer.invoke('reminders:refresh'),
  runReminders: () => ipcRenderer.invoke('reminders:run'),

  cacheStatus: () => ipcRenderer.invoke('cache:status'),
  cleanCache: () => ipcRenderer.invoke('cache:clean'),

  notify: (kind, body) => ipcRenderer.invoke('notify:send', kind, body),
  notifyNetworkOnline: () => ipcRenderer.invoke('net:online'),

  closeToTray: () => ipcRenderer.invoke('window:closeToTray'),
  quitApp: () => ipcRenderer.invoke('window:quit'),

  onAuthExpired: (handler) => {
    const listener = (_event: unknown, payload: { reason: string; server: unknown; account: string }) =>
      handler(payload)
    ipcRenderer.on('auth:expired', listener)
    return () => ipcRenderer.removeListener('auth:expired', listener)
  },
  onCloseRequested: (handler) => {
    const listener = (_event: unknown, payload: { recording: boolean }) => handler(payload)
    ipcRenderer.on('window:close-requested', listener)
    return () => ipcRenderer.removeListener('window:close-requested', listener)
  },
}

contextBridge.exposeInMainWorld('desktop', api)
