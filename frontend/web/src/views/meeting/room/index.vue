<template>
  <div class="meeting-room-shell">
    <!-- 顶部会议控制工具栏 -->
    <header class="room-topbar">
      <div class="topbar-left">
        <el-button
          class="back-btn"
          icon="ArrowLeft"
          @click="handleExitRoom"
        >
          返回会议列表
        </el-button>

        <div class="room-identity">
          <div class="room-title-row">
            <span
              class="ws-dot"
              :class="wsStatus"
              :title="wsStatusLabel"
            />
            <h1 class="room-title">{{ meetingTitle }}</h1>
            <span class="timer-pill">{{ formattedDuration }}</span>
            <el-tag
              :type="serviceDegraded ? 'warning' : providerMode === 'cloud' ? 'success' : 'info'"
              size="small"
              effect="dark"
            >
              {{ serviceDegraded ? '录音留存模式（服务不可达）' : providerModeLabel }}
            </el-tag>
            <el-button
              size="small"
              plain
              class="rec-drawer-btn"
              @click="openRecordingsDrawer"
            >
              已存录音 ({{ recordingCount }}段)
            </el-button>
          </div>
          <div class="room-sub-row">
            <span>唤醒词：<b>{{ wakeWord }}</b></span>
            <span>·</span>
            <span>{{ wsStatusLabel }}</span>
            <span v-if="micActive">· 麦克风音量 {{ Math.round(micRms * 100) }}%</span>
          </div>
        </div>
      </div>

      <div class="topbar-right">
        <!-- 插话策略即时切换 -->
        <el-select
          v-model="interjectMode"
          size="small"
          style="width: 145px"
          @change="handleInterjectModeChange"
        >
          <el-option
            label="关闭主动提醒"
            value="0"
          />
          <el-option
            label="仅弹窗举手"
            value="1"
          />
          <el-option
            label="允许主动语音插话"
            value="2"
          />
        </el-select>

        <!-- 麦克风实时开关 + RMS 指示 -->
        <el-button
          :type="micActive ? 'danger' : 'primary'"
          size="small"
          icon="Microphone"
          @click="toggleMicrophone"
        >
          {{
            micActive
              ? serviceDegraded
                ? '停止录音并保存本段'
                : '关闭麦克风（实时转写并录音中）'
              : serviceDegraded
                ? '开始在线录音留存'
                : '开启麦克风'
          }}
          <span
            v-if="micActive"
            class="rms-meter"
          >
            <span
              class="rms-fill"
              :style="{ width: `${Math.min(100, Math.round(micRms * 320))}%` }"
            />
          </span>
        </el-button>

        <!-- 录音分段保存按钮（开麦中可随时切分存为多段） -->
        <el-button
          v-if="micActive"
          size="small"
          type="info"
          plain
          @click="handleSaveRecordingSegment"
        >
          保存本段并续录
        </el-button>

        <!-- 立即巡检挑错 -->
        <el-button
          size="small"
          type="warning"
          plain
          icon="Aim"
          @click="triggerSlowBrainCheck"
        >
          立即巡检挑错
        </el-button>

        <!-- 结束会议并生成纪要 -->
        <el-button
          size="small"
          type="success"
          icon="Finished"
          :loading="endingMeeting"
          @click="handleEndMeeting"
        >
          {{ serviceDegraded ? '结束会议并保存录音' : '结束会议并生成纪要' }}
        </el-button>
      </div>
    </header>

    <!-- 语音/大模型服务不可达时的在线录音留存提醒条 -->
    <div
      v-if="serviceDegraded"
      class="degraded-banner"
    >
      <div class="degraded-banner-left">
        <span class="degraded-pill">离线录音留存模式</span>
        <span class="degraded-text">
          当前{{ !asrAvailable ? '语音识别服务' : '' }}{{ !asrAvailable && !llmAvailable ? '与' : '' }}{{ !llmAvailable ? '大模型服务' : '' }}不可达
          <template v-if="serviceStatusReason">（{{ serviceStatusReason }}）</template>。
          您仍可正常点击「开始在线录音留存」分段存储多段原声，待服务恢复后再手动点击「重新转写并汇总」。
        </span>
      </div>
      <div class="degraded-banner-actions">
        <el-button
          size="small"
          type="warning"
          plain
          @click="handleRecheckServiceHealth"
        >
          重新检测服务
        </el-button>
        <el-button
          size="small"
          type="primary"
          plain
          @click="openRecordingsDrawer"
        >
          管理已存录音 ({{ recordingCount }})
        </el-button>
      </div>
    </div>

    <!-- 主体双栏工作台 -->
    <main class="room-main">
      <!-- 左/中核心舞台与逐字稿区 -->
      <section class="center-column">
        <!-- 上半部：2D 数字人舞台 + 急停打断条 + 滚动摘要 -->
        <div class="avatar-hero-card">
          <XiaoMeiAvatar
            :state="avatarState"
            :mic-active="micActive"
            :lip-sync-level="lipSyncLevel"
            :emotion="avatarEmotion"
            :speaking-subtitle="speakingSubtitle"
            :alert-title="alertTitle"
            :followup-remain-sec="followupRemainSec"
            renderer-mode="2d_svg"
          />

          <!-- 播报态急停 Barge-in 横幅 -->
          <transition name="barge-pop">
            <div
              v-if="avatarState === 'speaking' || isPlayingAudio"
              class="barge-in-bar"
            >
              <div class="barge-info">
                <span class="barge-pulse" />
                <span>
                  小美正在语音播报（已播约 <b>{{ spokenCharIndex }}</b> 字），说“小美停一下”或点击按钮可立即停止
                </span>
              </div>
              <el-button
                type="danger"
                size="default"
                class="barge-stop-btn"
                @click="triggerInterrupt('button_barge_in')"
              >
                ⚡ 一键停止播报 (Esc)
              </el-button>
            </div>
          </transition>

          <!-- 可折叠《实时滚动摘要》条 -->
          <div class="rolling-summary-box">
            <div
              class="rolling-summary-head"
              @click="summaryExpanded = !summaryExpanded"
            >
              <div class="summary-head-left">
                <span class="summary-badge">实时滚动摘要</span>
                <span class="summary-preview">
                  {{
                    rollingSummary
                      ? summaryExpanded
                        ? '慢思考脑持续压缩更新中'
                        : rollingSummary
                      : '等待讨论深入后由慢思考脑自动生成阶段摘要...'
                  }}
                </span>
              </div>
              <span class="summary-toggle">{{ summaryExpanded ? '收起' : '展开' }}</span>
            </div>
            <div
              v-if="summaryExpanded && rollingSummary"
              class="rolling-summary-body"
            >
              {{ rollingSummary }}
            </div>
          </div>
        </div>

        <!-- 下半部：实时逐字稿流 + 真实麦克风采集状态条 -->
        <div class="transcript-card">
          <div class="card-head">
            <div class="card-head-left">
              <span class="card-title">实时逐字稿流</span>
              <span class="count-pill">{{ transcripts.length }} 条定稿</span>
              <span
                v-if="interimText"
                class="interim-badge"
              >
                正在实时识别...
              </span>
            </div>
            <div class="card-head-right">
              <el-checkbox
                :model-value="autoScrollTranscript"
                size="small"
                @update:model-value="(val) => { autoScrollTranscript = Boolean(val) }"
              >
                自动滚底
              </el-checkbox>
            </div>
          </div>

          <!-- 说话人筛选与统计栏 -->
          <div
            v-if="speakerStats.length > 0"
            class="speaker-filter-bar"
          >
            <div class="speaker-filter-chips">
              <button
                type="button"
                class="filter-chip"
                :class="{ active: activeSpeakerFilter === 'ALL' }"
                @click="activeSpeakerFilter = 'ALL'"
              >
                全部 ({{ transcripts.length }})
              </button>
              <button
                v-for="spk in speakerStats"
                :key="spk.name"
                type="button"
                class="filter-chip"
                :class="{ active: activeSpeakerFilter === spk.name }"
                :style="
                  activeSpeakerFilter === spk.name
                    ? {
                        backgroundColor: speakerColor(spk.name).bg,
                        color: speakerColor(spk.name).fg,
                        borderColor: speakerColor(spk.name).fg,
                      }
                    : undefined
                "
                @click="toggleSpeakerFilter(spk.name)"
              >
                <span
                  class="filter-dot"
                  :style="{ backgroundColor: speakerColor(spk.name).fg }"
                />
                <span>{{ spk.name }}</span>
                <span class="filter-count">{{ spk.count }}</span>
              </button>
            </div>
            <span class="speaker-rename-hint">点击说话人标签可重命名</span>
          </div>

          <div
            ref="transcriptScrollRef"
            class="transcript-stream"
          >
            <div
              v-if="groupedTranscripts.length === 0 && !showInterimRow"
              class="stream-empty"
            >
              {{
                activeSpeakerFilter !== 'ALL'
                  ? `当前筛选「${activeSpeakerFilter}」暂无发言记录`
                  : micActive
                    ? '麦克风已开启，正在实时收音识别中，请直接开口讲话...'
                    : '尚未开启麦克风。请点击顶部或下方「开启麦克风」按钮，开口讲话即可实时上屏转写。'
              }}
            </div>

            <div
              v-for="group in groupedTranscripts"
              :key="group.key"
              class="transcript-group"
              :style="{
                borderLeftColor: speakerColor(group.speakerLabel).fg,
                backgroundColor: speakerColor(group.speakerLabel).softBg,
              }"
            >
              <div class="group-header">
                <span
                  class="speaker-avatar"
                  :style="{
                    backgroundColor: speakerColor(group.speakerLabel).fg,
                  }"
                >
                  {{ speakerInitial(group.speakerLabel) }}
                </span>
                <button
                  type="button"
                  class="speaker-chip is-clickable"
                  title="点击重命名该说话人（同步更新历史及后续发言）"
                  :style="{
                    backgroundColor: speakerColor(group.speakerLabel).bg,
                    color: speakerColor(group.speakerLabel).fg,
                  }"
                  @click="handleRenameSpeaker(group.speakerLabel)"
                >
                  {{ group.speakerLabel }}
                </button>
                <span class="group-time">{{ formatUtteranceTime(group.startMsRaw) }}</span>
              </div>
              <div class="group-lines">
                <div
                  v-for="para in group.paragraphs"
                  :key="para.key"
                  class="transcript-line"
                >
                  <span
                    class="ts-time"
                    :title="paraTimeTitle(para)"
                  >{{ formatUtteranceTime(para.entryStartMsList[0]) }}</span>
                  <span class="ts-content">
                    {{ para.content }}
                    <!-- 合并段内其余各句的开口时刻以次行独立可见，避免主行重复堆叠 -->
                    <span
                      v-if="para.entryStartMsList.length > 1"
                      class="ts-subtimes"
                    >{{
                      para.entryStartMsList
                        .slice(1)
                        .map((t) => formatUtteranceTime(t))
                        .filter(Boolean)
                        .join(' · ')
                    }}</span>
                  </span>
                </div>
              </div>
            </div>

            <!-- 临时识别句 -->
            <div
              v-if="showInterimRow"
              class="transcript-row is-interim"
            >
              <span class="ts-time">{{
                interimStartMs !== null ? formatUtteranceTime(interimStartMs) : '实时'
              }}</span>
              <span
                v-if="interimStartMs !== null"
                class="ts-live-tag"
              >实时</span>
              <span
                class="speaker-chip is-interim-chip"
                :style="
                  interimSpeaker
                    ? {
                        backgroundColor: speakerColor(interimSpeaker).bg,
                        color: speakerColor(interimSpeaker).fg,
                      }
                    : undefined
                "
              >
                {{ interimSpeaker || '识别中' }}
              </span>
              <span class="ts-content">{{ interimText }}</span>
            </div>
          </div>

          <!-- 底部真实麦克风采集状态条（含设备切换与实时推流状态） -->
          <div class="sim-input-bar mic-status-bar">
            <div class="mic-bar-left">
              <span
                class="ws-dot"
                :class="micActive ? 'connected' : 'disconnected'"
              />
              <el-select
                v-if="audioInputDevices.length > 0"
                v-model="selectedMicDeviceId"
                size="small"
                style="width: 195px"
                placeholder="选择麦克风设备"
                @change="handleMicDeviceChange"
              >
                <el-option
                  v-for="dev in audioInputDevices"
                  :key="dev.deviceId"
                  :label="dev.label || `麦克风 (${dev.deviceId.slice(0, 6)})`"
                  :value="dev.deviceId"
                />
              </el-select>
              <span
                v-if="micActive"
                class="mic-telemetry"
              >
                16kHz 推流中 · 音量 <b>{{ Math.round(micRms * 100) }}%</b> · 已发 {{ micFramesSent }} 帧
              </span>
              <span v-else>
                点击右侧开启麦克风，实时转写并支持“{{ wakeWord }}”语音唤醒
              </span>
            </div>
            <el-button
              :type="micActive ? 'danger' : 'primary'"
              icon="Microphone"
              @click="toggleMicrophone"
            >
              {{ micActive ? '停止收音' : '开启麦克风' }}
            </el-button>
          </div>
        </div>
      </section>

      <!-- 右侧双 Tab 交互区 -->
      <aside class="right-column">
        <div class="right-tabs-header">
          <button
            type="button"
            class="tab-btn"
            :class="{ active: activeRightTab === 'insights' }"
            @click="activeRightTab = 'insights'"
          >
            <span>慢脑挑错提醒</span>
            <span
              v-if="pendingInsightCount > 0"
              class="tab-badge danger"
            >
              {{ pendingInsightCount }}
            </span>
          </button>
          <button
            type="button"
            class="tab-btn"
            :class="{ active: activeRightTab === 'qa' }"
            @click="showQaTab"
          >
            <span>小美快对话</span>
            <span
              v-if="qaMessages.length > 0"
              class="tab-badge info"
            >
              {{ qaMessages.length }}
            </span>
          </button>
        </div>

        <!-- Tab 1：慢脑挑错提醒 -->
        <div
          v-show="activeRightTab === 'insights'"
          class="tab-pane insights-pane"
        >
          <div
            v-if="insights.length === 0"
            class="pane-empty"
          >
            慢思考脑正在后台对照会前预设规则持续巡检。<br />
            当检测到预算超支、排期冲突或逻辑漏洞时，将在此推送预警卡片。
          </div>

          <div
            v-else
            class="insight-list"
          >
            <article
              v-for="ins in insights"
              :key="ins.insightId"
              class="insight-card"
              :class="[
                ins.severity >= 8 ? 'sev-high' : ins.severity >= 6 ? 'sev-mid' : 'sev-low',
                ins.userFeedback === '1' ? 'is-accepted' : ins.userFeedback === '2' ? 'is-ignored' : '',
              ]"
            >
              <div class="insight-head">
                <div class="insight-tags">
                  <span
                    class="sev-badge"
                    :class="ins.severity >= 8 ? 'high' : ins.severity >= 6 ? 'mid' : 'low'"
                  >
                    严重度 {{ ins.severity }}/10
                  </span>
                  <el-tag
                    size="small"
                    :type="categoryTagType(ins.category)"
                    effect="light"
                  >
                    {{ categoryLabel(ins.category) }}
                  </el-tag>
                  <el-tag
                    v-if="ins.notifyType === '2'"
                    size="small"
                    type="danger"
                    effect="plain"
                  >
                    语音插话
                  </el-tag>
                </div>
                <span class="insight-time">{{ formatShortClock(ins.createTime) }}</span>
              </div>

              <h4 class="insight-title">{{ ins.title }}</h4>

              <blockquote
                v-if="ins.triggerQuote"
                class="insight-quote"
              >
                原话摘录：“{{ ins.triggerQuote }}”
              </blockquote>

              <p class="insight-content">{{ ins.content }}</p>

              <div
                v-if="ins.spokenScript"
                class="insight-script"
              >
                <span class="script-tag">口播提示</span>
                <span>{{ ins.spokenScript }}</span>
              </div>

              <div class="insight-footer">
                <span
                  v-if="ins.userFeedback === '1'"
                  class="fb-status accepted"
                >
                  ✓ 已采纳并纳入会议纪要
                </span>
                <span
                  v-else-if="ins.userFeedback === '2'"
                  class="fb-status ignored"
                >
                  已忽略该提醒
                </span>
                <div
                  v-else
                  class="fb-actions"
                >
                  <el-button
                    type="success"
                    size="small"
                    plain
                    @click="handleInsightFeedback(ins, '1')"
                  >
                    采纳建议
                  </el-button>
                  <el-button
                    size="small"
                    plain
                    @click="handleInsightFeedback(ins, '2')"
                  >
                    忽略
                  </el-button>
                </div>
              </div>
            </article>
          </div>
        </div>

        <!-- Tab 2：小美快对话 -->
        <div
          v-show="activeRightTab === 'qa'"
          class="tab-pane qa-pane"
        >
          <div class="qa-quick-bar">
            <el-button
              size="small"
              plain
              type="primary"
              @click="sendQuickQuery('帮我总结刚才 5 分钟的重点讨论', 'summary_5min')"
            >
              总结刚才 5 分钟
            </el-button>
            <el-button
              size="small"
              plain
              type="warning"
              @click="sendQuickQuery('帮我检查当前方案存在哪些预算或排期风险？', 'check_risks')"
            >
              检查当前风险
            </el-button>
          </div>

          <div
            ref="qaScrollRef"
            class="qa-stream"
          >
            <div
              v-if="qaMessages.length === 0"
              class="pane-empty"
            >
              喊出「{{ wakeWord }}」或在下方打字提问，小美会边回答边播报。
            </div>

            <div
              v-for="msg in qaMessages"
              :key="msg.turnId"
              class="qa-turn-block"
            >
              <div class="qa-bubble user">
                <div class="bubble-meta">
                  <span>{{ msg.askerLabel || '参会人' }}</span>
                </div>
                <div class="bubble-body">{{ msg.question }}</div>
              </div>

              <div class="qa-bubble assistant">
                <div class="bubble-meta">
                  <span class="xm-name">小美同学</span>
                  <span
                    v-if="msg.firstTokenMs"
                    class="latency-tag"
                  >
                    首字 {{ msg.firstTokenMs }}ms
                  </span>
                  <span
                    v-if="msg.streaming && msg.displayAnswer"
                    class="streaming-tag"
                  >
                    回答中...
                  </span>
                </div>

                <div
                  v-if="msg.displayAnswer || !msg.wasInterrupted"
                  class="bubble-body"
                >
                  {{
                    msg.displayAnswer ||
                    (msg.streaming ? '正在思考...' : msg.stopReason || '暂无回复')
                  }}
                </div>

                <div
                  v-if="msg.wasInterrupted"
                  class="interrupted-banner"
                >
                  ⚡ 已在播报至第 {{ msg.interruptedCharIdx ?? msg.displayAnswer.length }} 字处被语音打断
                  <span v-if="msg.discardedChars && msg.discardedChars > 0">
                    （已截断未播 {{ msg.discardedChars }} 字）
                  </span>
                </div>
              </div>
            </div>
          </div>

          <div class="qa-input-bar">
            <el-input
              v-model="qaInputText"
              placeholder="向小美提问，例如：刚才预算定了多少？"
              clearable
              @keyup.enter="sendTextQuery()"
            />
            <el-button
              type="primary"
              icon="ChatDotRound"
              @click="sendTextQuery()"
            >
              提问
            </el-button>
          </div>
        </div>
      </aside>
    </main>

    <!-- 本场会议已保存的多段录音管理抽屉 -->
    <el-drawer
      v-model="recordingsDrawerOpen"
      title="本场已保存录音段"
      size="440px"
      append-to-body
    >
      <div class="drawer-rec-body">
        <div class="drawer-rec-head">
          <span>共 {{ savedRecordings.length }} 段录音（{{ pendingRecordingCount }} 段待转写）</span>
          <el-button
            size="small"
            type="primary"
            plain
            @click="roomImportOpen = true"
          >
            导入离线录音
          </el-button>
        </div>

        <div
          v-if="savedRecordings.length === 0"
          class="drawer-rec-empty"
        >
          暂未保存录音段。开启麦克风录音后，点击「保存本段并续录」或关闭麦克风时将自动留存原声。
        </div>

        <div
          v-else
          class="drawer-rec-list"
        >
          <div
            v-for="(rec, idx) in savedRecordings"
            :key="rec.recordingId"
            class="drawer-rec-card"
          >
            <div class="drawer-rec-row">
              <div class="drawer-rec-info">
                <span class="drawer-rec-idx">#{{ idx + 1 }}</span>
                <span class="drawer-rec-title">{{ rec.title || rec.fileName }}</span>
              </div>
              <el-tag
                size="small"
                :type="rec.transcribeStatus === 'completed' ? 'success' : rec.transcribeStatus === 'failed' ? 'danger' : 'warning'"
              >
                {{
                  rec.transcribeStatus === 'completed'
                    ? '已转写'
                    : rec.transcribeStatus === 'failed'
                      ? '失败'
                      : '待转写'
                }}
              </el-tag>
            </div>
            <div class="drawer-rec-meta">
              <span>{{ rec.sourceType === 'offline_import' ? '离线导入' : '在线录音' }}</span>
              <span>·</span>
              <span>{{ formatRecDuration(rec.durationMs) }}</span>
              <span>·</span>
              <span>{{ formatRecBytes(rec.fileSize) }}</span>
            </div>
            <div class="drawer-rec-ops">
              <el-button
                size="small"
                link
                type="primary"
                @click="toggleDrawerAudio(rec)"
              >
                {{ drawerPlayingId === rec.recordingId ? '收起试听' : '试听原声' }}
              </el-button>
              <el-button
                size="small"
                link
                type="danger"
                @click="handleDeleteDrawerRecording(rec)"
              >
                删除
              </el-button>
            </div>
            <audio
              v-if="drawerPlayingId === rec.recordingId && drawerAudioUrls[rec.recordingId]"
              :src="drawerAudioUrls[rec.recordingId]"
              controls
              autoplay
              class="drawer-audio-player"
            />
          </div>
        </div>
      </div>
    </el-drawer>

    <ImportRecordingDialog
      v-model="roomImportOpen"
      :meeting-id="meetingId"
      :meeting-name="meetingTitle"
      @imported="refreshRoomRecordings"
    />
  </div>
</template>

<script setup lang="ts" name="MeetingRoom">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useTemplateRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, ElNotification } from 'element-plus'
import modal from '@/plugins/modal'
import XiaoMeiAvatar from '@/components/MeetingAvatar/XiaoMeiAvatar.vue'
import {
  buildMeetingWsUrl,
  deleteMeetingRecording,
  endMeeting,
  feedbackInsight,
  fetchMeetingRecordingBlob,
  getMeeting,
  listMeetingInsights,
  listMeetingQaLogs,
  listMeetingRecordings,
  listMeetingTranscripts,
  startMeeting,
  unwrapListResponse,
  type AvatarState,
  type InsightFeedback,
  type InsightItem,
  type InterjectMode,
  type MeetingRecordingItem,
  type TranscriptItem,
  type WsAvatarStatePayload,
  type WsErrorPayload,
  type WsInsightVoiceConfirmedPayload,
  type WsInterruptedAckPayload,
  type WsProactiveInsightPayload,
  type WsQaDeltaPayload,
  type WsQaDonePayload,
  type WsQaStartedPayload,
  type WsRecordingSavedPayload,
  type WsRollingSummaryPayload,
  type WsServerEnvelope,
  type WsServiceStatusPayload,
  type WsSessionReadyPayload,
  type WsSpeakerRenamedPayload,
  type WsTranscriptUpdatePayload,
  type WsTtsAudioPayload,
  type WsTtsStopPayload,
} from '@/api/meeting'
import {
  createWebRtcAecTtsPlayer,
  type WebRtcAecTtsPlayer,
} from '@/utils/webrtcTtsPlayer'
import {
  buildSpeakerParagraphGroups,
  type TranscriptParagraph,
  type TranscriptSpeakerParagraphGroup,
} from '@/utils/transcriptParagraphs'
import ImportRecordingDialog from '../components/ImportRecordingDialog.vue'

interface QaDisplayItem {
  turnId: string
  askerLabel: string
  question: string
  displayAnswer: string
  fullAnswer: string
  wasInterrupted: boolean
  interruptedCharIdx?: number
  discardedChars?: number
  firstTokenMs?: number
  streaming: boolean
  stopReason?: string
  startedAt?: number
}

interface SpeechRecognitionAlternativeLike {
  transcript: string
}

interface SpeechRecognitionResultLike {
  isFinal: boolean
  0: SpeechRecognitionAlternativeLike
}

interface SpeechRecognitionEventLike {
  resultIndex: number
  results: {
    length: number
    [index: number]: SpeechRecognitionResultLike
  }
}

interface SpeechRecognitionLike {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null
  onerror: ((ev: { error?: string }) => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
}

interface WakeLockSentinelLike {
  release: () => Promise<void>
}

const route = useRoute()
const router = useRouter()
const transcriptScrollRef = useTemplateRef<HTMLDivElement>('transcriptScrollRef')
const qaScrollRef = useTemplateRef<HTMLDivElement>('qaScrollRef')

const meetingId = computed(() => Number(route.params.meetingId || 0))
const meetingTitle = ref('加载会议中...')
const wakeWord = ref('小美同学')
const interjectMode = ref<InterjectMode>('2')
const providerMode = ref('cloud')
const rollingSummary = ref('')
const summaryExpanded = ref(false)
const endingMeeting = ref(false)

// 服务可达状态 & 多段录音留存态
const asrAvailable = ref(true)
const llmAvailable = ref(true)
const serviceStatusReason = ref('')
const recordingCount = ref(0)
const pendingRecordingCount = ref(0)
const recordingsDrawerOpen = ref(false)
const roomImportOpen = ref(false)
const savedRecordings = ref<MeetingRecordingItem[]>([])
const drawerPlayingId = ref<number | null>(null)
const drawerAudioUrls = ref<Record<number, string>>({})

const serviceDegraded = computed(() => !asrAvailable.value || !llmAvailable.value)

// WebSocket 状态
const wsStatus = ref<'connecting' | 'connected' | 'disconnected'>('connecting')
let ws: WebSocket | null = null
let pingTimer: number | null = null
let reconnectTimer: number | null = null
let reconnectAttempts = 0
let unmounted = false

// 会议计时器
const elapsedSeconds = ref(0)
let durationTimer: number | null = null

/**
 * 会议真实开始时间（本地毫秒时间戳），作为每句转写绝对时刻的基准。
 * 来源：REST 详情 m.startTime 或 WS SESSION_READY.startTime（进入中时 REST 可能为空）。
 * 为 null 时显示层回退相对进度时间，不伪造绝对时刻。
 */
const meetingStartEpochMs = ref<number | null>(null)

// 2D 数字人状态
const avatarState = ref<AvatarState>('listening')
const avatarEmotion = ref('friendly')
const lipSyncLevel = ref(0)
const speakingSubtitle = ref('')
const alertTitle = ref('')
const followupRemainSec = ref(0)
let followupCountdownTimer: number | null = null

// 实时逐字稿
/**
 * 房间内转写条目：startMs/endMs 允许为 null——服务端未给时间时不伪造，
 * 显示层据此回退相对时间；分组/合并逻辑内部仍用数值兜底。
 */
type RoomTranscriptItem = Omit<TranscriptItem, 'startMs' | 'endMs'> & {
  startMs: number | null
  endMs: number | null
}
const transcripts = ref<RoomTranscriptItem[]>([])
const interimText = ref('')
const interimSpeaker = ref('')
// 临时字幕的开口偏移（相对会议开始）；无有效 startMs 时为 null，仅显示“实时”
const interimStartMs = ref<number | null>(null)
const autoScrollTranscript = ref(true)
const selectedSpeaker = ref('参会人')
const activeSpeakerFilter = ref<string>('ALL')

// 右侧 Tab：慢脑洞察 & 快对话
const activeRightTab = ref<'insights' | 'qa'>('insights')
const insights = ref<InsightItem[]>([])
const qaMessages = ref<QaDisplayItem[]>([])
const qaInputText = ref('')

// TTS 音频播放 & Barge-in 打断引擎状态
const isPlayingAudio = ref(false)
const spokenCharIndex = ref(0)
let activeTurnId = ''
let turnPlayStartMs = 0
let ttsQueue: WsTtsAudioPayload[] = []
let currentAudioEl: HTMLAudioElement | null = null
const preloadedTtsAudio = new Map<WsTtsAudioPayload, HTMLAudioElement>()
let ttsAudioCtx: AudioContext | null = null
let webrtcTtsPlayer: WebRtcAecTtsPlayer | null = null
let lipTimerId: number | null = null
let audioRafId: number | null = null
let activePlaybackToken = 0
const stoppedTurnIds = new Set<string>()
let currentTurnReceivedEnd = false

// 麦克风 16kHz PCM 采集与 WakeLock（已停用纯音量误触打断，改由 WebRTC AEC + 后端语义打断保障）
const micActive = ref(false)
const micRms = ref(0)
const micFramesSent = ref(0)
const audioInputDevices = ref<MediaDeviceInfo[]>([])
const selectedMicDeviceId = ref('')
let micStream: MediaStream | null = null
let micAudioCtx: AudioContext | null = null
let micAnalyser: AnalyserNode | null = null
let micProcessor: ScriptProcessorNode | null = null
let micMuteGain: GainNode | null = null
let micMonitorRafId: number | null = null
let wakeLockSentinel: WakeLockSentinelLike | null = null

const wsStatusLabel = computed(() => {
  if (wsStatus.value === 'connected') return '实时双脑已连接'
  if (wsStatus.value === 'connecting') return '连接中...'
  return '连接已断开（自动重连中）'
})

const providerModeLabel = computed(() =>
  providerMode.value === 'cloud' ? '云端实时引擎' : '未配置云端密钥'
)

const pendingInsightCount = computed(
  () => insights.value.filter((i) => i.userFeedback === '0').length
)

const formattedDuration = computed(() => {
  const sec = elapsedSeconds.value
  const h = String(Math.floor(sec / 3600)).padStart(2, '0')
  const m = String(Math.floor((sec % 3600) / 60)).padStart(2, '0')
  const s = String(sec % 60).padStart(2, '0')
  return `${h}:${m}:${s}`
})

const SPEAKER_PALETTE = [
  { bg: '#E0F2FE', fg: '#0369A1', softBg: '#F8FBFF' },
  { bg: '#DCFCE7', fg: '#15803D', softBg: '#F7FDF9' },
  { bg: '#FEF3C7', fg: '#B45309', softBg: '#FFFDF5' },
  { bg: '#FCE7F3', fg: '#BE185D', softBg: '#FFF7FB' },
  { bg: '#E0E7FF', fg: '#3730A3', softBg: '#F8F9FF' },
  { bg: '#CCFBF1', fg: '#0F766E', softBg: '#F5FDFC' },
  { bg: '#FFEDD5', fg: '#C2410C', softBg: '#FFF9F5' },
  { bg: '#F3E8FF', fg: '#7E22CE', softBg: '#FBF8FF' },
]

function speakerColor(name: string) {
  const numMatch = (name || '').match(/(\d+)$/)
  if (numMatch) {
    const idx = Math.max(0, parseInt(numMatch[1], 10) - 1)
    return SPEAKER_PALETTE[idx % SPEAKER_PALETTE.length]
  }
  let hash = 0
  for (let i = 0; i < name.length; i++) {
    hash = (hash * 31 + name.charCodeAt(i)) | 0
  }
  return SPEAKER_PALETTE[Math.abs(hash) % SPEAKER_PALETTE.length]
}

function speakerInitial(name: string): string {
  const clean = (name || '').trim()
  if (!clean) return '?'
  const numMatch = clean.match(/^说话人\s*(\d+)$/)
  if (numMatch) return numMatch[1]
  return clean.slice(0, 1)
}

const speakerStats = computed(() => {
  const counts = new Map<string, number>()
  for (const item of transcripts.value) {
    const label = item.speakerLabel || '说话人 1'
    counts.set(label, (counts.get(label) || 0) + 1)
  }
  return Array.from(counts.entries()).map(([name, count]) => ({ name, count }))
})

const groupedTranscripts = computed<TranscriptSpeakerParagraphGroup[]>(() => {
  const filtered =
    activeSpeakerFilter.value === 'ALL'
      ? transcripts.value
      : transcripts.value.filter(
          (item) => (item.speakerLabel || '说话人 1') === activeSpeakerFilter.value
        )

  return buildSpeakerParagraphGroups(filtered)
})

const showInterimRow = computed(() => {
  if (!interimText.value) return false
  if (activeSpeakerFilter.value === 'ALL') return true
  return !interimSpeaker.value || interimSpeaker.value === activeSpeakerFilter.value
})

function toggleSpeakerFilter(name: string) {
  activeSpeakerFilter.value = activeSpeakerFilter.value === name ? 'ALL' : name
}

async function handleRenameSpeaker(oldName: string) {
  try {
    const { value } = await ElMessageBox.prompt(
      '请输入该说话人的名称，确认后将同步更新本场会议历史及后续发言：',
      `重命名「${oldName}」`,
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        inputValue: oldName,
        inputValidator: (val) => {
          const trimmed = (val || '').trim()
          if (!trimmed) return '说话人名称不能为空'
          if (trimmed.length > 32) return '名称不能超过 32 个字'
          return true
        },
      }
    )
    const newName = value.trim()
    if (!newName || newName === oldName) return
    if (
      sendWsMessage('CONTROL', {
        action: 'rename_speaker',
        oldSpeaker: oldName,
        newSpeaker: newName,
      })
    ) {
      ElMessage.success(`已将「${oldName}」重命名为「${newName}」`)
    }
  } catch {
    // 用户取消
  }
}

function formatMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor((ms || 0) / 1000))
  const m = String(Math.floor(totalSec / 60)).padStart(2, '0')
  const s = String(totalSec % 60).padStart(2, '0')
  return `${m}:${s}`
}

/** 将毫秒时间戳按项目时区（浏览器本地时区）格式化为 HH:mm:ss；跨天自然进位，超过一小时不截断。 */
function formatClockTime(epochMs: number): string {
  const dt = new Date(epochMs)
  const hh = String(dt.getHours()).padStart(2, '0')
  const mm = String(dt.getMinutes()).padStart(2, '0')
  const ss = String(dt.getSeconds()).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
}

/**
 * 单句转写的实际开口时刻：会议开始时间 + 相对偏移，按项目时区显示 HH:mm:ss。
 * 缺偏移返回空串（不伪造）；缺会议开始时间（离线导入等）回退相对进度时间。
 * 0 是有效偏移，不做真值判断。
 */
function formatUtteranceTime(startMs: number | null | undefined): string {
  if (typeof startMs !== 'number' || !Number.isFinite(startMs)) return ''
  const base = meetingStartEpochMs.value
  if (base === null) return formatMs(startMs)
  return formatClockTime(base + startMs)
}

/** 合并段内逐条开口时刻的悬浮提示：每条转写的时间独立可见，避免主行重复堆叠。 */
function paraTimeTitle(para: TranscriptParagraph): string {
  return para.entryStartMsList
    .map((t, i) => `第 ${i + 1} 句 ${formatUtteranceTime(t) || '无时间'}`)
    .join(' · ')
}

function formatShortClock(iso?: string | null): string {
  if (!iso) return '刚刚'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return ''
  return `${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}:${String(dt.getSeconds()).padStart(2, '0')}`
}

function categoryLabel(cat: string): string {
  const map: Record<string, string> = {
    logic_conflict: '逻辑冲突',
    data_anomaly: '数据异常',
    schedule_conflict: '排期冲突',
    missing_risk: '遗漏风险',
    rule_violation: '违背预设规则',
    factual_error: '常识/事实错误',
    summary: '阶段摘要',
  }
  return map[cat] ?? cat
}

function categoryTagType(cat: string): 'danger' | 'warning' | 'primary' | 'info' {
  if (
    cat === 'data_anomaly' ||
    cat === 'rule_violation' ||
    cat === 'logic_conflict' ||
    cat === 'factual_error'
  ) {
    return 'danger'
  }
  if (cat === 'schedule_conflict' || cat === 'missing_risk') {
    return 'warning'
  }
  return 'primary'
}

function normalizeAvatarState(raw?: string): AvatarState {
  const lower = (raw || 'listening').toLowerCase()
  if (
    lower === 'listening' ||
    lower === 'thinking' ||
    lower === 'speaking' ||
    lower === 'alert' ||
    lower === 'followup'
  ) {
    return lower
  }
  return 'listening'
}

function scrollTranscriptToBottom() {
  if (!autoScrollTranscript.value) return
  nextTick(() => {
    const el = transcriptScrollRef.value
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  })
}

function scrollQaToBottom() {
  nextTick(() => {
    const el = qaScrollRef.value
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  })
}

function showQaTab() {
  activeRightTab.value = 'qa'
  // 在提醒页收到的回复仍会更新，但隐藏的问答列表没有可滚动高度。
  scrollQaToBottom()
}

function startFollowupCountdown(seconds: number) {
  if (followupCountdownTimer !== null) {
    window.clearInterval(followupCountdownTimer)
    followupCountdownTimer = null
  }
  followupRemainSec.value = Math.max(0, Math.round(seconds))
  if (followupRemainSec.value <= 0) return

  followupCountdownTimer = window.setInterval(() => {
    if (followupRemainSec.value <= 1) {
      followupRemainSec.value = 0
      if (followupCountdownTimer !== null) {
        window.clearInterval(followupCountdownTimer)
        followupCountdownTimer = null
      }
      if (avatarState.value === 'followup') {
        avatarState.value = 'listening'
      }
    } else {
      followupRemainSec.value -= 1
    }
  }, 1000)
}

/* ==================== WebSocket 发送与连接 ==================== */

function makeRequestId(): string {
  return `req_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

function sendWsMessage(
  type: 'AUDIO_CHUNK' | 'SIMULATE_SPEECH' | 'TEXT_QUERY' | 'INTERRUPT' | 'CONTROL' | 'PING',
  payload: Record<string, unknown>
): boolean {
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    if (type !== 'PING' && type !== 'AUDIO_CHUNK') {
      ElMessage.warning('实时连接尚未就绪，正在重连...')
    }
    return false
  }
  ws.send(
    JSON.stringify({
      type,
      requestId: makeRequestId(),
      payload,
    })
  )
  return true
}

function connectWebSocket() {
  if (unmounted || !meetingId.value) return
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return
  }

  wsStatus.value = 'connecting'
  const url = buildMeetingWsUrl(meetingId.value)
  const socket = new WebSocket(url)
  ws = socket

  socket.onopen = () => {
    wsStatus.value = 'connected'
    reconnectAttempts = 0
    if (pingTimer !== null) window.clearInterval(pingTimer)
    pingTimer = window.setInterval(() => {
      sendWsMessage('PING', { ts: Date.now() })
    }, 20000)
  }

  socket.onmessage = (event: MessageEvent) => {
    if (typeof event.data !== 'string') return
    try {
      const msg = JSON.parse(event.data) as WsServerEnvelope<Record<string, unknown>>
      handleServerMessage(msg)
    } catch {
      // ignore malformed frame
    }
  }

  socket.onerror = () => {
    wsStatus.value = 'disconnected'
  }

  socket.onclose = (ev: CloseEvent) => {
    wsStatus.value = 'disconnected'
    stopPendingReply('连接已断开，请重试')
    if (pingTimer !== null) {
      window.clearInterval(pingTimer)
      pingTimer = null
    }
    if (ev.code === 4001) {
      ElMessage.error('登录凭证已失效，请重新登录')
      return
    }
    if (ev.code === 4003) {
      ElMessage.error('无权访问该会议室')
      return
    }
    if (ev.code === 4004) {
      ElMessage.error('会议不存在或已被删除')
      return
    }
    if (!unmounted) {
      reconnectAttempts += 1
      const delay = Math.min(8000, 1200 * reconnectAttempts)
      reconnectTimer = window.setTimeout(() => {
        connectWebSocket()
      }, delay)
    }
  }
}

function stopPendingReply(reason: string, turnId?: string) {
  const current = qaMessages.value.at(-1)
  if (!current?.streaming || (turnId && current.turnId !== turnId)) return
  current.streaming = false
  current.stopReason = reason
}

function getOrStartQaTurn(payload: WsQaStartedPayload | WsQaDeltaPayload) {
  if (!payload.turnId) return
  // 逐字回复通常都属于最后一轮，避免每个字都遍历整场会议的问答历史。
  const current = qaMessages.value.at(-1)
  if (current?.turnId === payload.turnId) return current
  const existing = qaMessages.value.find((turn) => turn.turnId === payload.turnId)
  if (existing) return existing

  // 老服务端可能从 QA_DELTA 开始推送。每轮只在首次建气泡时切换，避免后续逐字回复抢走提醒卡。
  stopPendingReply('已切换到新问题')
  activeTurnId = payload.turnId
  currentTurnReceivedEnd = false
  turnPlayStartMs = 0
  if (avatarState.value !== 'alert') activeRightTab.value = 'qa'
  qaMessages.value.push({
    turnId: payload.turnId,
    askerLabel: ('askerLabel' in payload && payload.askerLabel) || selectedSpeaker.value,
    question: payload.question || '语音提问',
    displayAnswer: '',
    fullAnswer: '',
    wasInterrupted: false,
    streaming: true,
    startedAt: 'inputType' in payload ? performance.now() : undefined,
  })
  return qaMessages.value.at(-1)
}

function handleServerMessage(msg: WsServerEnvelope<Record<string, unknown>>) {
  switch (msg.type) {
    case 'SESSION_READY': {
      const p = msg.payload as unknown as WsSessionReadyPayload
      if (p.title) meetingTitle.value = p.title
      if (p.wakeWord) wakeWord.value = p.wakeWord
      if (p.interjectMode) interjectMode.value = p.interjectMode
      if (p.providerMode) providerMode.value = p.providerMode
      if (p.rollingSummary) rollingSummary.value = p.rollingSummary
      if (typeof p.recordingCount === 'number') recordingCount.value = p.recordingCount
      if (typeof p.pendingRecordingCount === 'number') {
        pendingRecordingCount.value = p.pendingRecordingCount
      }
      if (typeof p.asrAvailable === 'boolean') asrAvailable.value = p.asrAvailable
      if (typeof p.llmAvailable === 'boolean') llmAvailable.value = p.llmAvailable
      if (typeof p.serviceStatusReason === 'string') serviceStatusReason.value = p.serviceStatusReason
      // WS 下发的会议真实开始时间：REST 为空（正在进入会议）时以此作为绝对时刻基准
      if (p.startTime) {
        const epoch = new Date(p.startTime).getTime()
        if (!Number.isNaN(epoch)) meetingStartEpochMs.value = epoch
      }
      avatarState.value = normalizeAvatarState(p.state)
      break
    }

    case 'SERVICE_STATUS': {
      const p = msg.payload as unknown as WsServiceStatusPayload
      const prevDegraded = serviceDegraded.value
      asrAvailable.value = Boolean(p.asrAvailable)
      llmAvailable.value = Boolean(p.llmAvailable)
      serviceStatusReason.value = p.reason || ''
      if (p.effectiveMode) providerMode.value = p.effectiveMode
      if (!prevDegraded && (!asrAvailable.value || !llmAvailable.value)) {
        ElNotification({
          title: '已切换为在线录音留存模式',
          message:
            p.reason ||
            '当前语音或大模型服务不可达，您的录音仍会安全保存在服务器，待服务恢复后可手动重新转写汇总。',
          type: 'warning',
          duration: 6000,
        })
      }
      break
    }

    case 'RECORDING_SAVED': {
      const p = msg.payload as unknown as WsRecordingSavedPayload
      recordingCount.value = p.recordingCount ?? recordingCount.value + 1
      pendingRecordingCount.value = p.pendingRecordingCount ?? pendingRecordingCount.value
      ElMessage.success(
        `已保存录音段「${p.title}」（${formatRecDuration(p.durationMs)}），共 ${recordingCount.value} 段`
      )
      if (recordingsDrawerOpen.value) {
        void refreshRoomRecordings()
      }
      break
    }

    case 'TRANSCRIPT_UPDATE': {
      const p = msg.payload as unknown as WsTranscriptUpdatePayload
      if (!p.isFinal) {
        interimText.value = p.content || ''
        interimSpeaker.value = p.speakerLabel || ''
        interimStartMs.value =
          typeof p.startMs === 'number' && Number.isFinite(p.startMs) ? p.startMs : null
        scrollTranscriptToBottom()
        return
      }
      interimText.value = ''
      interimSpeaker.value = ''
      interimStartMs.value = null
      const existsIdx = p.transcriptId
        ? transcripts.value.findIndex((t) => t.transcriptId === p.transcriptId)
        : -1
      const item: RoomTranscriptItem = {
        transcriptId: p.transcriptId,
        meetingId: meetingId.value,
        seqNo: p.seqNo,
        speakerLabel: p.speakerLabel || '说话人 1',
        content: p.content,
        // 缺时间保持 null，不用计时器/收到消息的当前时间冒充说话时间
        startMs: typeof p.startMs === 'number' && Number.isFinite(p.startMs) ? p.startMs : null,
        endMs: typeof p.endMs === 'number' && Number.isFinite(p.endMs) ? p.endMs : null,
        isFinal: true,
      }
      if (existsIdx >= 0) {
        transcripts.value[existsIdx] = item
      } else {
        transcripts.value.push(item)
      }
      scrollTranscriptToBottom()
      break
    }

    case 'SPEAKER_RENAMED': {
      const p = msg.payload as unknown as WsSpeakerRenamedPayload
      if (p.transcriptId) {
        const target = transcripts.value.find((t) => t.transcriptId === p.transcriptId)
        if (target && p.newSpeaker) {
          target.speakerLabel = p.newSpeaker
        }
      } else if (p.oldSpeaker && p.newSpeaker) {
        for (const item of transcripts.value) {
          if (item.speakerLabel === p.oldSpeaker) {
            item.speakerLabel = p.newSpeaker
          }
        }
        if (interimSpeaker.value === p.oldSpeaker) {
          interimSpeaker.value = p.newSpeaker
        }
        if (activeSpeakerFilter.value === p.oldSpeaker) {
          activeSpeakerFilter.value = p.newSpeaker
        }
      }
      break
    }

    case 'AVATAR_STATE': {
      const p = msg.payload as unknown as WsAvatarStatePayload
      const nextState = normalizeAvatarState(p.state)
      avatarState.value = nextState
      if (p.emotion) avatarEmotion.value = p.emotion
      if (p.turnId) activeTurnId = p.turnId
      if (nextState === 'followup') {
        startFollowupCountdown(p.followupRemainSec ?? 10)
      } else {
        followupRemainSec.value = 0
      }
      if (nextState !== 'alert') {
        alertTitle.value = ''
      }
      if (nextState === 'listening') {
        speakingSubtitle.value = ''
        if (p.reason === 'muted_by_user') {
          stopAllPlaybackImmediately()
          stopPendingReply('已停止回答')
        }
      }
      break
    }

    case 'QA_STARTED': {
      const p = msg.payload as unknown as WsQaStartedPayload
      if (getOrStartQaTurn(p)?.streaming) scrollQaToBottom()
      break
    }

    case 'QA_DELTA': {
      const p = msg.payload as unknown as WsQaDeltaPayload
      const turn = getOrStartQaTurn(p)
      if (!turn?.streaming) break
      turn.displayAnswer = p.accumulatedText || `${turn.displayAnswer}${p.delta}`
      turn.fullAnswer = turn.displayAnswer
      turn.streaming = !p.isFinal
      speakingSubtitle.value = turn.displayAnswer
      if (turn.startedAt !== undefined && turn.displayAnswer) {
        // 浏览器只记录收到提问至首字更新到 DOM 的耗时，避免收集问答内容。
        const start = turn.startedAt
        turn.startedAt = undefined
        nextTick(() => {
          performance.measure('meeting.qa.started-to-first-text', { start })
        })
      }
      scrollQaToBottom()
      break
    }

    case 'TTS_AUDIO': {
      const p = msg.payload as unknown as WsTtsAudioPayload
      enqueueTtsChunk(p)
      break
    }

    case 'TTS_STOP': {
      const p = msg.payload as unknown as WsTtsStopPayload
      if (p.turnId) markTurnStopped(p.turnId)
      stopAllPlaybackImmediately()
      speakingSubtitle.value = ''
      break
    }

    case 'QA_DONE': {
      const p = msg.payload as unknown as WsQaDonePayload
      const existing = qaMessages.value.find((m) => m.turnId === p.turnId)
      if (existing && !existing.stopReason && !existing.wasInterrupted) {
        existing.fullAnswer = p.fullAnswer || existing.fullAnswer
        existing.displayAnswer = p.wasInterrupted
          ? p.spokenAnswer || existing.displayAnswer
          : p.fullAnswer || existing.displayAnswer
        existing.wasInterrupted = Boolean(p.wasInterrupted)
        existing.firstTokenMs = p.firstTokenMs
        existing.streaming = false
      }
      scrollQaToBottom()
      break
    }

    case 'INTERRUPTED_ACK': {
      const p = msg.payload as unknown as WsInterruptedAckPayload
      if (p.turnId) markTurnStopped(p.turnId)
      stopAllPlaybackImmediately()
      speakingSubtitle.value = ''
      const existing = qaMessages.value.find((m) => m.turnId === p.turnId)
      if (existing) {
        existing.wasInterrupted = true
        existing.displayAnswer = p.spokenAnswer || existing.displayAnswer
        existing.interruptedCharIdx = p.spokenAnswer?.length ?? spokenCharIndex.value
        existing.discardedChars = p.discardedChars
        existing.streaming = false
      }
      if (p.state) {
        avatarState.value = normalizeAvatarState(p.state)
        if (avatarState.value === 'followup') {
          startFollowupCountdown(10)
        }
      }
      ElMessage.warning(
        `已停止小美播报：已播 ${p.spokenAnswer?.length ?? spokenCharIndex.value} 字，跳过后续 ${p.discardedChars ?? 0} 字`
      )
      break
    }

    case 'PROACTIVE_INSIGHT': {
      const p = msg.payload as unknown as WsProactiveInsightPayload
      const item: InsightItem = {
        insightId: p.insightId,
        meetingId: meetingId.value,
        category: p.category,
        severity: p.severity,
        title: p.title,
        content: p.content,
        spokenScript: p.spokenScript,
        triggerQuote: p.triggerQuote,
        notifyType: p.notifyType,
        userFeedback: '0',
        cooldownSeconds: p.cooldownSeconds,
        createTime: new Date().toISOString(),
      }
      const idx = insights.value.findIndex((i) => i.insightId === item.insightId)
      if (idx >= 0) {
        insights.value[idx] = item
      } else {
        insights.value.unshift(item)
      }
      activeRightTab.value = 'insights'

      if (p.notifyType === '1' || p.notifyType === '2') {
        avatarState.value = 'alert'
        alertTitle.value = p.title
        ElNotification({
          title: `慢脑预警 (${p.severity}/10)：${p.title}`,
          message: p.spokenScript || p.content,
          type: p.severity >= 8 ? 'error' : 'warning',
          duration: 6000,
        })
      }
      break
    }

    case 'ROLLING_SUMMARY': {
      const p = msg.payload as unknown as WsRollingSummaryPayload
      rollingSummary.value = p.summary || ''
      break
    }

    case 'INSIGHT_VOICE_CONFIRMED': {
      const p = msg.payload as unknown as WsInsightVoiceConfirmedPayload
      const insight = insights.value.find((entry) => entry.insightId === p.insightId)
      if (insight && p.notifyType === '2') insight.notifyType = p.notifyType
      break
    }

    case 'ERROR': {
      const p = msg.payload as unknown as WsErrorPayload
      if (p.code === 'FAST_BRAIN_ERROR') stopPendingReply('回答失败，请重试', p.turnId)
      ElMessage.warning(p.message || '会议引擎提示异常')
      break
    }

    case 'PONG':
    default:
      break
  }
}

/* ==================== 语音播放与毫秒级打断急刹车引擎 ==================== */

function markTurnStopped(turnId: string) {
  if (!turnId) return
  if (stoppedTurnIds.size >= 40) {
    const oldest = stoppedTurnIds.values().next().value
    if (oldest) stoppedTurnIds.delete(oldest)
  }
  stoppedTurnIds.add(turnId)
}

function getWebRtcTtsPlayer(): WebRtcAecTtsPlayer | null {
  if (typeof window === 'undefined' || typeof createWebRtcAecTtsPlayer !== 'function') {
    return null
  }
  if (!webrtcTtsPlayer) {
    webrtcTtsPlayer = createWebRtcAecTtsPlayer()
  }
  return webrtcTtsPlayer
}

function clearLipTimers() {
  if (lipTimerId !== null && typeof window !== 'undefined') {
    window.clearInterval(lipTimerId)
    lipTimerId = null
  }
  if (audioRafId !== null && typeof cancelAnimationFrame === 'function') {
    cancelAnimationFrame(audioRafId)
    audioRafId = null
  }
}

function stopAllPlaybackImmediately() {
  activePlaybackToken += 1
  clearLipTimers()
  ttsQueue = []
  currentTurnReceivedEnd = false

  if (webrtcTtsPlayer) {
    try {
      webrtcTtsPlayer.stopCurrent()
    } catch {
      // ignore
    }
  }

  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    try {
      window.speechSynthesis.cancel()
    } catch {
      // ignore
    }
  }

  if (currentAudioEl) {
    try {
      currentAudioEl.pause()
      currentAudioEl.src = ''
    } catch {
      // ignore
    }
    currentAudioEl = null
  }

  preloadedTtsAudio.forEach((audio) => {
    try {
      audio.pause()
      audio.removeAttribute('src')
      audio.load()
    } catch {
      // ignore
    }
  })
  preloadedTtsAudio.clear()

  lipSyncLevel.value = 0
  isPlayingAudio.value = false
}

function triggerInterrupt(reason: 'vad_barge_in' | 'button_barge_in' | 'demo_barge_in') {
  const turnIdToCancel = activeTurnId || qaMessages.value[qaMessages.value.length - 1]?.turnId || ''
  const playedMs = turnPlayStartMs > 0 ? Math.max(0, Math.round(performance.now() - turnPlayStartMs)) : 0
  const spokenChars = Math.max(1, spokenCharIndex.value)

  if (turnIdToCancel) markTurnStopped(turnIdToCancel)
  // 第 1 毫秒：停止一切本地音频、朗读和口型
  stopAllPlaybackImmediately()
  speakingSubtitle.value = ''
  avatarState.value = 'followup'
  startFollowupCountdown(10)

  if (turnIdToCancel) {
    sendWsMessage('INTERRUPT', {
      turnId: turnIdToCancel,
      spokenCharIndex: spokenChars,
      playedAudioMs: playedMs,
      reason,
    })
  }
}

function preloadMp3Chunk(chunk: WsTtsAudioPayload) {
  if (chunk.audioFormat !== 'mp3' || !chunk.audioBase64) return
  const rtcPlayer = getWebRtcTtsPlayer()
  if (rtcPlayer) {
    rtcPlayer.preloadBase64(chunk.audioBase64)
    return
  }
  if (preloadedTtsAudio.has(chunk)) return
  try {
    const audio = new Audio()
    audio.preload = 'auto'
    audio.src = `data:audio/mp3;base64,${chunk.audioBase64}`
    try {
      audio.load()
    } catch {
      // ignore
    }
    preloadedTtsAudio.set(chunk, audio)
  } catch {
    // ignore
  }
}

function enqueueTtsChunk(chunk: WsTtsAudioPayload) {
  // 丢弃已被打断/停播轮次在网络上迟到的旧音频包
  if (chunk.turnId && stoppedTurnIds.has(chunk.turnId)) {
    return
  }
  if (chunk.turnId && chunk.turnId !== activeTurnId) {
    activeTurnId = chunk.turnId
    spokenCharIndex.value = chunk.charStart || 0
    turnPlayStartMs = performance.now()
    currentTurnReceivedEnd = false
  }
  if (chunk.isEnd) {
    currentTurnReceivedEnd = true
  }
  preloadMp3Chunk(chunk)
  ttsQueue.push(chunk)
  if (!isPlayingAudio.value) {
    void processNextTtsChunk()
  }
}

function startEnvelopeLipSync(chunk: WsTtsAudioPayload, token: number) {
  clearLipTimers()
  const levels =
    Array.isArray(chunk.lipSyncLevels) && chunk.lipSyncLevels.length > 0
      ? chunk.lipSyncLevels
      : [0.22, 0.76, 0.58, 0.88, 0.42, 0.72, 0.35, 0.65, 0.2]
  const durationMs = Math.max(800, chunk.durationMs || chunk.text.length * 165)
  const startAt = performance.now()
  const startChar = chunk.charStart ?? spokenCharIndex.value
  const endChar = Math.max(startChar + chunk.text.length, chunk.charEnd ?? startChar + chunk.text.length)

  lipTimerId = window.setInterval(() => {
    if (token !== activePlaybackToken) {
      clearLipTimers()
      return
    }
    const progress = Math.min(1, (performance.now() - startAt) / durationMs)
    const idx = Math.min(levels.length - 1, Math.floor(progress * levels.length))
    const jitter = 0.88 + Math.random() * 0.24
    lipSyncLevel.value = Math.min(1, Math.max(0.08, levels[idx] * jitter))
    spokenCharIndex.value = Math.round(startChar + (endChar - startChar) * progress)
  }, 60)
}

function pickChineseFemaleVoice(): SpeechSynthesisVoice | null {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return null
  const voices = window.speechSynthesis.getVoices()
  if (!voices || voices.length === 0) return null
  const zhVoices = voices.filter((v) => v.lang.toLowerCase().includes('zh'))
  const preferred = zhVoices.find((v) =>
    /tingting|meijia|xiaoxiao|huihui|yaoyao|female|女|sinji/i.test(v.name)
  )
  return preferred || zhVoices[0] || voices[0] || null
}

async function playMp3Chunk(chunk: WsTtsAudioPayload, token: number): Promise<void> {
  if (!chunk.audioBase64) return

  const startChar = chunk.charStart ?? spokenCharIndex.value
  const endChar = Math.max(startChar + chunk.text.length, chunk.charEnd ?? startChar + chunk.text.length)

  // 优先走本地 WebRTC 回环播放，让浏览器内置 AEC 精准拿到小美播放参考流，大幅消除笔记本外放回声
  const rtcPlayer = getWebRtcTtsPlayer()
  if (rtcPlayer) {
    const played = await rtcPlayer.playMp3Base64(chunk.audioBase64, {
      onLevel: (level) => {
        if (token === activePlaybackToken) {
          lipSyncLevel.value = level
        }
      },
      onProgress: (ratio) => {
        if (token === activePlaybackToken) {
          spokenCharIndex.value = Math.round(startChar + (endChar - startChar) * ratio)
        }
      },
      isCancelled: () => token !== activePlaybackToken,
    })
    if (played) {
      if (token === activePlaybackToken) {
        spokenCharIndex.value = endChar
      }
      return
    }
  }

  await new Promise<void>((resolve) => {
    const preloaded = preloadedTtsAudio.get(chunk)
    preloadedTtsAudio.delete(chunk)
    const audio = preloaded || new Audio(`data:audio/mp3;base64,${chunk.audioBase64}`)
    audio.preload = 'auto'
    if (!preloaded) {
      audio.src = `data:audio/mp3;base64,${chunk.audioBase64}`
    }
    currentAudioEl = audio

    let analyser: AnalyserNode | null = null
    let freqBuf: Uint8Array<ArrayBuffer> | null = null
    try {
      const AudioCtx = window.AudioContext
      if (AudioCtx) {
        if (!ttsAudioCtx) ttsAudioCtx = new AudioCtx()
        if (ttsAudioCtx.state === 'suspended') {
          void ttsAudioCtx.resume()
        }
        const src = ttsAudioCtx.createMediaElementSource(audio)
        analyser = ttsAudioCtx.createAnalyser()
        analyser.fftSize = 256
        src.connect(analyser)
        analyser.connect(ttsAudioCtx.destination)
        freqBuf = new Uint8Array(new ArrayBuffer(analyser.frequencyBinCount))
      }
    } catch {
      analyser = null
    }

    if (analyser && freqBuf) {
      const activeAnalyser = analyser
      const activeBuf = freqBuf
      const tick = () => {
        if (token !== activePlaybackToken || audio.paused || audio.ended) return
        activeAnalyser.getByteFrequencyData(activeBuf)
        let sum = 0
        for (let i = 0; i < activeBuf.length; i++) sum += activeBuf[i]
        const avg = sum / activeBuf.length / 255
        lipSyncLevel.value = Math.min(1, avg * 2.8)
        if (audio.duration > 0 && Number.isFinite(audio.duration)) {
          const ratio = Math.min(1, audio.currentTime / audio.duration)
          spokenCharIndex.value = Math.round(startChar + (endChar - startChar) * ratio)
        }
        audioRafId = requestAnimationFrame(tick)
      }
      audioRafId = requestAnimationFrame(tick)
    } else {
      startEnvelopeLipSync(chunk, token)
    }

    const cleanup = () => {
      clearLipTimers()
      if (currentAudioEl === audio) currentAudioEl = null
      resolve()
    }

    audio.onended = () => {
      spokenCharIndex.value = endChar
      cleanup()
    }
    audio.onerror = () => {
      cleanup()
    }
    audio.play().catch(() => {
      // 自动播放策略受限时降级用浏览器朗读
      cleanup()
    })
  })
}

function playBrowserTtsChunk(chunk: WsTtsAudioPayload, token: number): Promise<void> {
  return new Promise((resolve) => {
    const startChar = chunk.charStart ?? spokenCharIndex.value
    const endChar = Math.max(startChar + chunk.text.length, chunk.charEnd ?? startChar + chunk.text.length)
    const fallbackDuration = Math.max(1100, chunk.durationMs || chunk.text.length * 165)

    startEnvelopeLipSync(chunk, token)

    if (typeof window !== 'undefined' && 'speechSynthesis' in window && chunk.text.trim()) {
      const utter = new SpeechSynthesisUtterance(chunk.text)
      utter.lang = 'zh-CN'
      utter.rate = 1.0
      utter.pitch = 1.0
      const voice = pickChineseFemaleVoice()
      if (voice) utter.voice = voice

      let finished = false
      const done = () => {
        if (finished) return
        finished = true
        window.clearTimeout(guardTimer)
        clearLipTimers()
        if (token === activePlaybackToken) {
          spokenCharIndex.value = endChar
        }
        resolve()
      }

      utter.onboundary = (ev: SpeechSynthesisEvent) => {
        if (token !== activePlaybackToken) return
        if (typeof ev.charIndex === 'number') {
          spokenCharIndex.value = Math.min(endChar, startChar + ev.charIndex)
        }
      }
      utter.onend = done
      utter.onerror = done

      // 安全兜底超时，防止某些无声音环境 speechSynthesis 不触发 onend
      const guardTimer = window.setTimeout(done, fallbackDuration + 2500)

      try {
        window.speechSynthesis.speak(utter)
      } catch {
        window.setTimeout(done, fallbackDuration)
      }
    } else {
      window.setTimeout(() => {
        clearLipTimers()
        if (token === activePlaybackToken) {
          spokenCharIndex.value = endChar
        }
        resolve()
      }, fallbackDuration)
    }
  })
}

async function processNextTtsChunk() {
  const token = activePlaybackToken
  if (ttsQueue.length === 0) {
    isPlayingAudio.value = false
    lipSyncLevel.value = 0
    return
  }

  isPlayingAudio.value = true
  avatarState.value = 'speaking'
  if (turnPlayStartMs === 0) {
    turnPlayStartMs = performance.now()
  }

  while (ttsQueue.length > 0 && token === activePlaybackToken) {
    const chunk = ttsQueue.shift()
    if (!chunk) break
    if (!chunk.audioBase64 && !(chunk.text || '').trim()) {
      continue
    }
    speakingSubtitle.value = chunk.text || speakingSubtitle.value

    if (chunk.audioFormat === 'mp3' && chunk.audioBase64) {
      await playMp3Chunk(chunk, token)
    } else {
      await playBrowserTtsChunk(chunk, token)
    }
  }

  if (token === activePlaybackToken) {
    const completedTurnId = activeTurnId
    const finishedFullTurn = currentTurnReceivedEnd
    isPlayingAudio.value = false
    lipSyncLevel.value = 0
    if (finishedFullTurn) {
      turnPlayStartMs = 0
      currentTurnReceivedEnd = false
      // 通知后端本轮扬声器已真正播完，由后端经 0.8s 余音缓冲后再统一切入 FOLLOWUP
      if (completedTurnId && !stoppedTurnIds.has(completedTurnId)) {
        sendWsMessage('CONTROL', {
          action: 'tts_playback_ended',
          turnId: completedTurnId,
          micActive: micActive.value,
        })
      }
    }
  }
}

/* ==================== 麦克风 16kHz PCM 实时推流 + 本地 VAD 打断 ==================== */

async function requestScreenWakeLock() {
  try {
    const nav = navigator as Navigator & {
      wakeLock?: { request: (type: 'screen') => Promise<WakeLockSentinelLike> }
    }
    if (nav.wakeLock) {
      wakeLockSentinel = await nav.wakeLock.request('screen')
    }
  } catch {
    // 浏览器不支持或未授权时静默忽略
  }
}

function releaseScreenWakeLock() {
  if (wakeLockSentinel) {
    void wakeLockSentinel.release().catch(() => {})
    wakeLockSentinel = null
  }
}

const VIRTUAL_MIC_RE = /virtual|oray|doubao|blackhole|soundflower|loopback|screen|aggregate/i

function pickBestPhysicalMic(mics: MediaDeviceInfo[]): MediaDeviceInfo | undefined {
  if (mics.length === 0) return undefined
  // 优先选真实物理麦克风（跳过 Virtual / OrayVirtualAudioDevice / DoubaoAudioDevice 等虚拟声卡，以及指向虚拟声卡的 default）
  const physical = mics.find(
    (d) =>
      d.deviceId !== 'default' &&
      d.deviceId !== 'communications' &&
      d.label &&
      !VIRTUAL_MIC_RE.test(d.label)
  )
  if (physical) return physical
  const nonVirtual = mics.find((d) => !VIRTUAL_MIC_RE.test(d.label || ''))
  return nonVirtual || mics[0]
}

async function refreshAudioInputDevices() {
  if (!navigator.mediaDevices?.enumerateDevices) return
  try {
    const devices = await navigator.mediaDevices.enumerateDevices()
    const mics = devices.filter((d) => d.kind === 'audioinput')
    audioInputDevices.value = mics
    const current = mics.find((d) => d.deviceId === selectedMicDeviceId.value)
    if (!current || VIRTUAL_MIC_RE.test(current.label || '')) {
      const best = pickBestPhysicalMic(mics)
      if (best) selectedMicDeviceId.value = best.deviceId
    }
  } catch {
    // ignore
  }
}

async function handleMicDeviceChange() {
  if (micActive.value) {
    stopMicrophone()
    await toggleMicrophone()
  }
}

async function toggleMicrophone() {
  if (micActive.value) {
    stopMicrophone()
    return
  }

  if (!navigator.mediaDevices?.getUserMedia) {
    ElMessage.error('当前浏览器环境不支持麦克风采集，请确认通过 localhost 或 HTTPS 访问')
    return
  }

  if (!ws || ws.readyState !== WebSocket.OPEN) {
    ElMessage.warning('实时语音通道尚未连接就绪，请稍候再试')
    return
  }

  try {
    await refreshAudioInputDevices()
    const buildConstraints = (useExact: boolean): MediaTrackConstraints => {
      const c: MediaTrackConstraints = {
        echoCancellation: true,
        noiseSuppression: true,
        // 关闭自动增益：防止会议安静期将笔记本麦增益拉满，导致小美开口瞬间外放声穿破回声消除
        autoGainControl: false,
        channelCount: 1,
      }
      if (selectedMicDeviceId.value && selectedMicDeviceId.value !== 'default') {
        c.deviceId = useExact
          ? { exact: selectedMicDeviceId.value }
          : { ideal: selectedMicDeviceId.value }
      }
      return c
    }

    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: buildConstraints(true) })
    } catch {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: buildConstraints(false) })
    }
    await refreshAudioInputDevices()
    const activeTrack = micStream.getAudioTracks()[0]
    const trackLabel = activeTrack?.label || ''
    // 如果首次授权前未拿到设备名导致 Chrome 落到虚拟声卡，授权拿到完整设备列表后自动切到真实物理麦！
    if (VIRTUAL_MIC_RE.test(trackLabel)) {
      const bestPhysical = pickBestPhysicalMic(audioInputDevices.value)
      if (bestPhysical && bestPhysical.deviceId !== activeTrack?.getSettings?.().deviceId) {
        micStream.getTracks().forEach((t) => t.stop())
        selectedMicDeviceId.value = bestPhysical.deviceId
        micStream = await navigator.mediaDevices.getUserMedia({
          audio: buildConstraints(true),
        })
      }
    }
    const finalTrack = micStream.getAudioTracks()[0]
    const trackDeviceId = finalTrack?.getSettings?.().deviceId
    if (trackDeviceId) {
      selectedMicDeviceId.value = trackDeviceId
    }
    if (VIRTUAL_MIC_RE.test(finalTrack?.label || '')) {
      ElMessage.warning(
        `当前采音设备为虚拟声卡（${finalTrack?.label}），可能无声音输入，请在左下角下拉框切换为真实耳机/麦克风`
      )
    }

    // 优先创建原生 16kHz AudioContext，避免 JS 手工重采样失真；不支持时自动回退默认采样率并线性重采样
    try {
      micAudioCtx = new AudioContext({ sampleRate: 16000 })
    } catch {
      micAudioCtx = new AudioContext()
    }
    if (micAudioCtx.state === 'suspended') {
      await micAudioCtx.resume()
    }
    const source = micAudioCtx.createMediaStreamSource(micStream)
    micAnalyser = micAudioCtx.createAnalyser()
    micAnalyser.fftSize = 512
    source.connect(micAnalyser)

    const inputSampleRate = micAudioCtx.sampleRate
    const targetSampleRate = 16000
    const resampleRatio = inputSampleRate / targetSampleRate
    const pcmQueue: number[] = []
    const FRAME_SAMPLES = 1600 // 100ms @ 16kHz = 3200 bytes
    micFramesSent.value = 0

    micProcessor = micAudioCtx.createScriptProcessor(2048, 1, 1)
    micProcessor.onaudioprocess = (ev: AudioProcessingEvent) => {
      if (!micActive.value || !ws || ws.readyState !== WebSocket.OPEN) return
      const input = ev.inputBuffer.getChannelData(0)
      if (Math.abs(resampleRatio - 1) < 0.001) {
        for (let i = 0; i < input.length; i++) {
          const clamped = Math.max(-1, Math.min(1, input[i]))
          pcmQueue.push(clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff))
        }
      } else {
        const outLen = Math.floor(input.length / resampleRatio)
        for (let i = 0; i < outLen; i++) {
          const srcIdx = i * resampleRatio
          const i0 = Math.floor(srcIdx)
          const i1 = Math.min(i0 + 1, input.length - 1)
          const frac = srcIdx - i0
          const sample = input[i0] * (1 - frac) + input[i1] * frac
          const clamped = Math.max(-1, Math.min(1, sample))
          pcmQueue.push(clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff))
        }
      }
      while (pcmQueue.length >= FRAME_SAMPLES) {
        const frame = pcmQueue.splice(0, FRAME_SAMPLES)
        const int16 = new Int16Array(frame)
        try {
          ws.send(int16.buffer)
          micFramesSent.value += 1
        } catch {
          // ignore transient send error
        }
      }
    }
    // 使用极低增益(-100dB)接入 destination，既绝不产生回放啸叫，又防止 Chrome 裁剪静音分支导致回调停摆
    micMuteGain = micAudioCtx.createGain()
    micMuteGain.gain.value = 0.00001
    source.connect(micProcessor)
    micProcessor.connect(micMuteGain)
    micMuteGain.connect(micAudioCtx.destination)

    const timeData = new Float32Array(micAnalyser.fftSize)
    micActive.value = true

    const monitorMic = () => {
      if (!micActive.value || !micAnalyser) return
      micAnalyser.getFloatTimeDomainData(timeData)
      let sumSq = 0
      for (let i = 0; i < timeData.length; i++) {
        sumSq += timeData[i] * timeData[i]
      }
      const rms = Math.sqrt(sumSq / timeData.length)
      micRms.value = rms
      // 音量仅用于可视化波形展示；打断改由 WebRTC AEC + 后端语义/口令打断控制，杜绝外放回声自杀
      micMonitorRafId = requestAnimationFrame(monitorMic)
    }

    micMonitorRafId = requestAnimationFrame(monitorMic)
    await requestScreenWakeLock()
    sendWsMessage('CONTROL', { action: 'start_recording', sampleRate: 16000 })
    ElMessage.success(
      serviceDegraded.value
        ? `在线录音留存已开始（${finalTrack?.label || '默认麦克风'}，音频将自动分段保存）`
        : `麦克风已开启（${finalTrack?.label || '默认麦克风'}，${inputSampleRate}Hz→16kHz 实时推流并同步留存原声）`
    )
  } catch {
    ElMessage.error('无法访问麦克风，请检查浏览器麦克风权限设置')
    stopMicrophone()
  }
}

function stopMicrophone() {
  const wasActive = micActive.value
  micActive.value = false
  micRms.value = 0
  interimText.value = ''
  interimSpeaker.value = ''

  if (wasActive && ws && ws.readyState === WebSocket.OPEN) {
    sendWsMessage('CONTROL', { action: 'stop_recording' })
  }

  if (micMonitorRafId !== null) {
    cancelAnimationFrame(micMonitorRafId)
    micMonitorRafId = null
  }
  if (micProcessor) {
    try {
      micProcessor.onaudioprocess = null
      micProcessor.disconnect()
    } catch {
      // ignore
    }
    micProcessor = null
  }
  if (micMuteGain) {
    try {
      micMuteGain.disconnect()
    } catch {
      // ignore
    }
    micMuteGain = null
  }
  if (micStream) {
    micStream.getTracks().forEach((t) => t.stop())
    micStream = null
  }
  if (micAudioCtx) {
    void micAudioCtx.close().catch(() => {})
    micAudioCtx = null
  }
  micAnalyser = null
  releaseScreenWakeLock()
}

/* ==================== 会议控制与文字提问 ==================== */

function handleInterjectModeChange(mode: InterjectMode) {
  sendWsMessage('CONTROL', { action: 'set_interject_mode', value: mode })
  ElMessage.success('已切换小美插话策略')
}

function triggerSlowBrainCheck() {
  if (sendWsMessage('CONTROL', { action: 'trigger_slow_brain' })) {
    ElMessage.info('已触发慢思考脑巡检挑错')
  }
}

function sendTextQuery(customQuestion?: string, quickAction = '') {
  const question = (customQuestion ?? qaInputText.value).trim()
  if (!question) return
  showQaTab()
  if (
    sendWsMessage('TEXT_QUERY', {
      question,
      asker: selectedSpeaker.value,
      quickAction,
    })
  ) {
    if (!customQuestion) {
      qaInputText.value = ''
    }
  }
}

function sendQuickQuery(question: string, quickAction: string) {
  sendTextQuery(question, quickAction)
}

async function handleInsightFeedback(item: InsightItem, fb: InsightFeedback) {
  await feedbackInsight(item.insightId, fb)
  item.userFeedback = fb
  ElMessage.success(fb === '1' ? '已采纳该建议，将写入会后纪要' : '已忽略该提醒')
}

function handleSaveRecordingSegment() {
  if (!micActive.value) return
  if (sendWsMessage('CONTROL', { action: 'save_recording_segment' })) {
    ElMessage.info('正在保存当前录音段并继续录制下一段...')
  }
}

function handleRecheckServiceHealth() {
  if (sendWsMessage('CONTROL', { action: 'check_service_health' })) {
    ElMessage.info('正在重新检测语音与大模型服务连通性...')
  }
}

async function refreshRoomRecordings() {
  if (!meetingId.value) return
  try {
    const res = await listMeetingRecordings(meetingId.value)
    const rows = unwrapListResponse(res)
    savedRecordings.value = rows
    recordingCount.value = rows.length
    pendingRecordingCount.value = rows.filter((r) =>
      ['pending', 'failed', 'transcribing'].includes(String(r.transcribeStatus || 'pending'))
    ).length
  } catch {
    // ignore
  }
}

function openRecordingsDrawer() {
  recordingsDrawerOpen.value = true
  void refreshRoomRecordings()
}

function formatRecDuration(ms: number): string {
  if (!ms || ms <= 0) return '0秒'
  const sec = Math.max(1, Math.round(ms / 1000))
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return m > 0 ? `${m}分${s}秒` : `${s}秒`
}

function formatRecBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B'
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

async function toggleDrawerAudio(rec: MeetingRecordingItem) {
  if (drawerPlayingId.value === rec.recordingId) {
    drawerPlayingId.value = null
    return
  }
  if (!drawerAudioUrls.value[rec.recordingId]) {
    try {
      const blob = await fetchMeetingRecordingBlob(rec.recordingId)
      drawerAudioUrls.value[rec.recordingId] = URL.createObjectURL(blob)
    } catch {
      ElMessage.error('加载音频失败')
      return
    }
  }
  drawerPlayingId.value = rec.recordingId
}

async function handleDeleteDrawerRecording(rec: MeetingRecordingItem) {
  try {
    await modal.confirm(`确定删除录音段「${rec.title || rec.fileName}」吗？`)
  } catch {
    return
  }
  await deleteMeetingRecording(rec.recordingId)
  if (drawerAudioUrls.value[rec.recordingId]) {
    URL.revokeObjectURL(drawerAudioUrls.value[rec.recordingId])
    delete drawerAudioUrls.value[rec.recordingId]
  }
  if (drawerPlayingId.value === rec.recordingId) {
    drawerPlayingId.value = null
  }
  ElMessage.success('已删除录音段')
  await refreshRoomRecordings()
}

async function handleEndMeeting() {
  const confirmText = serviceDegraded.value
    ? '当前语音或大模型服务不可达，确定结束本场会议并安全保存全部录音吗？待服务恢复后可手动重新转写并汇总纪要。'
    : '确定结束本场会议并立即生成结构化会议纪要与行动项待办吗？'
  try {
    await modal.confirm(confirmText)
  } catch {
    return
  }

  stopAllPlaybackImmediately()
  stopMicrophone()
  endingMeeting.value = true
  try {
    const res = await endMeeting(meetingId.value, { autoGenerateMinutes: !serviceDegraded.value })
    const data = res?.data
    if (data?.minutesId) {
      ElMessage.success('会议已结束，结构化纪要已生成！')
      router.push(`/meeting/minutes/${meetingId.value}`)
    } else {
      ElMessage.success(data?.minutesSkippedReason || '会议已结束，原始录音已安全保存！')
      router.push({ path: `/meeting/minutes/${meetingId.value}`, query: { tab: 'transcript' } })
    }
  } finally {
    endingMeeting.value = false
  }
}

function handleExitRoom() {
  router.push('/meeting/list')
}

/* ==================== 初始数据加载 ==================== */

async function initRoom() {
  if (!meetingId.value) return
  try {
    const [detailRes, tsRes, insRes, qaRes] = await Promise.all([
      getMeeting(meetingId.value).catch(() => null),
      listMeetingTranscripts(meetingId.value).catch(() => null),
      listMeetingInsights(meetingId.value).catch(() => null),
      listMeetingQaLogs(meetingId.value).catch(() => null),
    ])

    if (!detailRes?.data) {
      wsStatus.value = 'disconnected'
      return
    }

    const m = detailRes.data
    meetingTitle.value = m.title
    wakeWord.value = m.wakeWord || '小美同学'
    interjectMode.value = m.interjectMode || '2'
    rollingSummary.value = m.rollingSummary || ''

    if (m.startTime) {
      const startMs = new Date(m.startTime).getTime()
      if (!Number.isNaN(startMs)) {
        meetingStartEpochMs.value = startMs
        const endMs = m.endTime ? new Date(m.endTime).getTime() : Date.now()
        elapsedSeconds.value = Math.max(0, Math.floor((endMs - startMs) / 1000))
      }
    }

    transcripts.value = unwrapListResponse(tsRes)
    insights.value = unwrapListResponse(insRes).sort((a, b) => b.insightId - a.insightId)
    qaMessages.value = unwrapListResponse(qaRes).map((item) => ({
      turnId: item.turnId || `qa_${item.qaId}`,
      askerLabel: item.askerLabel || '参会人',
      question: item.question,
      displayAnswer: item.wasInterrupted ? item.spokenAnswer : item.fullAnswer,
      fullAnswer: item.fullAnswer,
      wasInterrupted: Boolean(item.wasInterrupted),
      interruptedCharIdx: item.interruptedCharIdx ?? undefined,
      firstTokenMs: item.firstTokenMs ?? undefined,
      streaming: false,
    }))

    scrollTranscriptToBottom()
    scrollQaToBottom()
    connectWebSocket()
  } catch {
    wsStatus.value = 'disconnected'
  }
}

function handleKeyDown(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && (avatarState.value === 'speaking' || isPlayingAudio.value)) {
    triggerInterrupt('button_barge_in')
  }
}

onMounted(() => {
  durationTimer = window.setInterval(() => {
    elapsedSeconds.value += 1
  }, 1000)
  window.addEventListener('keydown', handleKeyDown)
  void refreshAudioInputDevices()
  void initRoom()
})

onBeforeUnmount(() => {
  unmounted = true
  window.removeEventListener('keydown', handleKeyDown)
  stopAllPlaybackImmediately()
  stopMicrophone()

  if (durationTimer !== null) window.clearInterval(durationTimer)
  if (pingTimer !== null) window.clearInterval(pingTimer)
  if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
  if (followupCountdownTimer !== null) window.clearInterval(followupCountdownTimer)

  if (ws) {
    ws.onclose = null
    ws.close()
    ws = null
  }
  if (webrtcTtsPlayer) {
    webrtcTtsPlayer.dispose()
    webrtcTtsPlayer = null
  }
  if (ttsAudioCtx) {
    void ttsAudioCtx.close().catch(() => {})
    ttsAudioCtx = null
  }
  for (const url of Object.values(drawerAudioUrls.value)) {
    URL.revokeObjectURL(url)
  }
})
</script>

<style scoped lang="scss">
.meeting-room-shell {
  height: 100vh;
  width: 100vw;
  display: flex;
  flex-direction: column;
  background: #f1f5f9;
  color: #0f172a;
  overflow: hidden;
}

.room-topbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 18px;
  background: #0f172a;
  color: #f8fafc;
  border-bottom: 1px solid #1e293b;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.back-btn {
  background: #1e293b;
  border-color: #334155;
  color: #e2e8f0;
  &:hover {
    background: #334155;
    color: #ffffff;
  }
}

.room-identity {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.room-title-row {
  display: flex;
  align-items: center;
  gap: 8px;

  .ws-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    flex-shrink: 0;
    &.connected {
      background: #10b981;
      box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.28);
    }
    &.connecting {
      background: #f59e0b;
    }
    &.disconnected {
      background: #ef4444;
    }
  }

  .room-title {
    margin: 0;
    font-size: 16px;
    font-weight: 700;
    color: #ffffff;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 340px;
  }

  .timer-pill {
    font-size: 12px;
    font-variant-numeric: tabular-nums;
    padding: 2px 8px;
    border-radius: 999px;
    background: #1e293b;
    color: #94a3b8;
    border: 1px solid #334155;
  }
}

.room-sub-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #94a3b8;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.rec-drawer-btn {
  background: #1e293b;
  border-color: #334155;
  color: #e2e8f0;
  &:hover {
    background: #334155;
    color: #ffffff;
  }
}

.degraded-banner {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 8px 18px;
  background: #fffbeb;
  border-bottom: 1px solid #fde68a;
  color: #92400e;
  font-size: 13px;
}

.degraded-banner-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 260px;
}

.degraded-pill {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 999px;
  background: #f59e0b;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
}

.degraded-banner-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.drawer-rec-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.drawer-rec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
}

.drawer-rec-empty {
  padding: 28px 14px;
  text-align: center;
  color: #64748b;
  font-size: 13px;
  background: #f8fafc;
  border-radius: 10px;
  border: 1px dashed #cbd5e1;
  line-height: 1.7;
}

.drawer-rec-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.drawer-rec-card {
  padding: 10px 12px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.drawer-rec-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.drawer-rec-info {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.drawer-rec-idx {
  font-size: 11px;
  font-weight: 700;
  color: #2563eb;
  background: #dbeafe;
  padding: 1px 6px;
  border-radius: 999px;
}

.drawer-rec-title {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drawer-rec-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #64748b;
}

.drawer-rec-ops {
  display: flex;
  align-items: center;
  gap: 10px;
}

.drawer-audio-player {
  width: 100%;
  height: 36px;
}

.rms-meter {
  display: inline-block;
  width: 34px;
  height: 6px;
  margin-left: 6px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.3);
  overflow: hidden;
  vertical-align: middle;

  .rms-fill {
    display: block;
    height: 100%;
    background: #fef08a;
    transition: width 0.08s linear;
  }
}

.room-main {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1.32fr) minmax(320px, 0.92fr);
  overflow-x: hidden;
  gap: 14px;
  padding: 14px 16px;
}

.center-column {
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.avatar-hero-card {
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.barge-in-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border-radius: 12px;
  background: linear-gradient(90deg, #fef2f2 0%, #fff1f2 100%);
  border: 1px solid #fca5a5;
  box-shadow: 0 6px 18px rgba(239, 68, 68, 0.14);

  .barge-info {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    color: #991b1b;
  }

  .barge-pulse {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: #ef4444;
    animation: bargePulse 0.9s infinite;
  }

  .barge-stop-btn {
    font-weight: 700;
    letter-spacing: 0.2px;
  }
}

.rolling-summary-box {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  overflow: hidden;

  .rolling-summary-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 8px 12px;
    cursor: pointer;
    user-select: none;
    &:hover {
      background: #f8fafc;
    }
  }

  .summary-head-left {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  .summary-badge {
    flex-shrink: 0;
    padding: 2px 8px;
    border-radius: 6px;
    background: #e0f2fe;
    color: #0369a1;
    font-size: 11px;
    font-weight: 700;
  }

  .summary-preview {
    font-size: 12px;
    color: #475569;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .summary-toggle {
    flex-shrink: 0;
    font-size: 12px;
    color: #0284c7;
    font-weight: 600;
  }

  .rolling-summary-body {
    padding: 8px 12px 10px;
    border-top: 1px solid #f1f5f9;
    font-size: 13px;
    line-height: 1.6;
    color: #334155;
    background: #f8fafc;
    white-space: pre-wrap;
  }
}

.transcript-card {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  overflow: hidden;

  .card-head {
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 10px 14px;
    border-bottom: 1px solid #e2e8f0;
    background: #f8fafc;
  }

  .card-head-left {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .card-title {
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }

  .count-pill {
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 999px;
    background: #e2e8f0;
    color: #334155;
  }

  .interim-badge {
    font-size: 11px;
    color: #0284c7;
    font-weight: 600;
  }
}

.speaker-filter-bar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 14px;
  border-bottom: 1px solid #f1f5f9;
  background: #ffffff;
}

.speaker-filter-chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.filter-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  color: #475569;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s ease;

  &:hover {
    border-color: #cbd5e1;
    background: #f1f5f9;
  }

  &.active {
    background: #e0f2fe;
    color: #0369a1;
    border-color: #38bdf8;
  }

  .filter-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    flex-shrink: 0;
  }

  .filter-count {
    font-size: 11px;
    opacity: 0.78;
    font-variant-numeric: tabular-nums;
  }
}

.speaker-rename-hint {
  flex-shrink: 0;
  font-size: 11px;
  color: #94a3b8;
}

.transcript-stream {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.transcript-group {
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  border-left-width: 3px;
  padding: 8px 12px;
  display: flex;
  flex-direction: column;
  gap: 5px;

  .group-header {
    display: flex;
    align-items: center;
    gap: 7px;
  }

  .speaker-avatar {
    width: 20px;
    height: 20px;
    border-radius: 50%;
    color: #ffffff;
    font-size: 11px;
    font-weight: 700;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }

  .speaker-chip.is-clickable {
    border: none;
    padding: 2px 8px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    transition: opacity 0.15s ease;
    &:hover {
      opacity: 0.82;
      text-decoration: underline;
    }
  }

  .group-time {
    font-size: 11px;
    color: #94a3b8;
    font-variant-numeric: tabular-nums;
    margin-left: auto;
  }

  .group-lines {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding-left: 27px;
  }

  .transcript-line {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    line-height: 1.55;
    font-size: 13.5px;

    .ts-time {
      flex-shrink: 0;
      /* 容纳 HH:mm:ss 不截断 */
      width: 56px;
      white-space: nowrap;
      font-size: 11px;
      color: #94a3b8;
      font-variant-numeric: tabular-nums;
      margin-top: 3px;
    }

    .ts-content {
      flex: 1;
      color: #1e293b;
      word-break: break-word;
    }

    /* 合并段内其余各句开口时刻的次行，长文本自适应换行 */
    .ts-subtimes {
      display: block;
      margin-top: 2px;
      font-size: 11px;
      color: #94a3b8;
      font-variant-numeric: tabular-nums;
      word-break: break-word;
    }
  }
}

.stream-empty {
  margin: auto;
  max-width: 440px;
  text-align: center;
  font-size: 13px;
  line-height: 1.7;
  color: #94a3b8;
}

.transcript-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 8px;
  background: #f8fafc;
  line-height: 1.55;
  font-size: 13.5px;

  &.is-interim {
    background: #f0f9ff;
    border: 1px dashed #7dd3fc;
    color: #0369a1;
    font-style: italic;
  }

  .ts-time {
    flex-shrink: 0;
    /* 容纳 HH:mm:ss 不截断 */
    width: 56px;
    white-space: nowrap;
    font-size: 11px;
    color: #94a3b8;
    font-variant-numeric: tabular-nums;
    margin-top: 3px;
  }

  /* 临时字幕带开口时刻时的实时标识 */
  .ts-live-tag {
    flex-shrink: 0;
    margin-top: 2px;
    padding: 0 6px;
    border-radius: 6px;
    background: #bae6fd;
    color: #0369a1;
    font-size: 10px;
    font-weight: 700;
    font-style: normal;
    line-height: 16px;
  }

  .speaker-chip {
    flex-shrink: 0;
    padding: 1px 8px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 700;
    &.is-interim-chip {
      background: #bae6fd;
      color: #0369a1;
    }
  }

  .ts-content {
    flex: 1;
    color: #1e293b;
    word-break: break-word;
  }
}

.sim-input-bar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-top: 1px solid #e2e8f0;
  background: #f8fafc;
}

.right-column {
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  overflow: hidden;
}

.right-tabs-header {
  flex-shrink: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;

  .tab-btn {
    border: none;
    background: transparent;
    padding: 12px 10px;
    font-size: 14px;
    font-weight: 600;
    color: #64748b;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    border-bottom: 2px solid transparent;
    transition: all 0.2s ease;

    &.active {
      color: #0f172a;
      background: #ffffff;
      border-bottom-color: #0ea5e9;
    }
  }

  .tab-badge {
    min-width: 19px;
    height: 19px;
    padding: 0 6px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    &.danger {
      background: #ef4444;
      color: #ffffff;
    }
    &.info {
      background: #e0f2fe;
      color: #0369a1;
    }
  }
}

.tab-pane {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.pane-empty {
  margin: auto;
  padding: 24px;
  text-align: center;
  font-size: 13px;
  line-height: 1.7;
  color: #94a3b8;
}

.insights-pane {
  overflow-y: auto;
  padding: 12px;
}

.insight-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.insight-card {
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid #e2e8f0;
  border-left-width: 4px;
  background: #ffffff;
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);

  &.sev-high {
    border-left-color: #ea580c;
    background: linear-gradient(180deg, #fffaf5 0%, #ffffff 45%);
  }

  &.sev-mid {
    border-left-color: #f59e0b;
  }

  &.sev-low {
    border-left-color: #0ea5e9;
  }

  &.is-ignored {
    opacity: 0.65;
  }

  .insight-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 6px;
  }

  .insight-tags {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
  }

  .sev-badge {
    padding: 2px 7px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 700;
    &.high {
      background: #ffedd5;
      color: #c2410c;
    }
    &.mid {
      background: #fef3c7;
      color: #b45309;
    }
    &.low {
      background: #e0f2fe;
      color: #0369a1;
    }
  }

  .insight-time {
    font-size: 11px;
    color: #94a3b8;
    font-variant-numeric: tabular-nums;
  }

  .insight-title {
    margin: 0 0 6px;
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }

  .insight-quote {
    margin: 0 0 6px;
    padding: 6px 10px;
    border-left: 3px solid #cbd5e1;
    background: #f8fafc;
    border-radius: 0 6px 6px 0;
    font-size: 12px;
    color: #475569;
  }

  .insight-content {
    margin: 0 0 8px;
    font-size: 13px;
    line-height: 1.6;
    color: #334155;
  }

  .insight-script {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: 7px 9px;
    border-radius: 8px;
    background: #f0f9ff;
    font-size: 12px;
    color: #0369a1;
    margin-bottom: 8px;

    .script-tag {
      flex-shrink: 0;
      padding: 1px 5px;
      border-radius: 4px;
      background: #0284c7;
      color: #ffffff;
      font-size: 10px;
      font-weight: 700;
    }
  }

  .insight-footer {
    display: flex;
    justify-content: flex-end;
    align-items: center;
    padding-top: 6px;
    border-top: 1px dashed #e2e8f0;
  }

  .fb-actions {
    display: flex;
    gap: 8px;
  }

  .fb-status {
    font-size: 12px;
    font-weight: 600;
    &.accepted {
      color: #047857;
    }
    &.ignored {
      color: #94a3b8;
    }
  }
}

.qa-quick-bar {
  flex-shrink: 0;
  display: flex;
  gap: 8px;
  padding: 10px 12px;
  border-bottom: 1px solid #f1f5f9;
  background: #f8fafc;
}

.qa-stream {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.qa-turn-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.qa-bubble {
  max-width: 92%;
  padding: 9px 12px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.6;

  &.user {
    align-self: flex-end;
    background: #0f172a;
    color: #f8fafc;
    border-bottom-right-radius: 4px;
  }

  &.assistant {
    align-self: flex-start;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    color: #1e293b;
    border-bottom-left-radius: 4px;
  }

  .bubble-meta {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11px;
    margin-bottom: 4px;
    opacity: 0.8;
  }

  .xm-name {
    font-weight: 700;
    color: #0284c7;
  }

  .latency-tag {
    padding: 0 5px;
    border-radius: 4px;
    background: #e0f2fe;
    color: #0369a1;
  }

  .streaming-tag {
    color: #0ea5e9;
    font-weight: 600;
  }

  .bubble-body {
    white-space: pre-wrap;
    word-break: break-word;
  }
}

.interrupted-banner {
  margin-top: 7px;
  padding: 5px 8px;
  border-radius: 6px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #dc2626;
  font-size: 11.5px;
  font-weight: 700;
}

.qa-input-bar {
  flex-shrink: 0;
  display: flex;
  gap: 8px;
  padding: 10px 12px;
  border-top: 1px solid #e2e8f0;
  background: #f8fafc;
}

@keyframes bargePulse {
  0%,
  100% {
    transform: scale(1);
    opacity: 1;
  }
  50% {
    transform: scale(1.4);
    opacity: 0.5;
  }
}

.barge-pop-enter-active,
.barge-pop-leave-active {
  transition: all 0.2s ease;
}

.barge-pop-enter-from,
.barge-pop-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

.mic-status-bar {
  justify-content: space-between;
  background: #f8fafc;
}

.mic-bar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #475569;
  min-width: 0;
}

@media (max-width: 860px) {
  .room-main {
    grid-template-columns: 1fr;
    overflow-y: auto;
  }
}
</style>
