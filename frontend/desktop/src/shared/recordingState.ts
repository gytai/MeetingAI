/**
 * 录音状态中文映射：界面展示用，避免直接露出英文枚举（纯函数，便于单测）。
 */

import type { RecordingState } from './cleanup'

/** 协议第 7 节录音状态的中文业务文案。 */
const RECORDING_STATE_LABELS: Record<RecordingState, string> = {
  recording: '录音中',
  recorded: '已录制，待同步',
  waiting_meeting: '等待建会同步',
  uploading: '上传中',
  retry_wait: '等待重试',
  auth_paused: '登录态过期，已暂停',
  completed: '上传完成',
  failed: '上传失败',
  aborting: '取消中',
  aborted: '已取消',
  protected: '已保护，需处理',
  cleaned: '本地副本已清理',
}

/**
 * 录音状态转中文文案；未知状态原样返回，不吞信息。
 *
 * @param state 录音状态枚举
 * @returns 中文业务文案
 */
export function recordingStateLabel(state: string): string {
  return RECORDING_STATE_LABELS[state as RecordingState] ?? state
}
