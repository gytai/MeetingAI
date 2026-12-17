<template>
  <div class="app-container openmeeting-dashboard">
    <!-- 1. 顶部工作台 Hero：左侧欢迎与快捷发起 + 右侧小美同学实时待命舞台 -->
    <section class="hero-panel">
      <div class="hero-main">
        <div class="hero-status-row">
          <span
            class="live-pill"
            :class="{ 'is-live': stats.inProgress > 0 }"
          >
            <span class="live-dot" />
            <span>
              {{
                stats.inProgress > 0
                  ? $t('dashboard:statusLive', { count: stats.inProgress })
                  : $t('dashboard:statusReady')
              }}
            </span>
          </span>
          <span class="hero-date">{{ todayLabel }}</span>
        </div>

        <h1 class="hero-greeting">{{ greetingText }}</h1>
        <p class="hero-subtitle">{{ $t('dashboard:heroSubtitle') }}</p>

        <div class="hero-actions">
          <el-button
            v-hasPermi="['meeting:meeting:add']"
            type="primary"
            size="large"
            icon="Plus"
            class="hero-cta-primary"
            @click="openCreateDialog"
          >
            {{ $t('dashboard:createMeeting') }}
          </el-button>

          <el-button
            v-if="latestLiveMeeting"
            type="success"
            plain
            size="large"
            icon="VideoCamera"
            class="hero-cta-secondary"
            @click="enterRoom(latestLiveMeeting.meetingId)"
          >
            {{ $t('dashboard:resumeLiveRoom') }}
          </el-button>
          <el-button
            v-else
            size="large"
            icon="Calendar"
            class="hero-cta-secondary"
            @click="goPath('/meeting/list')"
          >
            {{ $t('dashboard:enterMeetingList') }}
          </el-button>

          <el-button
            size="large"
            text
            icon="Refresh"
            :loading="loading"
            class="hero-refresh-btn"
            @click="loadDashboard"
          >
            {{ $t('dashboard:refresh') }}
          </el-button>
        </div>

        <!-- 正在进行中的会议快速直达条 -->
        <div
          v-if="latestLiveMeeting"
          class="live-spotlight-bar"
          @click="enterRoom(latestLiveMeeting.meetingId)"
        >
          <span class="spotlight-tag">LIVE</span>
          <span class="spotlight-title">{{ latestLiveMeeting.title }}</span>
          <span class="spotlight-meta">
            唤醒词：{{ latestLiveMeeting.wakeWord || '小美同学' }}
          </span>
          <el-icon class="spotlight-arrow"><ArrowRight /></el-icon>
        </div>
      </div>

      <div class="hero-companion">
        <div class="companion-stage-wrap">
          <XiaoMeiAvatar
            :state="stats.inProgress > 0 ? 'listening' : 'listening'"
            :mic-active="stats.inProgress > 0"
            emotion="friendly"
          />
        </div>
        <div class="companion-caption">
          <span>{{ $t('dashboard:avatarCaption') }}</span>
        </div>
      </div>
    </section>

    <!-- 2. 核心指标 4 联卡片（全部由真实接口聚合，支持点击筛选/跳转） -->
    <section class="kpi-grid">
      <div
        class="kpi-card kpi-live"
        role="button"
        tabindex="0"
        @click="focusMeetingTab('live')"
        @keydown.enter="focusMeetingTab('live')"
      >
        <div class="kpi-top">
          <span class="kpi-label">{{ $t('dashboard:kpiLive') }}</span>
          <span class="kpi-icon-wrap">
            <el-icon><VideoCamera /></el-icon>
          </span>
        </div>
        <div class="kpi-value-row">
          <span class="kpi-value">{{ stats.inProgress }}</span>
          <span class="kpi-badge">{{ $t('dashboard:kpiLiveBadge') }}</span>
        </div>
      </div>

      <div
        class="kpi-card kpi-total"
        role="button"
        tabindex="0"
        @click="goPath('/meeting/list')"
        @keydown.enter="goPath('/meeting/list')"
      >
        <div class="kpi-top">
          <span class="kpi-label">{{ $t('dashboard:kpiTotal') }}</span>
          <span class="kpi-icon-wrap">
            <el-icon><Calendar /></el-icon>
          </span>
        </div>
        <div class="kpi-value-row">
          <span class="kpi-value">{{ stats.totalMeetings }}</span>
          <span class="kpi-sub">
            {{ $t('dashboard:kpiMinutesReady', { count: stats.minutesReady }) }}
          </span>
        </div>
      </div>

      <div
        class="kpi-card kpi-actions"
        role="button"
        tabindex="0"
        @click="goPath('/meeting/action')"
        @keydown.enter="goPath('/meeting/action')"
      >
        <div class="kpi-top">
          <span class="kpi-label">{{ $t('dashboard:kpiOpenActions') }}</span>
          <span class="kpi-icon-wrap">
            <el-icon><List /></el-icon>
          </span>
        </div>
        <div class="kpi-value-row">
          <span class="kpi-value">{{ stats.openActions }}</span>
          <span class="kpi-sub">
            {{
              $t('dashboard:kpiHighPriority', {
                high: stats.highPriorityActions,
                rate: stats.actionCompletionRate,
              })
            }}
          </span>
        </div>
      </div>

      <div
        class="kpi-card kpi-minutes"
        role="button"
        tabindex="0"
        @click="focusMeetingTab('pending')"
        @keydown.enter="focusMeetingTab('pending')"
      >
        <div class="kpi-top">
          <span class="kpi-label">{{ $t('dashboard:kpiNeedMinutes') }}</span>
          <span class="kpi-icon-wrap">
            <el-icon><Document /></el-icon>
          </span>
        </div>
        <div class="kpi-value-row">
          <span class="kpi-value">{{ stats.needRegenerate }}</span>
          <span class="kpi-badge">{{ $t('dashboard:kpiNeedMinutesBadge') }}</span>
        </div>
      </div>
    </section>

    <!-- 3. 主工作区：左侧（会议列表 + 全链路能力） / 右侧（待办行动项 + AI 引擎就绪态） -->
    <section class="workbench-grid">
      <!-- 左侧主栏 -->
      <div class="workbench-left">
        <!-- 3A. 最近与进行中的会议 -->
        <div
          ref="meetingsPanelRef"
          class="glass-panel meetings-panel"
        >
          <div class="panel-header">
            <div class="panel-title-group">
              <h2 class="panel-title">{{ $t('dashboard:recentMeetings') }}</h2>
              <div class="filter-pills">
                <button
                  v-for="tab in meetingTabs"
                  :key="tab.value"
                  type="button"
                  class="filter-pill"
                  :class="{ 'is-active': meetingFilter === tab.value }"
                  @click="meetingFilter = tab.value"
                >
                  <span>{{ tab.label }}</span>
                  <span
                    v-if="tab.count > 0"
                    class="pill-count"
                  >
                    {{ tab.count }}
                  </span>
                </button>
              </div>
            </div>
            <el-button
              link
              type="primary"
              @click="goPath('/meeting/list')"
            >
              {{ $t('dashboard:viewAll') }}
              <el-icon class="el-icon--right"><ArrowRight /></el-icon>
            </el-button>
          </div>

          <el-skeleton
            v-if="loading && meetings.length === 0"
            :rows="5"
            animated
            class="panel-skeleton"
          />

          <div
            v-else-if="filteredMeetings.length === 0"
            class="panel-empty"
          >
            <el-empty
              :description="$t('dashboard:emptyMeetings')"
              :image-size="76"
            >
              <el-button
                v-hasPermi="['meeting:meeting:add']"
                type="primary"
                icon="Plus"
                @click="openCreateDialog"
              >
                {{ $t('dashboard:createFirstMeeting') }}
              </el-button>
            </el-empty>
          </div>

          <div
            v-else
            class="meeting-feed"
          >
            <article
              v-for="item in filteredMeetings"
              :key="item.meetingId"
              class="meeting-row"
              :class="{ 'is-live-row': item.status === '1' }"
            >
              <div class="meeting-row-main">
                <div class="meeting-row-head">
                  <el-tag
                    :type="meetingStatusTagType(item.status)"
                    :effect="item.status === '1' ? 'dark' : 'light'"
                    size="small"
                    class="status-tag"
                  >
                    <span
                      v-if="item.status === '1'"
                      class="inline-live-dot"
                    />
                    {{ meetingStatusLabel(item.status) }}
                  </el-tag>
                  <h3
                    class="meeting-row-title"
                    @click="enterRoom(item.meetingId)"
                  >
                    {{ item.title }}
                  </h3>
                  <el-tag
                    v-if="item.needsMinutesRegenerate"
                    type="warning"
                    size="small"
                    effect="plain"
                  >
                    {{ item.minutesSyncStatus === 'missing' ? '待生成纪要' : '待更新纪要' }}
                  </el-tag>
                  <el-tag
                    v-else-if="item.latestMinutesVersion"
                    type="success"
                    size="small"
                    effect="plain"
                  >
                    纪要 v{{ item.latestMinutesVersion }}
                  </el-tag>
                </div>

                <p
                  v-if="item.description"
                  class="meeting-row-desc"
                >
                  {{ item.description }}
                </p>

                <div class="meeting-row-meta">
                  <span class="meta-chip">
                    <el-icon><Microphone /></el-icon>
                    {{ item.wakeWord || '小美同学' }}
                  </span>
                  <span class="meta-chip">
                    <el-icon><ChatDotRound /></el-icon>
                    {{ interjectLabel(item.interjectMode) }}
                  </span>
                  <span
                    v-if="item.feishuChatName || item.feishuChatId"
                    class="meta-chip"
                  >
                    <el-icon><Promotion /></el-icon>
                    {{ item.feishuChatName || item.feishuChatId }}
                  </span>
                  <span class="meta-chip meta-time">
                    <el-icon><Clock /></el-icon>
                    {{ formatDateTime(item.createTime) }}
                  </span>
                </div>
              </div>

              <div class="meeting-row-actions">
                <el-button
                  type="primary"
                  size="small"
                  icon="VideoCamera"
                  @click="enterRoom(item.meetingId)"
                >
                  {{ $t('dashboard:enterRoom') }}
                </el-button>
                <el-button
                  v-if="item.needsMinutesRegenerate"
                  type="warning"
                  plain
                  size="small"
                  icon="MagicStick"
                  :loading="regeneratingId === item.meetingId"
                  @click="handleGenerateMinutes(item)"
                >
                  {{
                    item.minutesSyncStatus === 'missing'
                      ? $t('dashboard:generateMinutes')
                      : $t('dashboard:regenerateMinutes')
                  }}
                </el-button>
                <el-button
                  v-else
                  type="success"
                  plain
                  size="small"
                  icon="Document"
                  @click="openMinutes(item.meetingId)"
                >
                  {{ $t('dashboard:viewMinutes') }}
                </el-button>
              </div>
            </article>
          </div>
        </div>

        <!-- 3B. 智能会议全链路工作流 -->
        <div class="glass-panel workflow-panel">
          <div class="panel-header">
            <h2 class="panel-title">{{ $t('dashboard:workflowTitle') }}</h2>
          </div>
          <div class="workflow-grid">
            <button
              type="button"
              class="workflow-card"
              @click="openCreateDialog"
            >
              <div class="workflow-step-head">
                <span class="step-index">01</span>
                <el-icon class="step-icon"><EditPen /></el-icon>
              </div>
              <div class="workflow-card-title">{{ $t('dashboard:workflowStep1Title') }}</div>
              <div class="workflow-card-desc">{{ $t('dashboard:workflowStep1Desc') }}</div>
            </button>

            <button
              type="button"
              class="workflow-card"
              @click="
                latestLiveMeeting
                  ? enterRoom(latestLiveMeeting.meetingId)
                  : goPath('/meeting/list')
              "
            >
              <div class="workflow-step-head">
                <span class="step-index">02</span>
                <el-icon class="step-icon"><Headset /></el-icon>
              </div>
              <div class="workflow-card-title">{{ $t('dashboard:workflowStep2Title') }}</div>
              <div class="workflow-card-desc">{{ $t('dashboard:workflowStep2Desc') }}</div>
            </button>

            <button
              type="button"
              class="workflow-card"
              @click="
                latestMinutesMeeting
                  ? openMinutes(latestMinutesMeeting.meetingId)
                  : goPath('/meeting/list')
              "
            >
              <div class="workflow-step-head">
                <span class="step-index">03</span>
                <el-icon class="step-icon"><DocumentChecked /></el-icon>
              </div>
              <div class="workflow-card-title">{{ $t('dashboard:workflowStep3Title') }}</div>
              <div class="workflow-card-desc">{{ $t('dashboard:workflowStep3Desc') }}</div>
            </button>

            <button
              type="button"
              class="workflow-card"
              @click="goPath('/meeting/action')"
            >
              <div class="workflow-step-head">
                <span class="step-index">04</span>
                <el-icon class="step-icon"><Promotion /></el-icon>
              </div>
              <div class="workflow-card-title">{{ $t('dashboard:workflowStep4Title') }}</div>
              <div class="workflow-card-desc">{{ $t('dashboard:workflowStep4Desc') }}</div>
            </button>
          </div>
        </div>
      </div>

      <!-- 右侧副栏 -->
      <div class="workbench-right">
        <!-- 3C. 待办行动项中心 -->
        <div class="glass-panel actions-panel">
          <div class="panel-header">
            <div class="panel-title-group">
              <h2 class="panel-title">{{ $t('dashboard:actionCenter') }}</h2>
            </div>
            <el-button
              link
              type="primary"
              @click="goPath('/meeting/action')"
            >
              {{ $t('dashboard:actionManageAll') }}
              <el-icon class="el-icon--right"><ArrowRight /></el-icon>
            </el-button>
          </div>

          <div
            v-if="actions.length > 0"
            class="action-progress-bar"
          >
            <div class="progress-meta">
              <span>
                {{
                  $t('dashboard:actionProgress', {
                    done: stats.doneActions,
                    total: stats.totalActions,
                  })
                }}
              </span>
              <span class="progress-pct">{{ stats.actionCompletionRate }}%</span>
            </div>
            <el-progress
              :percentage="stats.actionCompletionRate"
              :stroke-width="6"
              :show-text="false"
            />
          </div>

          <div class="filter-pills compact-pills">
            <button
              v-for="tab in actionTabs"
              :key="tab.value"
              type="button"
              class="filter-pill"
              :class="{ 'is-active': actionFilter === tab.value }"
              @click="actionFilter = tab.value"
            >
              <span>{{ tab.label }}</span>
              <span
                v-if="tab.count > 0"
                class="pill-count"
              >
                {{ tab.count }}
              </span>
            </button>
          </div>

          <el-skeleton
            v-if="loading && actions.length === 0"
            :rows="4"
            animated
            class="panel-skeleton"
          />

          <div
            v-else-if="filteredActions.length === 0"
            class="panel-empty compact-empty"
          >
            <el-empty
              :description="$t('dashboard:actionEmpty')"
              :image-size="60"
            />
          </div>

          <div
            v-else
            class="action-list"
          >
            <div
              v-for="act in filteredActions"
              :key="act.actionId"
              class="action-row"
              :class="{ 'is-done': act.status === '2' }"
            >
              <button
                type="button"
                class="action-check-btn"
                :class="{ 'is-checked': act.status === '2' }"
                :disabled="togglingActionId === act.actionId"
                :title="act.status === '2' ? '标记为待处理' : '标记为已完成'"
                @click="toggleActionDone(act)"
              >
                <el-icon v-if="act.status === '2'"><Check /></el-icon>
              </button>

              <div class="action-body">
                <div class="action-title-line">
                  <span class="action-title">{{ act.taskTitle }}</span>
                  <el-tag
                    :type="priorityTagType(act.priority)"
                    size="small"
                    effect="plain"
                  >
                    {{ priorityLabel(act.priority) }}
                  </el-tag>
                </div>
                <div class="action-meta-line">
                  <span>{{ act.assigneeName || $t('dashboard:actionUnassigned') }}</span>
                  <span v-if="act.dueDate">· {{ act.dueDate }}</span>
                  <button
                    type="button"
                    class="meeting-link-btn"
                    @click="openMinutes(act.meetingId)"
                  >
                    · {{ act.meetingTitle || `会议 #${act.meetingId}` }}
                  </button>
                </div>
              </div>

              <div class="action-feishu">
                <el-tag
                  v-if="act.feishuTaskGuid"
                  type="success"
                  size="small"
                  effect="light"
                >
                  {{ $t('dashboard:actionSyncedFeishu') }}
                </el-tag>
                <el-button
                  v-else
                  link
                  type="primary"
                  size="small"
                  :loading="syncingActionId === act.actionId"
                  @click="handleSyncActionFeishu(act)"
                >
                  {{ $t('dashboard:actionSyncFeishu') }}
                </el-button>
              </div>
            </div>
          </div>
        </div>

        <!-- 3D. AI 引擎与飞书联动状态卡片 -->
        <div class="glass-panel engine-panel">
          <div class="panel-header">
            <h2 class="panel-title">{{ $t('dashboard:engineTitle') }}</h2>
            <el-button
              v-hasPermi="['meeting:config:list']"
              link
              type="primary"
              @click="goPath('/meeting/config')"
            >
              {{ $t('dashboard:engineConfig') }}
              <el-icon class="el-icon--right"><ArrowRight /></el-icon>
            </el-button>
          </div>

          <div
            v-if="aiConfigDenied"
            class="engine-denied"
          >
            {{ $t('dashboard:engineNoPerm') }}
          </div>

          <template v-else-if="aiConfig">
            <div class="engine-grid">
              <div class="engine-item">
                <span class="engine-k">{{ $t('dashboard:engineMode') }}</span>
                <span class="engine-v">
                  <el-tag
                    :type="effectiveModeTagType"
                    size="small"
                    effect="dark"
                  >
                    {{ effectiveModeLabel }}
                  </el-tag>
                </span>
              </div>
              <div class="engine-item">
                <span class="engine-k">{{ $t('dashboard:engineFeishu') }}</span>
                <span class="engine-v">
                  <el-tag
                    :type="aiConfig.feishuMode === 'real' ? 'success' : 'info'"
                    size="small"
                    effect="light"
                  >
                    {{ aiConfig.feishuMode === 'real' ? '真实飞书' : '模拟模式' }}
                  </el-tag>
                </span>
              </div>
              <div class="engine-item">
                <span class="engine-k">{{ $t('dashboard:engineFastModel') }}</span>
                <span
                  class="engine-v mono"
                  :title="aiConfig.llmFastModel"
                >
                  {{ aiConfig.llmFastModel || '-' }}
                </span>
              </div>
              <div class="engine-item">
                <span class="engine-k">{{ $t('dashboard:engineStrongModel') }}</span>
                <span
                  class="engine-v mono"
                  :title="aiConfig.llmStrongModel"
                >
                  {{ aiConfig.llmStrongModel || '-' }}
                </span>
              </div>
              <div class="engine-item engine-item-wide">
                <span class="engine-k">{{ $t('dashboard:engineVoice') }}</span>
                <span class="engine-v mono">
                  {{ aiConfig.asrProvider || 'aliyun_paraformer' }} · {{ aiConfig.ttsVoice || 'default' }}
                </span>
              </div>
            </div>

            <div
              v-if="testResult"
              class="engine-test-banner"
              :class="testResultOk ? 'is-ok' : 'is-warn'"
            >
              <span v-if="testResult.llmMessage">
                大模型：{{ testResult.llmMessage }} ({{ testResult.llmLatencyMs ?? testResult.latencyMs ?? 0 }}ms)
              </span>
              <span v-if="testResult.feishuMessage">
                飞书：{{ testResult.feishuMessage }} ({{ testResult.feishuLatencyMs ?? 0 }}ms)
              </span>
              <span v-if="!testResult.llmMessage && testResult.message">
                {{ testResult.message }}
              </span>
            </div>

            <div class="engine-footer">
              <el-button
                size="small"
                icon="Connection"
                :loading="testingEngine"
                @click="handleTestEngine"
              >
                {{ testingEngine ? $t('dashboard:engineTesting') : $t('dashboard:engineTest') }}
              </el-button>
              <span class="engine-hint">
                慢脑周期 {{ aiConfig.slowBrainInterval }}s · 追问窗口 {{ aiConfig.followupWindow }}s
              </span>
            </div>
          </template>

          <el-skeleton
            v-else
            :rows="3"
            animated
            class="panel-skeleton"
          />
        </div>
      </div>
    </section>

    <!-- 4. 快速发起会议对话框 -->
    <el-dialog
      v-model="createDialogOpen"
      :title="$t('dashboard:dialogCreateTitle')"
      width="620px"
      append-to-body
      destroy-on-close
    >
      <el-form
        ref="createFormRef"
        :model="createForm"
        :rules="createRules"
        label-width="108px"
      >
        <el-form-item
          label="会议主题"
          prop="title"
        >
          <el-input
            v-model="createForm.title"
            placeholder="例如：Q2 产品路线图与预算评审会"
            maxlength="128"
            show-word-limit
          />
        </el-form-item>

        <el-form-item
          label="会议说明"
          prop="description"
        >
          <el-input
            v-model="createForm.description"
            type="textarea"
            :rows="2"
            placeholder="简要说明会议背景、议程或关键目标"
            maxlength="500"
          />
        </el-form-item>

        <el-form-item
          label="会前预设规则"
          prop="contextRules"
        >
          <div class="rules-editor">
            <div class="rules-toolbar">
              <span class="rules-hint">慢思考脑将对照此规则检测超支、排期冲突与遗漏</span>
              <el-button
                link
                type="primary"
                size="small"
                @click="fillExampleRules"
              >
                填充示例规则
              </el-button>
            </div>
            <el-input
              v-model="createForm.contextRules"
              type="textarea"
              :rows="3"
              placeholder="每行一条规则，例如：1. 本季度总预算不超过 10 万元..."
            />
          </div>
        </el-form-item>

        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item
              label="语音唤醒词"
              prop="wakeWord"
            >
              <el-input
                v-model="createForm.wakeWord"
                placeholder="默认：小美同学"
                maxlength="32"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item
              label="插话策略"
              prop="interjectMode"
            >
              <el-select
                v-model="createForm.interjectMode"
                style="width: 100%"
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
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item
          label="关联飞书群"
          prop="feishuChatId"
        >
          <el-select
            v-model="createForm.feishuChatId"
            placeholder="选择散会后推送纪要卡片的飞书群（可选）"
            clearable
            filterable
            allow-create
            style="width: 100%"
            @change="handleChatChange"
          >
            <el-option
              v-for="chat in feishuChats"
              :key="chat.chatId"
              :label="`${chat.name} (${chat.chatId})`"
              :value="chat.chatId"
            />
          </el-select>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="createDialogOpen = false">取消</el-button>
        <el-button
          :loading="creating && !enterAfterCreate"
          @click="submitCreate(false)"
        >
          {{ $t('dashboard:saveOnly') }}
        </el-button>
        <el-button
          type="primary"
          icon="VideoCamera"
          :loading="creating && enterAfterCreate"
          @click="submitCreate(true)"
        >
          {{ $t('dashboard:saveAndEnter') }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts" name="Index">
import { computed, onMounted, reactive, ref, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import { t } from '@/i18n/adapter'
import useUserStore from '@/store/modules/user'
import modal from '@/plugins/modal'
import { parseTime } from '@/utils/ruoyi'
import XiaoMeiAvatar from '@/components/MeetingAvatar/XiaoMeiAvatar.vue'
import {
  addMeeting,
  generateMeetingMinutes,
  getMeetingAIConfig,
  listFeishuChats,
  listMeetingActions,
  listMeetings,
  syncActionToFeishu,
  testMeetingAIConfig,
  unwrapListResponse,
  updateMeetingAction,
  type AIConfigTestResult,
  type ActionItem,
  type ActionPriority,
  type FeishuChatItem,
  type InterjectMode,
  type MeetingAIConfig,
  type MeetingForm,
  type MeetingItem,
  type MeetingStatus,
} from '@/api/meeting'

type MeetingTabKey = 'all' | 'live' | 'pending' | 'done'
type ActionTabKey = 'open' | 'high' | 'done'

const router = useRouter()
const userStore = useUserStore()

const loading = ref(false)
const meetings = ref<MeetingItem[]>([])
const totalMeetingsCount = ref(0)
const actions = ref<ActionItem[]>([])
const totalActionsCount = ref(0)

const aiConfig = ref<MeetingAIConfig | null>(null)
const aiConfigDenied = ref(false)
const testingEngine = ref(false)
const testResult = ref<AIConfigTestResult | null>(null)

const meetingFilter = ref<MeetingTabKey>('all')
const actionFilter = ref<ActionTabKey>('open')

const regeneratingId = ref<number | null>(null)
const togglingActionId = ref<number | null>(null)
const syncingActionId = ref<number | null>(null)

const meetingsPanelRef = useTemplateRef<HTMLElement>('meetingsPanelRef')

/* ==================== 顶部问候与日期 ==================== */

const displayName = computed(() => userStore.nickName || userStore.name || '同事')

const greetingText = computed(() => {
  const hour = new Date().getHours()
  if (hour < 11) return t('dashboard:greetingMorning', { name: displayName.value })
  if (hour < 14) return t('dashboard:greetingNoon', { name: displayName.value })
  if (hour < 18) return t('dashboard:greetingAfternoon', { name: displayName.value })
  return t('dashboard:greetingEvening', { name: displayName.value })
})

const todayLabel = computed(() => {
  const now = new Date()
  const weekdays = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六']
  return `${now.getFullYear()}年${now.getMonth() + 1}月${now.getDate()}日 · ${weekdays[now.getDay()]}`
})

/* ==================== 统计指标 ==================== */

const stats = computed(() => {
  const inProgress = meetings.value.filter((m) => m.status === '1').length
  const minutesReady = meetings.value.filter(
    (m) => m.status === '3' || Boolean(m.latestMinutesVersion)
  ).length
  const needRegenerate = meetings.value.filter((m) => Boolean(m.needsMinutesRegenerate)).length

  const totalActions = Math.max(totalActionsCount.value, actions.value.length)
  const openActions = actions.value.filter((a) => a.status === '0' || a.status === '1').length
  const doneActions = actions.value.filter((a) => a.status === '2').length
  const highPriorityActions = actions.value.filter(
    (a) => (a.status === '0' || a.status === '1') && a.priority === '1'
  ).length
  const actionCompletionRate =
    totalActions > 0 ? Math.round((doneActions / totalActions) * 100) : 0

  return {
    totalMeetings: Math.max(totalMeetingsCount.value, meetings.value.length),
    inProgress,
    minutesReady,
    needRegenerate,
    totalActions,
    openActions,
    doneActions,
    highPriorityActions,
    actionCompletionRate,
  }
})

const latestLiveMeeting = computed(() => meetings.value.find((m) => m.status === '1') || null)

const latestMinutesMeeting = computed(
  () =>
    meetings.value.find((m) => m.status === '3' || Boolean(m.latestMinutesVersion)) ||
    meetings.value[0] ||
    null
)

/* ==================== 会议与待办筛选 ==================== */

const meetingTabs = computed(() => [
  { value: 'all' as MeetingTabKey, label: t('dashboard:tabAll'), count: meetings.value.length },
  {
    value: 'live' as MeetingTabKey,
    label: t('dashboard:tabLive'),
    count: stats.value.inProgress,
  },
  {
    value: 'pending' as MeetingTabKey,
    label: t('dashboard:tabPendingMinutes'),
    count: stats.value.needRegenerate,
  },
  {
    value: 'done' as MeetingTabKey,
    label: t('dashboard:tabDoneMinutes'),
    count: stats.value.minutesReady,
  },
])

const filteredMeetings = computed(() => {
  let list = [...meetings.value]
  if (meetingFilter.value === 'live') {
    list = list.filter((m) => m.status === '1')
  } else if (meetingFilter.value === 'pending') {
    list = list.filter((m) => Boolean(m.needsMinutesRegenerate))
  } else if (meetingFilter.value === 'done') {
    list = list.filter((m) => m.status === '3' || Boolean(m.latestMinutesVersion))
  }
  // 进行中的会议始终排最前，其余按 ID/时间倒序
  list.sort((a, b) => {
    if (a.status === '1' && b.status !== '1') return -1
    if (b.status === '1' && a.status !== '1') return 1
    return (b.meetingId || 0) - (a.meetingId || 0)
  })
  return list.slice(0, 6)
})

const actionTabs = computed(() => [
  { value: 'open' as ActionTabKey, label: t('dashboard:actionTabOpen'), count: stats.value.openActions },
  {
    value: 'high' as ActionTabKey,
    label: t('dashboard:actionTabHigh'),
    count: stats.value.highPriorityActions,
  },
  { value: 'done' as ActionTabKey, label: t('dashboard:actionTabDone'), count: stats.value.doneActions },
])

const filteredActions = computed(() => {
  let list = [...actions.value]
  if (actionFilter.value === 'open') {
    list = list.filter((a) => a.status === '0' || a.status === '1')
  } else if (actionFilter.value === 'high') {
    list = list.filter((a) => (a.status === '0' || a.status === '1') && a.priority === '1')
  } else {
    list = list.filter((a) => a.status === '2')
  }
  list.sort((a, b) => {
    const pDiff = Number(a.priority || 2) - Number(b.priority || 2)
    if (pDiff !== 0) return pDiff
    return (b.actionId || 0) - (a.actionId || 0)
  })
  return list.slice(0, 6)
})

/* ==================== AI 引擎展示辅助 ==================== */

const effectiveModeLabel = computed(() => {
  const mode = (aiConfig.value?.effectiveMode || aiConfig.value?.mode || 'auto').toLowerCase()
  if (mode === 'cloud') return '云端实时'
  if (mode === 'mock') return '模拟演示'
  return '自动模式'
})

const effectiveModeTagType = computed<'success' | 'warning' | 'info'>(() => {
  const mode = (aiConfig.value?.effectiveMode || aiConfig.value?.mode || 'auto').toLowerCase()
  if (mode === 'cloud') return 'success'
  if (mode === 'mock') return 'warning'
  return 'info'
})

const testResultOk = computed(() => {
  if (!testResult.value) return false
  const llmOk = testResult.value.llmOk !== false
  const feishuOk = testResult.value.feishuOk !== false
  return llmOk && feishuOk
})

/* ==================== 数据加载 ==================== */

async function loadDashboard() {
  loading.value = true
  try {
    const [meetingRes, actionRes, configRes] = await Promise.allSettled([
      listMeetings({ pageNum: 1, pageSize: 100 }),
      listMeetingActions({ pageNum: 1, pageSize: 100 }),
      getMeetingAIConfig(),
    ])

    if (meetingRes.status === 'fulfilled') {
      meetings.value = meetingRes.value.rows || []
      totalMeetingsCount.value = meetingRes.value.total ?? meetings.value.length
    }

    if (actionRes.status === 'fulfilled') {
      actions.value = actionRes.value.rows || []
      totalActionsCount.value = actionRes.value.total ?? actions.value.length
    }

    if (configRes.status === 'fulfilled' && configRes.value?.data) {
      aiConfig.value = configRes.value.data
      aiConfigDenied.value = false
    } else if (configRes.status === 'rejected') {
      aiConfigDenied.value = true
    }
  } finally {
    loading.value = false
  }
}

/* ==================== 快捷交互 ==================== */

function goPath(path: string) {
  router.push(path)
}

function enterRoom(meetingId: number) {
  router.push(`/meeting/room/${meetingId}`)
}

function openMinutes(meetingId: number) {
  router.push(`/meeting/minutes/${meetingId}`)
}

function focusMeetingTab(tab: MeetingTabKey) {
  meetingFilter.value = tab
  meetingsPanelRef.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
}

async function handleGenerateMinutes(row: MeetingItem) {
  regeneratingId.value = row.meetingId
  try {
    await generateMeetingMinutes(row.meetingId)
    modal.msgSuccess(`「${row.title}」纪要已生成`)
    await loadDashboard()
  } catch {
    // 全局拦截器已处理提示
  } finally {
    regeneratingId.value = null
  }
}

async function toggleActionDone(act: ActionItem) {
  togglingActionId.value = act.actionId
  const nextStatus = act.status === '2' ? '0' : '2'
  try {
    await updateMeetingAction({
      actionId: act.actionId,
      meetingId: act.meetingId,
      minutesId: act.minutesId ?? null,
      taskTitle: act.taskTitle,
      taskDetail: act.taskDetail || '',
      assigneeName: act.assigneeName || '',
      assigneeUserId: act.assigneeUserId ?? null,
      feishuOpenId: act.feishuOpenId || '',
      priority: act.priority,
      dueDate: act.dueDate ?? null,
      status: nextStatus,
    })
    act.status = nextStatus
    modal.msgSuccess(nextStatus === '2' ? '待办已标记完成' : '待办已恢复为待处理')
  } finally {
    togglingActionId.value = null
  }
}

async function handleSyncActionFeishu(act: ActionItem) {
  syncingActionId.value = act.actionId
  try {
    const res = await syncActionToFeishu(act.actionId)
    if (res.data?.feishuTaskGuid) {
      act.feishuTaskGuid = res.data.feishuTaskGuid
    }
    modal.msgSuccess('待办已同步至飞书任务')
  } finally {
    syncingActionId.value = null
  }
}

async function handleTestEngine() {
  testingEngine.value = true
  try {
    const res = await testMeetingAIConfig()
    testResult.value = res.data || null
    if (testResultOk.value) {
      modal.msgSuccess('AI 引擎连通性检测通过')
    } else {
      modal.msgWarning('连通性检测存在异常，请查看详情')
    }
  } finally {
    testingEngine.value = false
  }
}

/* ==================== 快速建会弹窗 ==================== */

const createDialogOpen = ref(false)
const creating = ref(false)
const enterAfterCreate = ref(false)
const feishuChats = ref<FeishuChatItem[]>([])
const createFormRef = useTemplateRef<FormInstance>('createFormRef')

const createForm = reactive<MeetingForm>({
  title: '',
  description: '',
  contextRules: '',
  wakeWord: '小美同学',
  interjectMode: '2',
  severityThreshold: 7,
  cooldownSeconds: 90,
  feishuChatId: '',
  feishuChatName: '',
  remark: '',
})

const createRules: FormRules<MeetingForm> = {
  title: [{ required: true, message: '请输入会议主题', trigger: 'blur' }],
  wakeWord: [{ required: true, message: '请输入语音唤醒词', trigger: 'blur' }],
}

async function openCreateDialog() {
  createForm.title = ''
  createForm.description = ''
  createForm.contextRules = ''
  createForm.wakeWord = '小美同学'
  createForm.interjectMode = '2'
  createForm.severityThreshold = 7
  createForm.cooldownSeconds = 90
  createForm.feishuChatId = ''
  createForm.feishuChatName = ''
  createDialogOpen.value = true

  if (feishuChats.value.length === 0) {
    try {
      const res = await listFeishuChats()
      feishuChats.value = unwrapListResponse(res)
    } catch {
      feishuChats.value = []
    }
  }
}

function fillExampleRules() {
  createForm.contextRules = [
    '1. 本季度营销与硬件研发总预算不得超过 10 万元，超支需提前提醒。',
    '2. 所有上线排期需预留至少 5 个工作日的 QA 测试与合规验收窗口。',
    '3. 关键行动项必须明确唯一负责人和截止日期。',
  ].join('\n')
}

function handleChatChange(chatId: string) {
  const found = feishuChats.value.find((c) => c.chatId === chatId)
  createForm.feishuChatName = found ? found.name : chatId || ''
}

async function submitCreate(enterImmediately: boolean) {
  const valid = await createFormRef.value?.validate().catch(() => false)
  if (!valid) return
  creating.value = true
  enterAfterCreate.value = enterImmediately
  try {
    const res = await addMeeting({ ...createForm })
    const createdId = res.data?.meetingId
    createDialogOpen.value = false
    modal.msgSuccess('会议创建成功')
    if (enterImmediately && createdId) {
      enterRoom(createdId)
    } else {
      await loadDashboard()
    }
  } finally {
    creating.value = false
  }
}

/* ==================== 格式化工具 ==================== */

function meetingStatusLabel(status: MeetingStatus): string {
  const map: Record<MeetingStatus, string> = {
    '0': '未开始',
    '1': '进行中',
    '2': '已结束',
    '3': '纪要已生成',
  }
  return map[status] || status
}

function meetingStatusTagType(
  status: MeetingStatus
): 'info' | 'success' | 'warning' | 'primary' {
  const map: Record<MeetingStatus, 'info' | 'success' | 'warning' | 'primary'> = {
    '0': 'info',
    '1': 'success',
    '2': 'warning',
    '3': 'primary',
  }
  return map[status] || 'info'
}

function interjectLabel(mode: InterjectMode): string {
  const map: Record<InterjectMode, string> = {
    '0': '静默记录',
    '1': '弹窗举手',
    '2': '主动语音插话',
  }
  return map[mode] || mode
}

function priorityLabel(priority: ActionPriority): string {
  const map: Record<ActionPriority, string> = {
    '1': '高',
    '2': '中',
    '3': '低',
  }
  return map[priority] || '中'
}

function priorityTagType(priority: ActionPriority): 'danger' | 'warning' | 'info' {
  const map: Record<ActionPriority, 'danger' | 'warning' | 'info'> = {
    '1': 'danger',
    '2': 'warning',
    '3': 'info',
  }
  return map[priority] || 'info'
}

function formatDateTime(value?: string | null): string {
  if (!value) return '-'
  return parseTime(value, '{m}-{d} {h}:{i}') || value
}

onMounted(() => {
  loadDashboard()
})
</script>

<style scoped lang="scss">
.openmeeting-dashboard {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding-bottom: 24px;
}

/* ==================== 1. Hero Command Strip ==================== */
.hero-panel {
  display: grid;
  grid-template-columns: minmax(0, 1.75fr) minmax(240px, 0.85fr);
  gap: 20px;
  align-items: center;
  padding: 24px 28px;
  border-radius: 20px;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-light);
  box-shadow: 0 6px 24px -12px rgba(15, 23, 42, 0.08);
}

.hero-main {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.hero-status-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.live-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  color: var(--el-color-primary);
  background: rgba(14, 165, 233, 0.1);
  border: 1px solid rgba(14, 165, 233, 0.24);

  .live-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #0ea5e9;
  }

  &.is-live {
    color: #047857;
    background: rgba(16, 185, 129, 0.12);
    border-color: rgba(16, 185, 129, 0.3);

    .live-dot {
      background: #10b981;
      box-shadow: 0 0 0 4px rgba(16, 185, 129, 0.2);
      animation: livePulse 1.8s ease-in-out infinite;
    }
  }
}

.hero-date {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.hero-greeting {
  margin: 0;
  font-size: 28px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: -0.02em;
  color: var(--el-text-color-primary);
}

.hero-subtitle {
  margin: 0;
  max-width: 620px;
  font-size: 14px;
  line-height: 1.6;
  color: var(--el-text-color-secondary);
}

.hero-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-top: 4px;
}

.live-spotlight-bar {
  margin-top: 4px;
  display: inline-flex;
  align-items: center;
  gap: 10px;
  max-width: 100%;
  padding: 9px 14px;
  border-radius: 12px;
  background: rgba(16, 185, 129, 0.08);
  border: 1px solid rgba(16, 185, 129, 0.24);
  cursor: pointer;
  transition:
    transform 0.2s ease,
    background 0.2s ease;

  &:hover {
    transform: translateY(-1px);
    background: rgba(16, 185, 129, 0.13);
  }

  .spotlight-tag {
    flex-shrink: 0;
    padding: 2px 7px;
    border-radius: 6px;
    background: #10b981;
    color: #fff;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
  }

  .spotlight-title {
    font-size: 13px;
    font-weight: 600;
    color: var(--el-text-color-primary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .spotlight-meta {
    flex-shrink: 0;
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }

  .spotlight-arrow {
    flex-shrink: 0;
    margin-left: auto;
    color: #059669;
  }
}

.hero-companion {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
}

.companion-stage-wrap {
  width: 100%;
  max-width: 290px;
  overflow: hidden;
  border-radius: 18px;

  :deep(.xiaomei-avatar-stage) {
    padding: 10px 12px 6px;
    border-radius: 18px;
  }

  :deep(.stage-badges) {
    gap: 6px;
    margin-bottom: 2px;
  }

  :deep(.renderer-tag) {
    display: none;
  }

  :deep(.avatar-canvas-wrap) {
    width: 156px;
    height: 156px;
  }

  :deep(.avatar-svg) {
    width: 146px;
    height: 146px;
  }
}

.companion-caption {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  text-align: center;
}

/* ==================== 2. KPI 4-Card Strip ==================== */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.kpi-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 18px;
  border-radius: 16px;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-light);
  border-left: 4px solid var(--el-color-primary);
  cursor: pointer;
  transition:
    transform 0.2s ease,
    box-shadow 0.2s ease;

  &:hover {
    transform: translateY(-2px);
    box-shadow: 0 10px 24px -10px rgba(15, 23, 42, 0.12);
  }

  .kpi-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  .kpi-label {
    font-size: 13px;
    font-weight: 500;
    color: var(--el-text-color-secondary);
  }

  .kpi-icon-wrap {
    width: 32px;
    height: 32px;
    border-radius: 10px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 16px;
  }

  .kpi-value-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px;
  }

  .kpi-value {
    font-size: 30px;
    font-weight: 700;
    line-height: 1;
    font-variant-numeric: tabular-nums;
    color: var(--el-text-color-primary);
  }

  .kpi-badge,
  .kpi-sub {
    font-size: 12px;
    color: var(--el-text-color-secondary);
    white-space: nowrap;
  }

  .kpi-badge {
    padding: 2px 8px;
    border-radius: 999px;
    font-weight: 500;
  }

  &.kpi-live {
    border-left-color: #10b981;
    .kpi-icon-wrap,
    .kpi-badge {
      background: rgba(16, 185, 129, 0.12);
      color: #047857;
    }
  }

  &.kpi-total {
    border-left-color: #0ea5e9;
    .kpi-icon-wrap {
      background: rgba(14, 165, 233, 0.12);
      color: #0369a1;
    }
  }

  &.kpi-actions {
    border-left-color: #f59e0b;
    .kpi-icon-wrap {
      background: rgba(245, 158, 11, 0.14);
      color: #b45309;
    }
  }

  &.kpi-minutes {
    border-left-color: #6366f1;
    .kpi-icon-wrap,
    .kpi-badge {
      background: rgba(99, 102, 241, 0.12);
      color: #4338ca;
    }
  }
}

/* ==================== 3. Main Two-Column Workbench ==================== */
.workbench-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(320px, 1fr);
  gap: 18px;
  align-items: start;
}

.workbench-left,
.workbench-right {
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-width: 0;
}

.glass-panel {
  padding: 20px 22px;
  border-radius: 18px;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-light);
  box-shadow: 0 6px 24px -14px rgba(15, 23, 42, 0.08);
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}

.panel-title-group {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.panel-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--el-text-color-primary);
}

.filter-pills {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;

  &.compact-pills {
    margin-bottom: 12px;
  }
}

.filter-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--el-border-color);
  background: transparent;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.18s ease;

  &:hover {
    border-color: var(--el-color-primary);
    color: var(--el-color-primary);
  }

  &.is-active {
    background: var(--el-color-primary);
    border-color: var(--el-color-primary);
    color: #fff;

    .pill-count {
      background: rgba(255, 255, 255, 0.22);
      color: #fff;
    }
  }

  .pill-count {
    padding: 0 5px;
    border-radius: 999px;
    font-size: 11px;
    background: var(--el-fill-color-light);
    color: var(--el-text-color-secondary);
  }
}

.panel-skeleton {
  padding: 8px 0;
}

.panel-empty {
  padding: 12px 0;

  &.compact-empty {
    padding: 6px 0;
  }
}

/* ==================== 3A. Meetings Feed ==================== */
.meeting-feed {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.meeting-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--el-fill-color-lighter);
  border: 1px solid var(--el-border-color-lighter);
  transition:
    border-color 0.2s ease,
    background 0.2s ease,
    transform 0.2s ease;

  &:hover {
    border-color: rgba(14, 165, 233, 0.38);
    transform: translateY(-1px);
  }

  &.is-live-row {
    border-color: rgba(16, 185, 129, 0.35);
    background: rgba(16, 185, 129, 0.05);
  }
}

.meeting-row-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.meeting-row-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.status-tag {
  flex-shrink: 0;
}

.inline-live-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #fff;
  margin-right: 4px;
  vertical-align: middle;
}

.meeting-row-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--el-text-color-primary);
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 340px;

  &:hover {
    color: var(--el-color-primary);
  }
}

.meeting-row-desc {
  margin: 0;
  font-size: 12.5px;
  color: var(--el-text-color-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.meeting-row-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.meta-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.meeting-row-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

/* ==================== 3B. Workflow 4-Stage Rail ==================== */
.workflow-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.workflow-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  padding: 14px;
  border-radius: 14px;
  border: 1px solid var(--el-border-color-lighter);
  background: var(--el-fill-color-lighter);
  text-align: left;
  cursor: pointer;
  transition:
    transform 0.2s ease,
    border-color 0.2s ease;

  &:hover {
    transform: translateY(-2px);
    border-color: rgba(14, 165, 233, 0.42);

    .step-icon {
      color: var(--el-color-primary);
    }
  }

  .workflow-step-head {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .step-index {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.06em;
    color: var(--el-color-primary);
    padding: 2px 7px;
    border-radius: 6px;
    background: rgba(14, 165, 233, 0.1);
  }

  .step-icon {
    font-size: 18px;
    color: var(--el-text-color-secondary);
    transition: color 0.2s ease;
  }

  .workflow-card-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--el-text-color-primary);
  }

  .workflow-card-desc {
    font-size: 12px;
    line-height: 1.5;
    color: var(--el-text-color-secondary);
  }
}

/* ==================== 3C. Action Items Panel ==================== */
.action-progress-bar {
  margin-bottom: 12px;

  .progress-meta {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12px;
    color: var(--el-text-color-secondary);
    margin-bottom: 6px;

    .progress-pct {
      font-weight: 700;
      color: var(--el-text-color-primary);
    }
  }
}

.action-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.action-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 12px;
  border-radius: 12px;
  background: var(--el-fill-color-lighter);
  border: 1px solid var(--el-border-color-lighter);
  transition: border-color 0.2s ease;

  &:hover {
    border-color: rgba(14, 165, 233, 0.32);
  }

  &.is-done {
    opacity: 0.72;

    .action-title {
      text-decoration: line-through;
      color: var(--el-text-color-secondary);
    }
  }
}

.action-check-btn {
  flex-shrink: 0;
  margin-top: 2px;
  width: 20px;
  height: 20px;
  border-radius: 6px;
  border: 1.5px solid var(--el-border-color-darker);
  background: transparent;
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.18s ease;

  &:hover {
    border-color: #10b981;
  }

  &.is-checked {
    background: #10b981;
    border-color: #10b981;
  }
}

.action-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.action-title-line {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;

  .action-title {
    font-size: 13.5px;
    font-weight: 600;
    color: var(--el-text-color-primary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.action-meta-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.meeting-link-btn {
  padding: 0;
  border: none;
  background: transparent;
  color: var(--el-color-primary);
  font-size: 12px;
  cursor: pointer;
  max-width: 165px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;

  &:hover {
    text-decoration: underline;
  }
}

.action-feishu {
  flex-shrink: 0;
  align-self: center;
}

/* ==================== 3D. AI Engine Panel ==================== */
.engine-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.engine-item {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--el-fill-color-lighter);
  border: 1px solid var(--el-border-color-lighter);
  min-width: 0;

  &.engine-item-wide {
    grid-column: 1 / -1;
  }

  .engine-k {
    font-size: 11.5px;
    color: var(--el-text-color-secondary);
  }

  .engine-v {
    font-size: 13px;
    font-weight: 600;
    color: var(--el-text-color-primary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;

    &.mono {
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 12.5px;
    }
  }
}

.engine-test-banner {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;

  &.is-ok {
    background: rgba(16, 185, 129, 0.1);
    border: 1px solid rgba(16, 185, 129, 0.28);
    color: #047857;
  }

  &.is-warn {
    background: rgba(245, 158, 11, 0.12);
    border: 1px solid rgba(245, 158, 11, 0.32);
    color: #b45309;
  }
}

.engine-footer {
  margin-top: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;

  .engine-hint {
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }
}

.engine-denied {
  padding: 16px;
  border-radius: 12px;
  background: var(--el-fill-color-lighter);
  font-size: 13px;
  color: var(--el-text-color-secondary);
  text-align: center;
}

/* ==================== Create Modal Helpers ==================== */
.rules-editor {
  width: 100%;

  .rules-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 6px;
    gap: 8px;
  }

  .rules-hint {
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }
}

@keyframes livePulse {
  0%,
  100% {
    transform: scale(1);
    opacity: 1;
  }
  50% {
    transform: scale(1.28);
    opacity: 0.7;
  }
}

/* ==================== Responsive Collapse ==================== */
@media (max-width: 1200px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .workflow-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .workbench-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 860px) {
  .hero-panel {
    grid-template-columns: 1fr;
    padding: 20px;
  }

  .meeting-row {
    flex-direction: column;
    align-items: stretch;
  }

  .meeting-row-actions {
    justify-content: flex-end;
  }
}

@media (max-width: 560px) {
  .kpi-grid,
  .workflow-grid,
  .engine-grid {
    grid-template-columns: 1fr;
  }
}
</style>
