<script setup lang="ts">
/**
 * 录音中关窗提示：录音不会因关窗中断，可选择返回会议或关闭到托盘。
 */
const emit = defineEmits<{ (event: 'close'): void }>()

async function closeToTray(): Promise<void> {
  await window.desktop.closeToTray()
  emit('close')
}
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')">
    <div class="modal">
      <div class="modal-head">
        <div>
          <h3>录音正在进行</h3>
          <p>关闭窗口不会结束录音。请选择继续在托盘录音，或返回会议。</p>
        </div>
      </div>
      <div class="close-warning">
        <strong>录音中关闭窗口提示</strong><br />
        当前录音会继续保存在本机，网络恢复后自动加入上传队列。
      </div>
      <div class="modal-footer">
        <el-button @click="emit('close')">返回会议</el-button>
        <el-button type="primary" @click="closeToTray">关闭到托盘</el-button>
      </div>
    </div>
  </div>
</template>
