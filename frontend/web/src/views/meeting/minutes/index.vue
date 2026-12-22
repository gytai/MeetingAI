<template>
  <div
    v-loading="loading"
    class="app-container meeting-minutes-page"
  >
    <!-- 顶部操作栏 -->
    <div class="minutes-toolbar">
      <div class="toolbar-left">
        <el-button
          icon="ArrowLeft"
          @click="goBackList"
        >
          返回列表
        </el-button>
        <div class="meeting-heading">
          <div class="heading-top">
            <h2 class="meeting-title">
              {{ meeting?.title || `会议 #${meetingId}` }}
            </h2>
            <el-tag
              v-if="currentMinutes"
              type="primary"
              effect="light"
              size="small"
            >
              v{{ currentMinutes.version }}
            </el-tag>
            <el-tag
              v-if="currentMinutes?.pushStatus === '1'"
              type="success"
              effect="dark"
              size="small"
            >
              已同步飞书
            </el-tag>
          </div>
          <span class="meeting-sub">
            会议纪要总结（精致分享卡片版 / 可编辑 Markdown 版）、原始录音内容原文与飞书一键闭环
          </span>
        </div>
      </div>

      <div class="toolbar-right">
        <el-select
          v-if="versions.length > 0"
          v-model="selectedMinutesId"
          placeholder="选择版本"
          style="width: 145px"
          @change="handleVersionChange"
        >
          <el-option
            v-for="ver in versions"
            :key="ver.minutesId"
            :label="`版本 v${ver.version} (${shortTime(ver.createTime)})`"
            :value="ver.minutesId"
          />
        </el-select>

        <el-button
          icon="VideoCamera"
          @click="goMeetingRoom"
        >
          进入会议室
        </el-button>

        <el-button
          v-if="pendingRecordingCount > 0"
          v-hasPermi="['meeting:minutes:edit']"
          type="primary"
          icon="RefreshRight"
          :loading="reprocessing"
          @click="handleReprocess(false)"
        >
          {{ reprocessing ? '转写汇总中...' : `重新转写并汇总 (${pendingRecordingCount}段)` }}
        </el-button>

        <el-button
          v-hasPermi="['meeting:minutes:edit']"
          type="warning"
          plain
          icon="MagicStick"
          :loading="generating"
          @click="handleGenerate"
        >
          {{ currentMinutes ? '重新生成纪要' : '生成纪要总结' }}
        </el-button>

        <el-dropdown
          v-if="currentMinutes"
          v-hasPermi="['meeting:minutes:edit']"
          split-button
          type="primary"
          :disabled="saving"
          @click="handleSave(false)"
          @command="(cmd: string) => handleSave(cmd === 'new_version')"
        >
          {{ saving ? '保存中...' : '保存纪要' }}
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="overwrite">覆盖当前版本 v{{ currentMinutes.version }}</el-dropdown-item>
              <el-dropdown-item command="new_version">另存为新版本 v{{ maxVersion + 1 }}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>

        <el-button
          v-if="currentMinutes"
          icon="Download"
          :loading="exporting"
          @click="handleExport"
        >
          导出 Markdown
        </el-button>

        <el-button
          v-if="currentMinutes"
          v-hasPermi="['meeting:feishu:push']"
          type="success"
          icon="Promotion"
          class="feishu-btn"
          @click="openFeishuDialog"
        >
          一键同步飞书
        </el-button>
      </div>
    </div>

    <!-- 后台正在转写录音与重新汇总横幅 -->
    <el-alert
      v-if="reprocessing"
      :title="reprocessStatus?.message || '后台正在转写原始录音并重新汇总会议纪要与分享卡片，完成后将自动刷新...'"
      type="info"
      show-icon
      :closable="false"
    />

    <!-- 后台生成中实时感知横幅（刷新页面不丢失进度） -->
    <el-alert
      v-else-if="backgroundGenerating"
      title="后台正在生成最新会议纪要与行动项待办（刷新或关闭页面不会中断，完成后将自动刷新展示）..."
      type="info"
      show-icon
      :closable="false"
    />

    <!-- 后台正在生成 AI 分享卡片排版横幅 -->
    <el-alert
      v-else-if="backgroundAnalyzing"
      title="后台正在生成精致分享卡片版纪要排版（刷新页面不会中断，完成后将自动刷新展示）..."
      type="info"
      show-icon
      :closable="false"
    />

    <!-- 存在未转写录音提醒横幅 -->
    <el-alert
      v-else-if="pendingRecordingCount > 0"
      :title="`本场会议有 ${pendingRecordingCount} 段待转写录音，待语音与大模型服务恢复后可手动一键转写并汇总纪要`"
      type="warning"
      show-icon
      :closable="false"
    >
      <template #default>
        <div class="stale-alert-actions">
          <span>原始录音已安全保存在服务器，可在「对话原文」中试听、管理或追加导入离线录音。</span>
          <el-button
            type="primary"
            size="small"
            icon="RefreshRight"
            :loading="reprocessing"
            @click="handleReprocess(false)"
          >
            立即重新转写并汇总
          </el-button>
        </div>
      </template>
    </el-alert>

    <!-- 检测到新聊天记录未写入纪要时的醒目提醒 -->
    <el-alert
      v-else-if="needsMinutesRegenerate"
      :title="`检测到会议有新的对话记录尚未同步到纪要（${minutesSyncHint || '请重新生成最新纪要'}）`"
      type="warning"
      show-icon
      :closable="false"
    >
      <template #default>
        <div class="stale-alert-actions">
          <span>当前纪要版本未覆盖最新对话记录，建议基于全部发言重新生成。</span>
          <el-button
            type="warning"
            size="small"
            icon="MagicStick"
            :loading="generating"
            @click="handleGenerate"
          >
            立即重新生成纪要
          </el-button>
        </div>
      </template>
    </el-alert>

    <!-- 主视图导航栏：仅保留「纪要总结」与「原始对话原文」两大核心入口，彻底消除重合 -->
    <div class="minutes-tabs-bar">
      <nav
        class="minutes-tabs-nav"
        role="tablist"
        aria-label="会议纪要与对话原文切换"
      >
        <button
          type="button"
          role="tab"
          class="minutes-tab-btn"
          :class="{ 'is-active': activeTab === 'summary' }"
          :aria-selected="activeTab === 'summary'"
          @click="switchMainTab('summary')"
        >
          <span>纪要总结</span>
          <span
            v-if="isDirty"
            class="tab-dirty-dot"
            title="Markdown 有未保存修改"
          />
        </button>

        <button
          type="button"
          role="tab"
          class="minutes-tab-btn"
          :class="{ 'is-active': activeTab === 'transcript' }"
          :aria-selected="activeTab === 'transcript'"
          @click="switchMainTab('transcript')"
        >
          <span>对话原文</span>
          <span
            v-if="transcripts.length > 0"
            class="tab-count-badge"
          >
            {{ transcripts.length }}
          </span>
          <span
            v-if="pendingRecordingCount > 0"
            class="tab-score-badge"
          >
            {{ pendingRecordingCount }}段待转
          </span>
        </button>
      </nav>

      <div class="minutes-tabs-tools">
        <!-- 纪要总结风格切换：精致分享卡片版 vs 可编辑 Markdown 版（内容同源，风格不同） -->
        <el-radio-group
          v-if="activeTab === 'summary' && currentMinutes"
          :model-value="summaryStyle"
          size="small"
          class="style-switch-group"
          @update:model-value="(val) => { if (val === 'card' || val === 'markdown') summaryStyle = val }"
        >
          <el-radio-button value="card">AI 纪要卡片（分享版）</el-radio-button>
          <el-radio-button value="markdown">Markdown 纪要（可编辑）</el-radio-button>
        </el-radio-group>

        <!-- 查找按钮 + 悬浮搜索条 -->
        <div
          v-if="activeTab === 'summary' && summaryStyle === 'card' && analysisReport"
          class="search-tool-wrap"
        >
          <button
            type="button"
            class="tool-icon-btn"
            :class="{ 'is-active': searchOpen || Boolean(searchKeyword) }"
            title="在纪要中查找"
            @click="toggleSearchBar"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <circle
                cx="11"
                cy="11"
                r="7"
              />
              <line
                x1="20"
                y1="20"
                x2="16.2"
                y2="16.2"
              />
            </svg>
            <span class="tool-label">查找</span>
          </button>

          <transition name="search-pop">
            <div
              v-if="searchOpen"
              class="search-popover"
            >
              <input
                ref="searchInputRef"
                v-model="searchKeyword"
                type="text"
                class="search-popover__input"
                placeholder="输入关键词高亮查找..."
                @keydown.enter.exact.prevent="stepMatch(1)"
                @keydown.shift.enter.prevent="stepMatch(-1)"
                @keydown.esc.prevent="closeSearchBar"
              />
              <span
                v-if="searchKeyword.trim()"
                class="search-popover__count"
              >
                {{ matchCount > 0 ? `${displayMatchIndex}/${matchCount}` : '0/0' }}
              </span>
              <button
                type="button"
                class="search-popover__nav"
                :disabled="matchCount === 0"
                title="上一个 (Shift+Enter)"
                @click="stepMatch(-1)"
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <polyline points="18 15 12 9 6 15" />
                </svg>
              </button>
              <button
                type="button"
                class="search-popover__nav"
                :disabled="matchCount === 0"
                title="下一个 (Enter)"
                @click="stepMatch(1)"
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <polyline points="6 9 12 15 18 9" />
                </svg>
              </button>
              <button
                type="button"
                class="search-popover__close"
                title="清空并关闭"
                @click="closeSearchBar"
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <line
                    x1="18"
                    y1="6"
                    x2="6"
                    y2="18"
                  />
                  <line
                    x1="6"
                    y1="6"
                    x2="18"
                    y2="18"
                  />
                </svg>
              </button>
            </div>
          </transition>
        </div>

        <!-- 字号调节下拉 -->
        <el-dropdown
          trigger="click"
          @command="(cmd: string) => handleFontScaleChange(Number(cmd))"
        >
          <button
            type="button"
            class="tool-icon-btn"
            title="调节阅读字号"
          >
            <span class="font-glyph">Aa</span>
            <span class="tool-label">{{ fontScaleLabel }}</span>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item
                v-for="opt in FONT_SCALE_OPTIONS"
                :key="opt.value"
                :command="String(opt.value)"
                :class="{ 'is-selected-font': fontScale === opt.value }"
              >
                {{ opt.label }}
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>

        <!-- 复制内容 -->
        <button
          v-if="activeTab === 'summary' && currentMinutes"
          type="button"
          class="tool-icon-btn"
          title="复制当前纪要为纯文本"
          @click="handleCopyContent"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.9"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <rect
              x="9"
              y="9"
              width="12"
              height="12"
              rx="2"
            />
            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
          </svg>
          <span class="tool-label">复制</span>
        </button>

        <!-- 沉浸阅读 / 边栏待办切换 -->
        <button
          v-if="activeTab === 'summary' && currentMinutes"
          type="button"
          class="tool-icon-btn"
          :class="{ 'is-active': immersiveMode }"
          :title="immersiveMode ? '退出沉浸阅读，显示右侧待办边栏' : '开启沉浸阅读，居中单栏专注阅读'"
          @click="immersiveMode = !immersiveMode"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.9"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <rect
              x="3"
              y="4"
              width="18"
              height="16"
              rx="2"
            />
            <line
              v-if="!immersiveMode"
              x1="15"
              y1="4"
              x2="15"
              y2="20"
            />
          </svg>
          <span class="tool-label">{{ immersiveMode ? '显示边栏' : '沉浸阅读' }}</span>
        </button>

        <!-- 刷新 AI 卡片分享排版 -->
        <button
          v-if="activeTab === 'summary' && summaryStyle === 'card' && currentMinutes"
          type="button"
          class="tool-analyze-btn"
          :disabled="analyzing || backgroundAnalyzing"
          @click="handleAnalyze(Boolean(analysisReport))"
        >
          <svg
            :class="{ 'is-spinning': analyzing || backgroundAnalyzing }"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="M12 3l1.8 5.1L19 10l-5.2 1.9L12 17l-1.8-5.1L5 10l5.2-1.9L12 3z" />
          </svg>
          <span>
            {{
              analyzing || backgroundAnalyzing
                ? '排版中...'
                : analysisReport
                  ? '刷新卡片排版'
                  : '生成分享卡片'
            }}
          </span>
        </button>
      </div>
    </div>

    <!-- 主体视图 2：原始对话原文 + 多段录音管理 -->
    <template v-if="activeTab === 'transcript'">
      <MeetingTranscriptPanel
        :meeting-id="meetingId"
        :meeting-title="meeting?.title"
        :transcripts="transcripts"
        :recordings="recordings"
        :service-health="serviceHealth"
        :reprocessing="reprocessing"
        :reprocess-status="reprocessStatus"
        :font-scale="fontScale"
        @open-import="importDialogOpen = true"
        @reprocess="handleReprocess"
        @refresh-all="loadAll"
        @refresh-health="loadServiceHealth"
      />
    </template>

    <!-- 主体视图 1（空状态）：尚未生成纪要 -->
    <el-empty
      v-else-if="!loading && !currentMinutes"
      :description="
        pendingRecordingCount > 0
          ? `当前已有 ${pendingRecordingCount} 段待转写录音，待语音与大模型服务恢复后点击下方按钮重新转写并汇总`
          : '当前会议尚未生成纪要总结，点击下方按钮立即基于对话原文生成'
      "
      class="empty-panel"
    >
      <div class="empty-actions-row">
        <el-button
          v-if="pendingRecordingCount > 0"
          type="primary"
          icon="RefreshRight"
          :loading="reprocessing"
          @click="handleReprocess(false)"
        >
          重新转写并汇总纪要
        </el-button>
        <el-button
          v-else
          type="primary"
          icon="MagicStick"
          :loading="generating"
          @click="handleGenerate"
        >
          立即生成纪要总结
        </el-button>
        <el-button
          plain
          icon="ChatLineRound"
          @click="switchMainTab('transcript')"
        >
          查看原始对话原文与录音
        </el-button>
      </div>
    </el-empty>

    <!-- 主体视图 1：纪要总结（分享卡片版 / Markdown 可编辑版 + 右侧待办） -->
    <template v-else-if="currentMinutes">
      <div
        class="minutes-body"
        :class="{ 'is-immersive': immersiveMode }"
      >
        <main class="minutes-main-stage">
          <!-- 风格 A: AI 纪要卡片（带彩色封面与卡片排版，适合分享） -->
          <template v-if="summaryStyle === 'card'">
            <MinutesAnalysisReport
              v-if="analysisReport"
              ref="reportRef"
              :report="analysisReport"
              :font-scale="fontScale"
              :search-keyword="searchKeyword"
              :active-match-index="activeMatchIndex"
              @match-count-change="handleMatchCountChange"
            />
            <div
              v-else
              class="analysis-empty-guide"
            >
              <div class="guide-orb" />
              <div class="guide-badge">
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <path d="M12 3l1.9 5.3L19 10l-5.1 1.7L12 17l-1.9-5.3L5 10l5.1-1.7L12 3z" />
                </svg>
                <span>AI 纪要精致分享卡片</span>
              </div>
              <h3 class="guide-title">
                {{
                  analyzing || backgroundAnalyzing
                    ? '正在为您排版带彩色封面的分享卡片纪要...'
                    : '一键生成带彩色封面和卡片排版的分享版纪要'
                }}
              </h3>
              <p class="guide-desc">
                {{
                  analyzing || backgroundAnalyzing
                    ? '内容与 Markdown 纪要同源，正在生成杂志级时间线大纲与分段卡片，请稍候片刻。'
                    : '与可编辑 Markdown 纪要内容一致，专为对外展示与分享设计的彩色封面与卡片式排版。'
                }}
              </p>

              <div class="guide-actions">
                <button
                  type="button"
                  class="guide-cta-btn"
                  :disabled="analyzing || backgroundAnalyzing"
                  @click="handleAnalyze(false)"
                >
                  <svg
                    :class="{ 'is-spinning': analyzing || backgroundAnalyzing }"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  >
                    <path d="M12 3l1.8 5.1L19 10l-5.2 1.9L12 17l-1.8-5.1L5 10l5.2-1.9L12 3z" />
                  </svg>
                  <span>
                    {{
                      analyzing || backgroundAnalyzing
                        ? '正在生成分享卡片排版...'
                        : '生成 AI 纪要分享卡片'
                    }}
                  </span>
                </button>
                <el-button
                  text
                  type="primary"
                  @click="summaryStyle = 'markdown'"
                >
                  先查看/编辑 Markdown 纪要
                </el-button>
              </div>
            </div>
          </template>

          <!-- 风格 B: 可编辑 Markdown 纪要工作区 -->
          <section
            v-else
            class="editor-panel"
          >
            <div class="panel-header">
              <div class="panel-title">
                <span>会议纪要 Markdown 正文</span>
                <span
                  v-if="isDirty"
                  class="dirty-dot"
                >
                  未保存修改
                </span>
              </div>
              <el-radio-group
                :model-value="editorMode"
                size="small"
                @update:model-value="(val) => { if (val === 'preview' || val === 'split' || val === 'edit') editorMode = val }"
              >
                <el-radio-button value="preview">阅读预览</el-radio-button>
                <el-radio-button value="split">对照编辑</el-radio-button>
                <el-radio-button value="edit">源码编辑</el-radio-button>
              </el-radio-group>
            </div>

            <div
              class="editor-workspace"
              :class="`mode-${editorMode}`"
            >
              <div
                v-if="editorMode === 'edit' || editorMode === 'split'"
                class="md-source-pane"
              >
                <el-input
                  v-model="editableMd"
                  type="textarea"
                  resize="none"
                  placeholder="在此编辑 Markdown 会议纪要..."
                  class="md-textarea"
                />
              </div>
              <div
                v-if="editorMode === 'preview' || editorMode === 'split'"
                class="md-preview-pane"
              >
                <article
                  class="markdown-body"
                  :style="{ fontSize: `${Math.round(14 * fontScale)}px` }"
                  v-html="renderedMarkdownHtml"
                />
              </div>
            </div>
          </section>
        </main>

        <!-- 右侧：飞书回执 + 结构化要点 + 本场待办清单（沉浸阅读时隐藏） -->
        <aside
          v-show="!immersiveMode"
          class="side-column"
        >
          <!-- 飞书同步回执卡 -->
          <div
            v-if="currentMinutes.feishuDocUrl || currentMinutes.feishuMsgId"
            class="side-card feishu-receipt-card"
          >
            <div class="side-card-head">
              <span class="card-title">飞书同步回执</span>
              <el-tag
                type="success"
                size="small"
                effect="plain"
              >
                已送达
              </el-tag>
            </div>
            <div class="receipt-rows">
              <div
                v-if="currentMinutes.feishuDocUrl"
                class="receipt-row"
              >
                <span class="receipt-label">云文档：</span>
                <a
                  :href="currentMinutes.feishuDocUrl"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="receipt-link"
                >
                  {{ currentMinutes.feishuDocUrl }}
                </a>
              </div>
              <div
                v-if="currentMinutes.feishuMsgId"
                class="receipt-row"
              >
                <span class="receipt-label">群卡片 ID：</span>
                <code class="receipt-code">{{ currentMinutes.feishuMsgId }}</code>
              </div>
              <div
                v-if="currentMinutes.pushTime"
                class="receipt-row"
              >
                <span class="receipt-label">同步时间：</span>
                <span>{{ formatDateTime(currentMinutes.pushTime) }}</span>
              </div>
            </div>
          </div>

          <!-- 企微精准分发回执卡 -->
          <div class="side-card wecom-receipt-card">
            <div class="side-card-head">
              <span class="card-title">企微精准分发</span>
              <el-tag
                :type="wecomPushStatusTagType"
                size="small"
                effect="plain"
              >
                {{ wecomPushStatusLabel }}
              </el-tag>
            </div>
            <div class="wecom-dispatch-desc">
              向已绑定企微的参会人私信纪要卡片，并向待办责任人单独私发交互卡片，点击即可原地销项。
            </div>
            <el-button
              type="primary"
              plain
              icon="Promotion"
              :loading="pushingWecom"
              class="wecom-dispatch-btn"
              @click="handleDispatchWecom"
            >
              企微精准分发（纪要 + 责任人待办卡片）
            </el-button>
            <div
              v-if="currentMinutes.wecomPushTime || currentMinutes.wecomPushMessage"
              class="receipt-rows"
            >
              <div
                v-if="currentMinutes.wecomPushTime"
                class="receipt-row"
              >
                <span class="receipt-label">最近分发：</span>
                <span>{{ formatDateTime(currentMinutes.wecomPushTime) }}</span>
              </div>
              <div
                v-if="currentMinutes.wecomPushMessage"
                class="receipt-row"
              >
                <span class="receipt-label">回执：</span>
                <span class="wecom-receipt-message">{{ currentMinutes.wecomPushMessage }}</span>
              </div>
            </div>
            <div
              v-if="wecomPushResult"
              class="wecom-result-box"
            >
              <div class="wecom-result-row">
                <span>已推送参会人数</span>
                <b>{{ wecomPushResult.sentMinutesCount }} / {{ wecomPushResult.attendeeCount }} 人</b>
              </div>
              <div class="wecom-result-row">
                <span>责任人待办卡片数</span>
                <b>{{ wecomPushResult.sentActionCardCount }} 张</b>
              </div>
              <div class="wecom-result-row">
                <span>未认领待办数</span>
                <b :class="{ 'is-warn': wecomPushResult.unassignedActionCount > 0 }">
                  {{ wecomPushResult.unassignedActionCount }} 条
                </b>
              </div>
              <div class="wecom-result-note">
                {{ wecomPushResult.message }}
              </div>
            </div>
          </div>

          <!-- 结构化要点提炼 -->
          <div class="side-card">
            <div class="side-card-head">
              <span class="card-title">结构化要点提炼</span>
              <el-tag
                size="small"
                type="info"
                effect="plain"
              >
                AI 结构化
              </el-tag>
            </div>

            <div
              v-if="structuredPoints.participants.length > 0"
              class="point-section"
            >
              <div class="point-label">参会人</div>
              <div class="tag-list">
                <el-tag
                  v-for="p in structuredPoints.participants"
                  :key="p"
                  size="small"
                  effect="plain"
                >
                  {{ p }}
                </el-tag>
              </div>
            </div>

            <div
              v-if="structuredPoints.topics.length > 0"
              class="point-section"
            >
              <div class="point-label">核心议题</div>
              <ul class="point-list">
                <li
                  v-for="(item, idx) in structuredPoints.topics"
                  :key="idx"
                >
                  {{ item }}
                </li>
              </ul>
            </div>

            <div
              v-if="structuredPoints.decisions.length > 0"
              class="point-section"
            >
              <div class="point-label is-success">已达结论</div>
              <ul class="point-list">
                <li
                  v-for="(item, idx) in structuredPoints.decisions"
                  :key="idx"
                >
                  {{ item }}
                </li>
              </ul>
            </div>

            <div
              v-if="structuredPoints.openIssues.length > 0"
              class="point-section"
            >
              <div class="point-label is-warn">待定分歧与风险</div>
              <ul class="point-list">
                <li
                  v-for="(item, idx) in structuredPoints.openIssues"
                  :key="idx"
                >
                  {{ item }}
                </li>
              </ul>
            </div>

            <div
              v-if="
                structuredPoints.topics.length === 0 &&
                structuredPoints.decisions.length === 0 &&
                structuredPoints.openIssues.length === 0
              "
              class="empty-mini"
            >
              暂无结构化 JSON 字段，请查看左侧完整纪要。
            </div>
          </div>

          <!-- 本场会议行动项待办清单 -->
          <div class="side-card actions-card">
            <div class="side-card-head">
              <span class="card-title">本场行动项待办 ({{ actions.length }})</span>
              <el-button
                v-hasPermi="['meeting:action:add']"
                type="primary"
                link
                icon="Plus"
                @click="openActionDialog()"
              >
                新增待办
              </el-button>
            </div>

            <!-- 快速行内新增条 -->
            <div class="quick-add-row">
              <el-input
                v-model="quickTaskTitle"
                size="small"
                placeholder="输入待办标题回车快速添加..."
                @keyup.enter="handleQuickAddAction"
              />
              <el-input
                v-model="quickAssignee"
                size="small"
                placeholder="负责人"
                style="width: 82px"
                @keyup.enter="handleQuickAddAction"
              />
              <el-button
                type="primary"
                size="small"
                :loading="quickAdding"
                @click="handleQuickAddAction"
              >
                添加
              </el-button>
            </div>

            <div
              v-if="actions.length === 0"
              class="empty-mini"
            >
              暂无行动项待办，可在上方快速添加或重新生成纪要自动拆解。
            </div>

            <div
              v-else
              class="action-items-list"
            >
              <div
                v-for="item in actions"
                :key="item.actionId"
                class="action-item-row"
                :class="{ 'is-done': item.status === '2' }"
              >
                <div class="action-row-top">
                  <el-checkbox
                    :model-value="item.status === '2'"
                    @change="(checked: unknown) => toggleActionDone(item, Boolean(checked))"
                  >
                    <span class="action-title">{{ item.taskTitle }}</span>
                  </el-checkbox>
                  <el-tag
                    :type="priorityTagType(item.priority)"
                    size="small"
                    effect="light"
                  >
                    {{ priorityLabel(item.priority) }}
                  </el-tag>
                </div>

                <div class="action-row-meta">
                  <span>负责人：{{ item.assigneeName || '待指派' }}</span>
                  <span v-if="item.dueDate">截止：{{ item.dueDate }}</span>
                  <el-tag
                    v-if="item.feishuTaskGuid"
                    type="success"
                    size="small"
                    effect="plain"
                  >
                    飞书 {{ item.feishuTaskGuid }}
                  </el-tag>
                </div>

                <div class="action-row-ops">
                  <el-button
                    v-hasPermi="['meeting:feishu:push']"
                    link
                    type="success"
                    size="small"
                    :loading="syncingActionId === item.actionId"
                    @click="handleSyncSingleAction(item)"
                  >
                    {{ item.feishuTaskGuid ? '重新同步飞书' : '同步飞书任务' }}
                  </el-button>
                  <el-button
                    v-hasPermi="['meeting:action:edit']"
                    link
                    type="primary"
                    size="small"
                    @click="openActionDialog(item)"
                  >
                    编辑
                  </el-button>
                  <el-button
                    v-hasPermi="['meeting:action:remove']"
                    link
                    type="danger"
                    size="small"
                    @click="handleDeleteAction(item)"
                  >
                    删除
                  </el-button>
                </div>
              </div>
            </div>
          </div>
        </aside>
      </div>
    </template>

    <!-- 一键同步飞书弹窗 -->
    <el-dialog
      v-model="feishuDialogOpen"
      title="一键同步到飞书"
      width="560px"
      append-to-body
    >
      <el-form
        :model="feishuForm"
        label-width="110px"
      >
        <el-form-item label="目标飞书群">
          <el-select
            v-model="feishuForm.feishuChatId"
            placeholder="选择接收群消息卡片的飞书群（也可直接粘贴群机器人 Webhook 地址）"
            filterable
            allow-create
            style="width: 100%"
          >
            <el-option
              v-for="chat in feishuChats"
              :key="chat.chatId"
              :label="chat.mode === 'webhook' ? chat.name : `${chat.name} (${chat.chatId})`"
              :value="chat.chatId"
            />
          </el-select>
        </el-form-item>
        <el-alert
          v-if="isWebhookFeishuMode"
          type="success"
          :closable="false"
          show-icon
          style="margin-bottom: 14px"
          title="当前使用群机器人 Webhook 模式：将直接向飞书群发送包含「核心结论 + 风险提示 + 行动待办清单」的交互卡片（个人号可用）。"
        />
        <el-form-item label="同步内容">
          <div class="sync-checkboxes">
            <el-checkbox
              :model-value="isWebhookFeishuMode ? false : feishuForm.syncDoc"
              :disabled="isWebhookFeishuMode"
              @update:model-value="(val) => { feishuForm.syncDoc = Boolean(val) }"
            >
              创建/更新飞书云文档（Markdown 全文落盘{{ isWebhookFeishuMode ? ' · 仅企业应用模式支持' : '' }}）
            </el-checkbox>
            <el-checkbox
              :model-value="feishuForm.sendCard"
              @update:model-value="(val) => { feishuForm.sendCard = Boolean(val) }"
            >
              发送飞书群纪要交互卡片（{{ isWebhookFeishuMode ? '内含完整待办清单' : '附云文档直达链接' }}）
            </el-checkbox>
            <el-checkbox
              :model-value="feishuForm.syncActions"
              @update:model-value="(val) => { feishuForm.syncActions = Boolean(val) }"
            >
              {{ isWebhookFeishuMode ? `随卡片附带全部行动待办（共 ${actions.length} 条）` : `同步本场全部待办为飞书任务（共 ${actions.length} 条）` }}
            </el-checkbox>
          </div>
        </el-form-item>
      </el-form>

      <!-- 同步完成后的丰富回执展示 -->
      <div
        v-if="lastPushResult"
        class="push-result-box"
      >
        <div class="push-result-head">
          <span>同步飞书成功</span>
        </div>
        <div class="push-result-item">
          <span class="k">飞书云文档链接：</span>
          <a
            v-if="lastPushResult.feishuDocUrl"
            :href="lastPushResult.feishuDocUrl"
            target="_blank"
            rel="noopener noreferrer"
          >
            {{ lastPushResult.feishuDocUrl }}
          </a>
          <span v-else>-</span>
        </div>
        <div class="push-result-item">
          <span class="k">群消息卡片 ID：</span>
          <code>{{ lastPushResult.feishuMsgId || '-' }}</code>
        </div>
        <div class="push-result-item">
          <span class="k">成功同步待办数：</span>
          <b>{{ lastPushResult.syncedActionCount }} 条</b>
        </div>
      </div>

      <template #footer>
        <el-button @click="feishuDialogOpen = false">关闭</el-button>
        <el-button
          type="success"
          icon="Promotion"
          :loading="pushingFeishu"
          @click="handlePushFeishu"
        >
          立即同步飞书
        </el-button>
      </template>
    </el-dialog>

    <!-- 新增/编辑待办弹窗 -->
    <el-dialog
      v-model="actionDialogOpen"
      :title="actionForm.actionId ? '编辑待办' : '新增待办'"
      width="500px"
      append-to-body
    >
      <el-form
        ref="actionFormRef"
        :model="actionForm"
        :rules="actionRules"
        label-width="88px"
      >
        <el-form-item
          label="待办标题"
          prop="taskTitle"
        >
          <el-input
            v-model="actionForm.taskTitle"
            placeholder="请输入待办内容"
          />
        </el-form-item>
        <el-form-item label="补充说明">
          <el-input
            v-model="actionForm.taskDetail"
            type="textarea"
            :rows="2"
            placeholder="验收标准或备注"
          />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="负责人">
              <el-input
                v-model="actionForm.assigneeName"
                placeholder="负责人姓名"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="截止日期">
              <el-date-picker
                v-model="actionForm.dueDate"
                type="date"
                value-format="YYYY-MM-DD"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="优先级">
              <el-select
                v-model="actionForm.priority"
                style="width: 100%"
              >
                <el-option
                  label="高"
                  value="1"
                />
                <el-option
                  label="中"
                  value="2"
                />
                <el-option
                  label="低"
                  value="3"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="状态">
              <el-select
                v-model="actionForm.status"
                style="width: 100%"
              >
                <el-option
                  label="待处理"
                  value="0"
                />
                <el-option
                  label="进行中"
                  value="1"
                />
                <el-option
                  label="已完成"
                  value="2"
                />
                <el-option
                  label="已取消"
                  value="3"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="actionDialogOpen = false">取消</el-button>
        <el-button
          type="primary"
          :loading="savingAction"
          @click="submitActionForm"
        >
          保存
        </el-button>
      </template>
    </el-dialog>

    <!-- 追加导入离线录音弹窗 -->
    <ImportRecordingDialog
      v-model="importDialogOpen"
      :meeting-id="meetingId"
      :meeting-name="meeting?.title"
      @imported="handleRecordingsImported"
    />
  </div>
</template>

<script setup lang="ts" name="MeetingMinutes">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  useTemplateRef,
  watch,
} from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import DOMPurify from 'dompurify'
import { saveAs } from 'file-saver'
import modal from '@/plugins/modal'
import { parseTime } from '@/utils/ruoyi'
import {
  addMeetingAction,
  analyzeMeetingMinutes,
  delMeetingAction,
  dispatchMinutesWecom,
  exportMeetingMinutes,
  generateMeetingMinutes,
  getMeeting,
  getMeetingAIServiceHealth,
  getMeetingMinutes,
  getMeetingMinutesAnalysis,
  getMeetingReprocessStatus,
  listFeishuChats,
  listMeetingActions,
  listMeetingRecordings,
  listMeetingTranscripts,
  pushMinutesToFeishu,
  reprocessMeetingRecordings,
  syncActionToFeishu,
  unwrapListResponse,
  updateMeetingAction,
  updateMeetingMinutes,
  type ActionForm,
  type ActionItem,
  type ActionPriority,
  type DispatchMinutesWecomResult,
  type FeishuChatItem,
  type MeetingItem,
  type MeetingMinutesDetail,
  type MeetingMinutesItem,
  type MeetingRecordingItem,
  type MeetingServiceHealth,
  type MinutesAnalysisReport as MinutesAnalysisReportData,
  type MinutesStructuredJson,
  type PushFeishuRequest,
  type PushFeishuResult,
  type ReprocessRecordingsStatus,
  type TranscriptItem,
} from '@/api/meeting'
import MinutesAnalysisReport from './components/MinutesAnalysisReport.vue'
import MeetingTranscriptPanel from './components/MeetingTranscriptPanel.vue'
import ImportRecordingDialog from '../components/ImportRecordingDialog.vue'

type MinutesViewTab = 'summary' | 'transcript'
type SummaryStyleMode = 'card' | 'markdown'

const FONT_SCALE_OPTIONS = [
  { label: '小', value: 0.92 },
  { label: '中', value: 1 },
  { label: '大', value: 1.08 },
  { label: '特大', value: 1.18 },
] as const

const route = useRoute()
const router = useRouter()
const actionFormRef = useTemplateRef<FormInstance>('actionFormRef')
const reportRef = useTemplateRef<InstanceType<typeof MinutesAnalysisReport>>('reportRef')
const searchInputRef = useTemplateRef<HTMLInputElement>('searchInputRef')

const meetingId = computed(() => Number(route.params.meetingId || 0))
const loading = ref(false)
const generating = ref(false)
const backgroundGenerating = ref(false)
const analyzing = ref(false)
const backgroundAnalyzing = ref(false)
let pollTimer: number | null = null
let analysisPollTimer: number | null = null
const saving = ref(false)
const exporting = ref(false)
const pushingFeishu = ref(false)
const pushingWecom = ref(false)
const wecomPushResult = ref<DispatchMinutesWecomResult | null>(null)
const quickAdding = ref(false)
const savingAction = ref(false)
const syncingActionId = ref<number | null>(null)

const meeting = ref<MeetingItem | null>(null)
const needsMinutesRegenerate = ref(false)
const minutesSyncHint = ref('')
const versions = ref<MeetingMinutesItem[]>([])
const selectedMinutesId = ref<number | undefined>(undefined)
const editableMd = ref('')
const editorMode = ref<'preview' | 'split' | 'edit'>('preview')
const actions = ref<ActionItem[]>([])
const feishuChats = ref<FeishuChatItem[]>([])
const transcripts = ref<TranscriptItem[]>([])
const recordings = ref<MeetingRecordingItem[]>([])
const serviceHealth = ref<MeetingServiceHealth | null>(null)
const importDialogOpen = ref(false)
const reprocessing = ref(false)
const reprocessStatus = ref<ReprocessRecordingsStatus | null>(null)
let reprocessPollTimer: number | null = null

// 主视图与风格切换状态：仅保留「纪要总结（卡片版 / Markdown编辑版）」与「对话原文」
const activeTab = ref<MinutesViewTab>(route.query.tab === 'transcript' ? 'transcript' : 'summary')
const summaryStyle = ref<SummaryStyleMode>('card')
const analysisReport = ref<MinutesAnalysisReportData | null>(null)
const fontScale = ref<number>(1)
const immersiveMode = ref(false)
const searchOpen = ref(false)
const searchKeyword = ref('')
const matchCount = ref(0)
const activeMatchIndex = ref(0)

const quickTaskTitle = ref('')
const quickAssignee = ref('')

const feishuDialogOpen = ref(false)
const lastPushResult = ref<PushFeishuResult | null>(null)
const feishuForm = reactive<PushFeishuRequest>({
  feishuChatId: '',
  syncDoc: true,
  sendCard: true,
  syncActions: true,
})

const actionDialogOpen = ref(false)
const actionForm = reactive<ActionForm>({
  actionId: undefined,
  meetingId: 0,
  minutesId: null,
  taskTitle: '',
  taskDetail: '',
  assigneeName: '',
  priority: '2',
  dueDate: null,
  status: '0',
})

const actionRules: FormRules<ActionForm> = {
  taskTitle: [{ required: true, message: '请输入待办标题', trigger: 'blur' }],
}

const currentMinutes = computed<MeetingMinutesItem | null>(() => {
  if (versions.value.length === 0) return null
  return (
    versions.value.find((v) => v.minutesId === selectedMinutesId.value) ?? versions.value[0] ?? null
  )
})

const wecomPushStatusLabel = computed(() => {
  const status = currentMinutes.value?.wecomPushStatus
  if (status === '1') return '企微已分发'
  if (status === '2') return '企微分发失败'
  return '企微未分发'
})

const wecomPushStatusTagType = computed<'success' | 'danger' | 'info'>(() => {
  const status = currentMinutes.value?.wecomPushStatus
  if (status === '1') return 'success'
  if (status === '2') return 'danger'
  return 'info'
})

const maxVersion = computed(() =>
  versions.value.reduce((acc, item) => Math.max(acc, item.version || 0), 0)
)

const isDirty = computed(() => {
  if (!currentMinutes.value) return false
  return editableMd.value !== (currentMinutes.value.summaryMd || '')
})

const pendingRecordingCount = computed(
  () =>
    recordings.value.filter((r) =>
      ['pending', 'failed', 'transcribing'].includes(String(r.transcribeStatus || 'pending'))
    ).length
)

const fontScaleLabel = computed(() => {
  const matched = FONT_SCALE_OPTIONS.find((item) => item.value === fontScale.value)
  return matched ? matched.label : '中'
})

const displayMatchIndex = computed(() => {
  if (matchCount.value <= 0) return 0
  return (((activeMatchIndex.value % matchCount.value) + matchCount.value) % matchCount.value) + 1
})

function parseStructuredJson(raw: MeetingMinutesItem['structuredJson']): MinutesStructuredJson {
  if (!raw) return {}
  if (typeof raw === 'string') {
    try {
      return JSON.parse(raw) as MinutesStructuredJson
    } catch {
      return {}
    }
  }
  if (typeof raw === 'object') {
    return raw
  }
  return {}
}

function extractAnalysisReportFromMinutes(
  item: MeetingMinutesItem | null
): MinutesAnalysisReportData | null {
  if (!item) return null
  const parsed = parseStructuredJson(item.structuredJson)
  const embedded = parsed.analysisReport ?? parsed.analysis_report ?? null
  if (embedded && typeof embedded === 'object' && 'hero' in embedded) {
    return embedded as MinutesAnalysisReportData
  }
  return null
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function renderInlineMarkdown(line: string): string {
  let s = escapeHtml(line)
  s = s.replace(/`([^`]+)`/g, '<code>$1</code>')
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  s = s.replace(/\*([^*]+)\*/g, '<em>$1</em>')
  s = s.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
  )
  return s
}

function renderMarkdownToHtml(md: string): string {
  const lines = (md || '').replace(/\r\n/g, '\n').split('\n')
  const htmlParts: string[] = []
  let inUl = false
  let inOl = false
  let inCode = false
  let codeLines: string[] = []

  const closeLists = () => {
    if (inUl) {
      htmlParts.push('</ul>')
      inUl = false
    }
    if (inOl) {
      htmlParts.push('</ol>')
      inOl = false
    }
  }

  for (let i = 0; i < lines.length; i++) {
    const rawLine = lines[i]
    const trimmed = rawLine.trim()

    if (trimmed.startsWith('```')) {
      closeLists()
      if (!inCode) {
        inCode = true
        codeLines = []
      } else {
        htmlParts.push(`<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
        inCode = false
      }
      continue
    }

    if (inCode) {
      codeLines.push(rawLine)
      continue
    }

    if (!trimmed) {
      closeLists()
      continue
    }

    if (
      trimmed.startsWith('|') &&
      i + 1 < lines.length &&
      /^\|\s*[-:]+/.test(lines[i + 1].trim())
    ) {
      closeLists()
      const headers = trimmed
        .split('|')
        .slice(1, -1)
        .map((c) => `<th>${renderInlineMarkdown(c.trim())}</th>`)
        .join('')
      i++
      const bodyRows: string[] = []
      while (i + 1 < lines.length && lines[i + 1].trim().startsWith('|')) {
        i++
        const cells = lines[i]
          .trim()
          .split('|')
          .slice(1, -1)
          .map((c) => `<td>${renderInlineMarkdown(c.trim())}</td>`)
          .join('')
        bodyRows.push(`<tr>${cells}</tr>`)
      }
      htmlParts.push(
        `<div class="md-table-wrap"><table><thead><tr>${headers}</tr></thead><tbody>${bodyRows.join('')}</tbody></table></div>`
      )
      continue
    }

    if (/^---+$/.test(trimmed)) {
      closeLists()
      htmlParts.push('<hr />')
      continue
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/)
    if (headingMatch) {
      closeLists()
      const level = headingMatch[1].length
      htmlParts.push(`<h${level}>${renderInlineMarkdown(headingMatch[2])}</h${level}>`)
      continue
    }

    if (trimmed.startsWith('> ')) {
      closeLists()
      htmlParts.push(`<blockquote>${renderInlineMarkdown(trimmed.slice(2))}</blockquote>`)
      continue
    }

    const ulMatch = trimmed.match(/^[-*+]\s+(.+)$/)
    if (ulMatch) {
      if (inOl) {
        htmlParts.push('</ol>')
        inOl = false
      }
      if (!inUl) {
        htmlParts.push('<ul>')
        inUl = true
      }
      htmlParts.push(`<li>${renderInlineMarkdown(ulMatch[1])}</li>`)
      continue
    }

    const olMatch = trimmed.match(/^\d+\.\s+(.+)$/)
    if (olMatch) {
      if (inUl) {
        htmlParts.push('</ul>')
        inUl = false
      }
      if (!inOl) {
        htmlParts.push('<ol>')
        inOl = true
      }
      htmlParts.push(`<li>${renderInlineMarkdown(olMatch[1])}</li>`)
      continue
    }

    closeLists()
    htmlParts.push(`<p>${renderInlineMarkdown(trimmed)}</p>`)
  }

  closeLists()
  if (inCode) {
    htmlParts.push(`<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
  }
  return DOMPurify.sanitize(htmlParts.join('\n'))
}

const renderedMarkdownHtml = computed(() => renderMarkdownToHtml(editableMd.value))

function normalizePointList(items: unknown): string[] {
  if (!Array.isArray(items)) return []
  return items
    .map((item) => {
      if (typeof item === 'string') return item
      if (item && typeof item === 'object') {
        const obj = item as Record<string, unknown>
        const title = String(obj.title ?? obj.topic ?? '').trim()
        const detail = String(obj.summary ?? obj.conclusion ?? obj.detail ?? '').trim()
        if (title && detail) return `${title}：${detail}`
        return title || detail || JSON.stringify(obj)
      }
      return String(item)
    })
    .filter(Boolean)
}

const structuredPoints = computed(() => {
  const parsed = parseStructuredJson(currentMinutes.value?.structuredJson)
  const participants = Array.isArray(parsed.participants)
    ? parsed.participants.map((p) => String(p))
    : []
  const topics = normalizePointList(parsed.topics)
  const decisions = normalizePointList(parsed.decisions)
  const openIssues = [
    ...normalizePointList(parsed.openIssues),
    ...normalizePointList(parsed.divergences),
    ...normalizePointList(parsed.risks),
  ]

  return { participants, topics, decisions, openIssues }
})

function priorityLabel(priority: ActionPriority): string {
  return priority === '1' ? '高' : priority === '3' ? '低' : '中'
}

function priorityTagType(priority: ActionPriority): 'danger' | 'warning' | 'info' {
  return priority === '1' ? 'danger' : priority === '3' ? 'info' : 'warning'
}

function formatDateTime(val?: string | null): string {
  if (!val) return '-'
  return parseTime(val, '{y}-{m}-{d} {h}:{i}') || val
}

function shortTime(val?: string | null): string {
  if (!val) return ''
  return parseTime(val, '{m}-{d} {h}:{i}') || val
}

function stopAnalysisPolling() {
  if (analysisPollTimer !== null) {
    window.clearInterval(analysisPollTimer)
    analysisPollTimer = null
  }
}

function startAnalysisPolling(targetMinutesId?: number) {
  if (analysisPollTimer !== null) return
  analysisPollTimer = window.setInterval(() => {
    void fetchAnalysisForVersion(targetMinutesId ?? selectedMinutesId.value, true)
  }, 2500)
}

function cacheAnalysisOnVersion(
  minutesId: number | null | undefined,
  report: MinutesAnalysisReportData | null
) {
  if (!minutesId || !report) return
  const target = versions.value.find((v) => v.minutesId === minutesId)
  if (!target) return
  const parsed = parseStructuredJson(target.structuredJson)
  target.structuredJson = {
    ...parsed,
    analysisReport: report,
  }
}

async function fetchAnalysisForVersion(minutesId?: number, silent = false) {
  if (!meetingId.value) return
  try {
    const res = await getMeetingMinutesAnalysis(
      meetingId.value,
      minutesId ? { minutesId } : undefined
    )
    const data = res?.data
    if (!data) return

    // 若用户在请求期间已经切换了版本，则忽略旧响应
    if (minutesId && selectedMinutesId.value && minutesId !== selectedMinutesId.value) {
      return
    }

    const wasAnalyzing = backgroundAnalyzing.value
    backgroundAnalyzing.value = Boolean(data.analyzing)
    if (data.analysisReport) {
      analysisReport.value = data.analysisReport
      cacheAnalysisOnVersion(data.minutesId ?? minutesId, data.analysisReport)
    } else if (!data.analyzing) {
      analysisReport.value = null
    }

    if (data.analyzing) {
      startAnalysisPolling(minutesId)
    } else {
      stopAnalysisPolling()
      if (wasAnalyzing && data.analysisReport) {
        modal.msgSuccess('AI 纪要深度分析已生成')
      }
    }
  } catch {
    if (!silent) {
      modal.msgError('获取 AI 纪要分析失败')
    }
    stopAnalysisPolling()
  }
}

async function handleAnalyze(forceRegenerate: boolean) {
  if (!meetingId.value || !currentMinutes.value) return
  analyzing.value = true
  try {
    const res = await analyzeMeetingMinutes(meetingId.value, {
      minutesId: currentMinutes.value.minutesId,
      forceRegenerate,
      background: true,
    })
    const data = res?.data
    if (data?.analyzing) {
      backgroundAnalyzing.value = true
      startAnalysisPolling(currentMinutes.value.minutesId)
      modal.msgSuccess('已开始后台生成 AI 纪要分析，完成后将自动展示')
    } else if (data?.analysisReport) {
      analysisReport.value = data.analysisReport
      cacheAnalysisOnVersion(
        data.minutesId ?? currentMinutes.value.minutesId,
        data.analysisReport
      )
      backgroundAnalyzing.value = false
      stopAnalysisPolling()
      modal.msgSuccess(forceRegenerate ? '已重新生成 AI 纪要深度分析' : 'AI 纪要深度分析已生成')
    } else {
      await fetchAnalysisForVersion(currentMinutes.value.minutesId, true)
    }
  } finally {
    analyzing.value = false
  }
}

async function loadServiceHealth() {
  try {
    const res = await getMeetingAIServiceHealth()
    serviceHealth.value = res?.data ?? null
  } catch {
    serviceHealth.value = null
  }
}

function stopReprocessPolling() {
  if (reprocessPollTimer !== null) {
    window.clearInterval(reprocessPollTimer)
    reprocessPollTimer = null
  }
}

function startReprocessPolling() {
  if (reprocessPollTimer !== null) return
  reprocessPollTimer = window.setInterval(() => {
    void pollReprocessStatus()
  }, 2000)
}

async function pollReprocessStatus() {
  if (!meetingId.value) return
  try {
    const res = await getMeetingReprocessStatus(meetingId.value)
    const status = res?.data
    if (!status) return
    const wasRunning = reprocessing.value
    reprocessStatus.value = status
    reprocessing.value = Boolean(status.running)
    if (status.running) {
      startReprocessPolling()
    } else {
      stopReprocessPolling()
      if (wasRunning) {
        if (status.stage === 'completed') {
          modal.msgSuccess(status.message || '录音转写与纪要汇总已完成')
        } else if (status.stage === 'failed') {
          modal.msgError(status.message || status.error || '重新转写并汇总失败')
        }
        await loadAll()
      }
    }
  } catch {
    stopReprocessPolling()
  }
}

async function handleReprocess(retranscribeAll: boolean) {
  if (!meetingId.value) return
  if (retranscribeAll) {
    try {
      await modal.confirm('确定强制重新转写本场会议的全部录音段并重新汇总纪要吗？')
    } catch {
      return
    }
  }
  reprocessing.value = true
  try {
    const res = await reprocessMeetingRecordings(meetingId.value, {
      retranscribeAll,
      regenerateMinutes: true,
      background: true,
    })
    const status = res?.data
    if (status) {
      reprocessStatus.value = status
      reprocessing.value = Boolean(status.running)
      if (status.running) {
        modal.msgSuccess(status.message || '已开始后台重新转写并汇总纪要')
        startReprocessPolling()
      } else {
        modal.msgSuccess(status.message || '重新转写与纪要汇总已完成')
        await loadAll()
      }
    }
  } catch {
    reprocessing.value = false
    void loadServiceHealth()
  }
}

function handleRecordingsImported() {
  activeTab.value = 'transcript'
  void loadAll()
}

function switchMainTab(tab: MinutesViewTab) {
  activeTab.value = tab
  const nextQuery = { ...route.query }
  if (tab === 'transcript') {
    nextQuery.tab = 'transcript'
  } else {
    delete nextQuery.tab
  }
  void router.replace({ query: nextQuery }).catch(() => {})
}

async function loadAll() {
  if (!meetingId.value) return
  loading.value = true
  try {
    const [meetingRes, minutesRes, actionsRes, transcriptsRes, recordingsRes, reprocRes] = await Promise.all([
      getMeeting(meetingId.value).catch(() => null),
      getMeetingMinutes(meetingId.value).catch(() => null),
      listMeetingActions({ meetingId: meetingId.value, pageNum: 1, pageSize: 100 }).catch(
        () => null
      ),
      listMeetingTranscripts(meetingId.value, { isFinal: true }).catch(() => null),
      listMeetingRecordings(meetingId.value).catch(() => null),
      getMeetingReprocessStatus(meetingId.value).catch(() => null),
    ])

    if (meetingRes?.data) {
      meeting.value = meetingRes.data
    }
    transcripts.value = unwrapListResponse(transcriptsRes)
    recordings.value = unwrapListResponse(recordingsRes)
    if (reprocRes?.data) {
      reprocessStatus.value = reprocRes.data
      reprocessing.value = Boolean(reprocRes.data.running)
      if (reprocRes.data.running) {
        startReprocessPolling()
      } else {
        stopReprocessPolling()
      }
    }

    const rawData = minutesRes?.data
    let versionList: MeetingMinutesItem[] = []
    let isBgGenerating = false
    let isBgAnalyzing = false
    if (Array.isArray(rawData)) {
      versionList = rawData
      needsMinutesRegenerate.value = false
      minutesSyncHint.value = ''
    } else if (rawData && typeof rawData === 'object') {
      const detail = rawData as MeetingMinutesDetail
      isBgGenerating = Boolean(detail.generating)
      isBgAnalyzing = Boolean(detail.analyzing)
      needsMinutesRegenerate.value = Boolean(detail.needsMinutesRegenerate)
      minutesSyncHint.value = detail.minutesSyncHint || ''
      if (detail.meeting) meeting.value = detail.meeting
      if (Array.isArray(detail.versions) && detail.versions.length > 0) {
        versionList = detail.versions
      } else if (detail.latest) {
        versionList = [detail.latest]
      }
      if (Array.isArray(detail.actions) && !actionsRes?.rows) {
        actions.value = detail.actions
      }
    }
    backgroundGenerating.value = isBgGenerating
    backgroundAnalyzing.value = isBgAnalyzing
    if (isBgGenerating && pollTimer === null) {
      pollTimer = window.setInterval(() => {
        void loadAll()
      }, 2500)
    } else if (!isBgGenerating && pollTimer !== null) {
      window.clearInterval(pollTimer)
      pollTimer = null
    }

    versionList.sort((a, b) => (b.version || 0) - (a.version || 0))
    versions.value = versionList

    if (versionList.length > 0) {
      const keepExisting = versionList.find((v) => v.minutesId === selectedMinutesId.value)
      const active = keepExisting ?? versionList[0]
      selectedMinutesId.value = active.minutesId
      editableMd.value = active.summaryMd || ''

      const embedded = extractAnalysisReportFromMinutes(active)
      if (embedded) {
        analysisReport.value = embedded
        if (isBgAnalyzing) {
          startAnalysisPolling(active.minutesId)
        } else {
          stopAnalysisPolling()
        }
      } else {
        analysisReport.value = null
        await fetchAnalysisForVersion(active.minutesId, true)
      }
    } else {
      selectedMinutesId.value = undefined
      editableMd.value = ''
      analysisReport.value = null
      stopAnalysisPolling()
    }

    if (actionsRes?.rows) {
      actions.value = actionsRes.rows
    }
  } finally {
    loading.value = false
  }
}

async function loadChats() {
  try {
    const res = await listFeishuChats()
    feishuChats.value = unwrapListResponse(res)
  } catch {
    feishuChats.value = []
  }
}

async function handleVersionChange(minutesId: number) {
  wecomPushResult.value = null
  const target = versions.value.find((v) => v.minutesId === minutesId) ?? null
  if (target) {
    editableMd.value = target.summaryMd || ''
  }
  stopAnalysisPolling()
  activeMatchIndex.value = 0
  matchCount.value = 0

  const embedded = extractAnalysisReportFromMinutes(target)
  if (embedded) {
    analysisReport.value = embedded
    backgroundAnalyzing.value = false
  } else {
    analysisReport.value = null
    await fetchAnalysisForVersion(minutesId, true)
  }
}

function toggleSearchBar() {
  searchOpen.value = !searchOpen.value
  if (searchOpen.value) {
    activeTab.value = 'summary'
    summaryStyle.value = 'card'
    nextTick(() => {
      searchInputRef.value?.focus()
    })
  } else {
    searchKeyword.value = ''
    matchCount.value = 0
    activeMatchIndex.value = 0
  }
}

function closeSearchBar() {
  searchOpen.value = false
  searchKeyword.value = ''
  matchCount.value = 0
  activeMatchIndex.value = 0
}

function handleMatchCountChange(count: number) {
  matchCount.value = count
  if (count === 0) {
    activeMatchIndex.value = 0
  } else if (activeMatchIndex.value >= count) {
    activeMatchIndex.value = 0
  }
}

function stepMatch(delta: number) {
  if (matchCount.value <= 0) return
  const next = (activeMatchIndex.value + delta + matchCount.value) % matchCount.value
  activeMatchIndex.value = next
  reportRef.value?.scrollToMatch(next)
}

function handleFontScaleChange(scale: number) {
  if (Number.isFinite(scale) && scale > 0) {
    fontScale.value = scale
  }
}

function serializeAnalysisToPlainText(report: MinutesAnalysisReportData): string {
  const lines: string[] = []
  const cleanMd = (s?: string) => (s || '').replace(/\*\*([^*]+)\*\*/g, '$1').trim()

  lines.push(`【${report.hero?.category || '会议纪要'}】${report.hero?.title || ''}`)
  if (report.hero?.timeLabel) lines.push(`时间：${report.hero.timeLabel}`)
  if (report.hero?.subtitle) lines.push(`摘要：${cleanMd(report.hero.subtitle)}`)
  if (report.hero?.tags?.length) lines.push(`标签：${report.hero.tags.join(' / ')}`)
  lines.push('')

  if (report.outline?.length) {
    lines.push('=== 大纲 ===')
    report.outline.forEach((item, idx) => {
      lines.push(`${idx + 1}. ${item.title}${item.timeRange ? ` (${item.timeRange})` : ''}`)
    })
    lines.push('')
  }

  for (const seg of report.segments || []) {
    lines.push(`## ${seg.title}${seg.timeRange ? ` [${seg.timeRange}]` : ''}`)
    if (seg.summary) lines.push(cleanMd(seg.summary))
    for (const p of seg.calloutParagraphs || []) {
      lines.push(`> ${cleanMd(p)}`)
    }
    for (const mod of seg.modules || []) {
      lines.push(`\n${mod.no}. ${mod.title}`)
      for (const grp of mod.groups || []) {
        if (grp.title) lines.push(`  [${grp.title}]`)
        for (const b of grp.bullets || []) {
          lines.push(`  - ${cleanMd(b)}`)
        }
      }
      if (mod.compare) {
        if (mod.compare.left) {
          lines.push(`  [${mod.compare.left.title}]`)
          for (const b of mod.compare.left.bullets || []) lines.push(`  - ${cleanMd(b)}`)
        }
        if (mod.compare.right) {
          lines.push(`  [${mod.compare.right.title}]`)
          for (const b of mod.compare.right.bullets || []) lines.push(`  - ${cleanMd(b)}`)
        }
      }
      for (const q of mod.quotes || []) {
        lines.push(`  “${cleanMd(q.quote)}” —— ${q.speaker}`)
      }
      for (const ins of mod.insights || []) {
        lines.push(`  [AI 洞察] ${cleanMd(ins)}`)
      }
    }
    lines.push('')
  }

  if (report.sceneInsight) {
    lines.push('=== 智能场景洞察 ===')
    lines.push(
      `场景类型：${report.sceneInsight.sceneType} | 综合评分：${report.sceneInsight.overallScore}/100`
    )
    if (report.sceneInsight.executiveSummary) {
      lines.push(report.sceneInsight.executiveSummary)
    }
  }

  return lines.join('\n').trim()
}

async function handleCopyContent() {
  const text =
    summaryStyle.value === 'markdown' || !analysisReport.value
      ? editableMd.value
      : serializeAnalysisToPlainText(analysisReport.value)
  if (!text.trim()) {
    modal.msgWarning('当前没有可复制的内容')
    return
  }

  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const textarea = document.createElement('textarea')
      textarea.value = text
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      document.body.removeChild(textarea)
    }
    modal.msgSuccess('已复制会议纪要分析内容到剪贴板')
  } catch {
    modal.msgError('复制失败，请检查浏览器剪贴板权限')
  }
}

async function handleGenerate() {
  generating.value = true
  try {
    const res = await generateMeetingMinutes(meetingId.value)
    if (res.data?.minutesId) {
      selectedMinutesId.value = res.data.minutesId
    }
    modal.msgSuccess('已基于最新逐字稿与观点生成新版会议纪要')
    await loadAll()
  } finally {
    generating.value = false
  }
}

async function handleSave(createNewVersion: boolean) {
  if (!currentMinutes.value) return
  saving.value = true
  try {
    const res = await updateMeetingMinutes(currentMinutes.value.minutesId, {
      summaryMd: editableMd.value,
      createNewVersion,
    })
    if (res.data?.minutesId) {
      selectedMinutesId.value = res.data.minutesId
    }
    modal.msgSuccess(createNewVersion ? '已另存为新版本' : '纪要已保存')
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function handleExport() {
  if (!currentMinutes.value) return
  exporting.value = true
  const filename = `${meeting.value?.title || '会议纪要'}_v${currentMinutes.value.version}.md`
  try {
    const blob = await exportMeetingMinutes(currentMinutes.value.minutesId)
    if (blob && blob.size > 0) {
      saveAs(blob, filename)
    } else {
      saveAs(new Blob([editableMd.value], { type: 'text/markdown;charset=utf-8' }), filename)
    }
    modal.msgSuccess('Markdown 纪要已开始下载')
  } catch {
    saveAs(new Blob([editableMd.value], { type: 'text/markdown;charset=utf-8' }), filename)
  } finally {
    exporting.value = false
  }
}

const isWebhookFeishuMode = computed(() => {
  const id = (feishuForm.feishuChatId || '').trim()
  if (id.startsWith('https://open.feishu.cn/open-apis/bot/v2/hook/') || id.startsWith('https://open.larksuite.com/open-apis/bot/v2/hook/')) {
    return true
  }
  const matched = feishuChats.value.find((c) => c.chatId === id)
  if (matched?.mode === 'webhook') return true
  return feishuChats.value.length > 0 && feishuChats.value.every((c) => c.mode === 'webhook')
})

function openFeishuDialog() {
  lastPushResult.value = null
  const firstChat = feishuChats.value[0]
  feishuForm.feishuChatId =
    firstChat?.mode === 'webhook'
      ? firstChat.chatId
      : meeting.value?.feishuChatId || firstChat?.chatId || 'oc_demo_product_group'
  feishuForm.syncDoc = firstChat?.mode !== 'webhook'
  feishuForm.sendCard = true
  feishuForm.syncActions = true
  feishuDialogOpen.value = true
}

async function handlePushFeishu() {
  if (!currentMinutes.value) return
  if (!feishuForm.feishuChatId) {
    modal.msgWarning('请先选择或输入目标飞书群 ID')
    return
  }
  pushingFeishu.value = true
  try {
    const res = await pushMinutesToFeishu(currentMinutes.value.minutesId, { ...feishuForm })
    lastPushResult.value = res.data
    modal.msgSuccess('同步飞书成功！')
    await loadAll()
  } finally {
    pushingFeishu.value = false
  }
}

async function handleQuickAddAction() {
  const title = quickTaskTitle.value.trim()
  if (!title) return
  quickAdding.value = true
  try {
    await addMeetingAction({
      meetingId: meetingId.value,
      minutesId: currentMinutes.value?.minutesId ?? null,
      taskTitle: title,
      taskDetail: '',
      assigneeName: quickAssignee.value.trim(),
      priority: '2',
      dueDate: null,
      status: '0',
    })
    quickTaskTitle.value = ''
    quickAssignee.value = ''
    modal.msgSuccess('已添加待办')
    await loadAll()
  } finally {
    quickAdding.value = false
  }
}

function openActionDialog(item?: ActionItem) {
  if (item) {
    Object.assign(actionForm, {
      actionId: item.actionId,
      meetingId: item.meetingId,
      minutesId: item.minutesId ?? currentMinutes.value?.minutesId ?? null,
      taskTitle: item.taskTitle,
      taskDetail: item.taskDetail ?? '',
      assigneeName: item.assigneeName ?? '',
      priority: item.priority || '2',
      dueDate: item.dueDate ?? null,
      status: item.status || '0',
    })
  } else {
    Object.assign(actionForm, {
      actionId: undefined,
      meetingId: meetingId.value,
      minutesId: currentMinutes.value?.minutesId ?? null,
      taskTitle: '',
      taskDetail: '',
      assigneeName: '',
      priority: '2',
      dueDate: null,
      status: '0',
    })
  }
  actionDialogOpen.value = true
}

async function submitActionForm() {
  if (!actionFormRef.value) return
  const valid = await actionFormRef.value.validate().catch(() => false)
  if (!valid) return

  savingAction.value = true
  try {
    if (actionForm.actionId) {
      await updateMeetingAction({ ...actionForm })
      modal.msgSuccess('待办已更新')
    } else {
      await addMeetingAction({ ...actionForm })
      modal.msgSuccess('待办已新增')
    }
    actionDialogOpen.value = false
    await loadAll()
  } finally {
    savingAction.value = false
  }
}

async function toggleActionDone(item: ActionItem, done: boolean) {
  const nextStatus = done ? '2' : '0'
  await updateMeetingAction({
    actionId: item.actionId,
    meetingId: item.meetingId,
    minutesId: item.minutesId ?? null,
    taskTitle: item.taskTitle,
    taskDetail: item.taskDetail ?? '',
    assigneeName: item.assigneeName ?? '',
    priority: item.priority,
    dueDate: item.dueDate ?? null,
    status: nextStatus,
  })
  item.status = nextStatus
}

async function handleDispatchWecom() {
  const minutes = currentMinutes.value
  if (!minutes) return
  pushingWecom.value = true
  try {
    const res = await dispatchMinutesWecom(minutes.minutesId)
    const data = res.data
    wecomPushResult.value = data ?? null
    if (data) {
      minutes.wecomPushStatus = data.pushStatus === '1' ? '1' : '2'
      minutes.wecomPushTime = data.pushTime || new Date().toISOString()
      minutes.wecomPushMessage = data.message || ''
    }
    if (data?.ok) {
      modal.msgSuccess(
        `企微精准分发完成：已推送参会人 ${data.sentMinutesCount}/${data.attendeeCount} 人，责任人待办卡片 ${data.sentActionCardCount} 张`
      )
    } else {
      modal.msgWarning(data?.message || '企微分发未成功，请检查企微通道配置')
    }
  } finally {
    pushingWecom.value = false
  }
}

async function handleSyncSingleAction(item: ActionItem) {
  syncingActionId.value = item.actionId
  try {
    const res = await syncActionToFeishu(item.actionId)
    item.feishuTaskGuid = res.data?.feishuTaskGuid || item.feishuTaskGuid
    modal.msgSuccess(`飞书任务同步成功：${item.feishuTaskGuid}`)
  } finally {
    syncingActionId.value = null
  }
}

function handleDeleteAction(item: ActionItem) {
  modal
    .confirm(`确定删除待办“${item.taskTitle}”吗？`)
    .then(() => delMeetingAction(item.actionId))
    .then(() => {
      modal.msgSuccess('已删除')
      loadAll()
    })
    .catch(() => {})
}

function goBackList() {
  router.push('/meeting/list')
}

function goMeetingRoom() {
  router.push(`/meeting/room/${meetingId.value}`)
}

watch(searchKeyword, () => {
  activeMatchIndex.value = 0
})

watch(
  () => route.query.tab,
  (tab) => {
    activeTab.value = tab === 'transcript' ? 'transcript' : 'summary'
  }
)

watch(meetingId, () => {
  stopAnalysisPolling()
  stopReprocessPolling()
  loadAll()
})

onBeforeUnmount(() => {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
  stopAnalysisPolling()
  stopReprocessPolling()
})

onMounted(() => {
  loadAll()
  loadChats()
  loadServiceHealth()
})
</script>

<style scoped lang="scss">
.meeting-minutes-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
  max-width: 100%;
  min-width: 0;
  box-sizing: border-box;
}

.minutes-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 12px;
  padding: 12px 16px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  max-width: 100%;
  box-sizing: border-box;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  flex: 1 1 280px;
}

.meeting-heading {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;

  .heading-top {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
  }

  .meeting-title {
    margin: 0;
    font-size: 18px;
    font-weight: 700;
    color: #0f172a;
    word-break: break-word;
  }

  .meeting-sub {
    font-size: 12px;
    color: #64748b;
  }
}

.toolbar-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  max-width: 100%;
}

.feishu-btn {
  font-weight: 600;
}

.style-switch-group {
  margin-right: 4px;
}

.empty-actions-row {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
}

/* ==================== 钉钉闪记主视图导航栏 ==================== */
.minutes-tabs-bar {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 0 16px;
  min-height: 52px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  max-width: 100%;
  box-sizing: border-box;
}

.minutes-tabs-nav {
  display: flex;
  align-items: stretch;
  flex-wrap: wrap;
  gap: 4px;
  min-width: 0;
}

.minutes-tab-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 15px 12px;
  border: none;
  background: transparent;
  font-size: 14px;
  font-weight: 500;
  color: #64748b;
  cursor: pointer;
  transition: color 0.2s ease;

  &:hover {
    color: #1f2329;
  }

  &.is-active {
    color: #2563eb;
    font-weight: 700;

    &::after {
      content: '';
      position: absolute;
      left: 10px;
      right: 10px;
      bottom: 0;
      height: 2.5px;
      border-radius: 2px 2px 0 0;
      background: #2563eb;
    }
  }
}

.tab-count-badge {
  padding: 1px 6px;
  border-radius: 999px;
  background: #eef2ff;
  color: #4f6ef7;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.4;
}

.tab-score-badge {
  padding: 1px 7px;
  border-radius: 999px;
  background: linear-gradient(135deg, rgba(99, 102, 241, 0.14), rgba(56, 189, 248, 0.14));
  color: #4f46e5;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.4;
}

.tab-dirty-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f59e0b;
}

.minutes-tabs-tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 8px 0;
}

.search-tool-wrap {
  position: relative;
}

.tool-icon-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: #475569;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.18s ease;

  svg {
    width: 15px;
    height: 15px;
    flex-shrink: 0;
  }

  .font-glyph {
    font-weight: 700;
    font-size: 13px;
    line-height: 1;
  }

  &:hover {
    background: #f1f5f9;
    color: #0f172a;
  }

  &.is-active {
    background: #eef2ff;
    border-color: #c7d2fe;
    color: #3b52d6;
  }
}

.tool-analyze-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 13px;
  border-radius: 999px;
  border: none;
  background: linear-gradient(135deg, #6366f1 0%, #4f6ef7 55%, #38bdf8 100%);
  color: #ffffff;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 4px 14px -4px rgba(79, 110, 247, 0.52);
  transition: transform 0.18s ease, box-shadow 0.18s ease, opacity 0.18s ease;

  svg {
    width: 14px;
    height: 14px;

    &.is-spinning {
      animation: spin360 1s linear infinite;
    }
  }

  &:hover:not(:disabled) {
    transform: translateY(-1px);
    box-shadow: 0 7px 18px -4px rgba(79, 110, 247, 0.62);
  }

  &:disabled {
    opacity: 0.72;
    cursor: not-allowed;
  }
}

/* 悬浮搜索条 */
.search-popover {
  position: absolute;
  top: calc(100% + 10px);
  right: 0;
  z-index: 40;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 8px 6px 12px;
  min-width: 290px;
  border-radius: 11px;
  background: #ffffff;
  border: 1px solid #dbe3ee;
  box-shadow: 0 14px 36px -12px rgba(15, 23, 42, 0.22);
}

.search-popover__input {
  flex: 1;
  min-width: 140px;
  border: none;
  outline: none;
  background: transparent;
  font-size: 13px;
  color: #1f2329;

  &::placeholder {
    color: #94a3b8;
  }
}

.search-popover__count {
  font-size: 11.5px;
  font-weight: 600;
  color: #64748b;
  padding: 0 4px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.search-popover__nav,
.search-popover__close {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: #64748b;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background-color 0.16s ease, color 0.16s ease;

  svg {
    width: 14px;
    height: 14px;
  }

  &:hover:not(:disabled) {
    background: #f1f5f9;
    color: #0f172a;
  }

  &:disabled {
    opacity: 0.35;
    cursor: not-allowed;
  }
}

.search-pop-enter-active,
.search-pop-leave-active {
  transition: opacity 0.18s ease, transform 0.18s ease;
}

.search-pop-enter-from,
.search-pop-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

/* 尚未生成 AI 深度分析时的引导卡 */
.analysis-empty-guide {
  position: relative;
  overflow: hidden;
  background:
    radial-gradient(60% 80% at 88% 12%, rgba(99, 102, 241, 0.13) 0%, transparent 62%),
    radial-gradient(45% 70% at 12% 92%, rgba(74, 155, 174, 0.12) 0%, transparent 66%),
    #ffffff;
  border: 1px solid #e6ecf2;
  border-radius: 16px;
  padding: 52px 32px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  box-shadow: 0 6px 24px -10px rgba(15, 23, 42, 0.08);
}

.guide-orb {
  position: absolute;
  width: 260px;
  height: 260px;
  border-radius: 50%;
  top: -120px;
  right: -80px;
  background: radial-gradient(circle, rgba(129, 140, 248, 0.22) 0%, transparent 70%);
  pointer-events: none;
}

.guide-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: 999px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 12px;
  font-weight: 700;

  svg {
    width: 14px;
    height: 14px;
  }
}

.guide-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  color: #1f2329;
}

.guide-desc {
  margin: 0;
  max-width: 520px;
  font-size: 13.5px;
  line-height: 1.7;
  color: #64748b;
}

.guide-features {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin: 4px 0 8px;
}

.guide-feature-chip {
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.85);
  border: 1px solid #e2e8f0;
  font-size: 12px;
  color: #475569;
}

.guide-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: center;
  gap: 12px;
}

.guide-cta-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 11px 24px;
  border: none;
  border-radius: 999px;
  background: linear-gradient(135deg, #6366f1 0%, #4f6ef7 52%, #38bdf8 100%);
  color: #ffffff;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 10px 24px -6px rgba(79, 110, 247, 0.56);
  transition: transform 0.2s ease, box-shadow 0.2s ease;

  svg {
    width: 16px;
    height: 16px;

    &.is-spinning {
      animation: spin360 1s linear infinite;
    }
  }

  &:hover:not(:disabled) {
    transform: translateY(-1px);
    box-shadow: 0 14px 28px -6px rgba(79, 110, 247, 0.64);
  }

  &:disabled {
    opacity: 0.72;
    cursor: not-allowed;
  }
}

@keyframes spin360 {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.empty-panel {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 48px 0;
}

.minutes-body {
  display: grid;
  grid-template-columns: minmax(0, 880px) minmax(320px, 1fr);
  gap: 16px;
  align-items: start;
  justify-content: center;

  &.is-immersive {
    grid-template-columns: minmax(0, 860px);
    justify-content: center;
  }
}

.minutes-main-stage {
  min-width: 0;
}

.editor-panel {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid #e2e8f0;
  background: #f8fafc;

  .panel-title {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }

  .dirty-dot {
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 999px;
    background: #fef3c7;
    color: #b45309;
    font-weight: 600;
  }
}

.editor-workspace {
  min-height: 620px;

  &.mode-split {
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
}

.md-source-pane {
  border-right: 1px solid #e2e8f0;

  :deep(.el-textarea__inner) {
    min-height: 620px !important;
    border: none;
    box-shadow: none;
    border-radius: 0;
    padding: 16px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 13px;
    line-height: 1.7;
    color: #1e293b;
  }
}

.md-preview-pane {
  padding: 18px 22px;
  max-height: 760px;
  overflow-y: auto;
}

.markdown-body {
  font-size: 14px;
  line-height: 1.75;
  color: #1e293b;

  :deep(h1) {
    font-size: 22px;
    margin: 0 0 12px;
    padding-bottom: 8px;
    border-bottom: 1px solid #e2e8f0;
    color: #0f172a;
  }

  :deep(h2) {
    font-size: 17px;
    margin: 18px 0 8px;
    color: #0f172a;
  }

  :deep(h3) {
    font-size: 15px;
    margin: 14px 0 6px;
    color: #1e293b;
  }

  :deep(p) {
    margin: 8px 0;
  }

  :deep(ul),
  :deep(ol) {
    padding-left: 20px;
    margin: 8px 0;
  }

  :deep(li) {
    margin: 4px 0;
  }

  :deep(blockquote) {
    margin: 10px 0;
    padding: 8px 14px;
    border-left: 3px solid #0ea5e9;
    background: #f8fafc;
    color: #475569;
    border-radius: 0 6px 6px 0;
  }

  :deep(code) {
    padding: 1px 5px;
    border-radius: 4px;
    background: #f1f5f9;
    font-size: 12px;
    color: #0f172a;
  }

  :deep(pre) {
    padding: 12px;
    border-radius: 8px;
    background: #0f172a;
    color: #e2e8f0;
    overflow-x: auto;
    code {
      background: transparent;
      color: inherit;
    }
  }

  :deep(.md-table-wrap) {
    overflow-x: auto;
    margin: 10px 0;
  }

  :deep(table) {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
    th,
    td {
      border: 1px solid #e2e8f0;
      padding: 6px 10px;
      text-align: left;
    }
    th {
      background: #f8fafc;
      font-weight: 600;
    }
  }
}

.side-column {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.side-card {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px 16px;
}

.side-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;

  .card-title {
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }
}

.feishu-receipt-card {
  background: linear-gradient(135deg, #ecfdf5 0%, #f0f9ff 100%);
  border-color: #86efac;
}

.receipt-rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  color: #334155;

  .receipt-row {
    display: flex;
    align-items: baseline;
    gap: 4px;
    word-break: break-all;
  }

  .receipt-label {
    flex-shrink: 0;
    color: #64748b;
  }

  .receipt-link {
    color: #0284c7;
    text-decoration: underline;
  }

  .receipt-code {
    background: rgba(255, 255, 255, 0.8);
    padding: 1px 6px;
    border-radius: 4px;
    font-size: 11px;
  }
}

.point-section {
  margin-bottom: 10px;
  &:last-child {
    margin-bottom: 0;
  }

  .point-label {
    font-size: 12px;
    font-weight: 700;
    color: #334155;
    margin-bottom: 5px;
    &.is-success {
      color: #047857;
    }
    &.is-warn {
      color: #c2410c;
    }
  }

  .tag-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .point-list {
    margin: 0;
    padding-left: 18px;
    font-size: 13px;
    color: #334155;
    line-height: 1.6;
    li {
      margin-bottom: 3px;
    }
  }
}

.quick-add-row {
  display: flex;
  gap: 6px;
  margin-bottom: 12px;
}

.action-items-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 440px;
  overflow-y: auto;
}

.action-item-row {
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  display: flex;
  flex-direction: column;
  gap: 6px;

  &.is-done {
    opacity: 0.72;
    .action-title {
      text-decoration: line-through;
      color: #94a3b8;
    }
  }

  .action-row-top {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8px;
  }

  .action-title {
    font-size: 13px;
    font-weight: 600;
    color: #0f172a;
    white-space: normal;
  }

  .action-row-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    color: #64748b;
  }

  .action-row-ops {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    border-top: 1px dashed #e2e8f0;
    padding-top: 5px;
  }
}

.empty-mini {
  font-size: 12px;
  color: #94a3b8;
  text-align: center;
  padding: 16px 8px;
}

.sync-checkboxes {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.push-result-box {
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: 10px;
  background: #ecfdf5;
  border: 1px solid #6ee7b7;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: #065f46;

  .push-result-head {
    font-weight: 700;
    margin-bottom: 2px;
  }

  .push-result-item {
    display: flex;
    gap: 6px;
    word-break: break-all;
    .k {
      flex-shrink: 0;
      color: #047857;
    }
    a {
      color: #0284c7;
      text-decoration: underline;
    }
    code {
      background: rgba(255, 255, 255, 0.85);
      padding: 1px 6px;
      border-radius: 4px;
    }
  }
}

.stale-alert-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 4px;
}

.wecom-receipt-card {
  display: flex;
  flex-direction: column;
  gap: 10px;

  .wecom-dispatch-desc {
    font-size: 12px;
    line-height: 1.55;
    color: #64748b;
  }

  .wecom-dispatch-btn {
    width: 100%;
  }

  .wecom-receipt-message {
    line-height: 1.5;
    word-break: break-all;
  }
}

.wecom-result-box {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 11px 12px;
  border-radius: 10px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  font-size: 12px;
  color: #1e3a8a;

  .wecom-result-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  b {
    font-variant-numeric: tabular-nums;

    &.is-warn {
      color: #dc2626;
    }
  }

  .wecom-result-note {
    padding-top: 4px;
    border-top: 1px dashed #bfdbfe;
    color: #475569;
    line-height: 1.5;
    word-break: break-all;
  }
}

@media (max-width: 1180px) {
  .minutes-body {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 720px) {
  .minutes-tabs-bar {
    padding: 0 12px;
  }

  .tool-icon-btn .tool-label {
    display: none;
  }

  .search-popover {
    right: -40px;
    min-width: 240px;
  }
}
</style>
