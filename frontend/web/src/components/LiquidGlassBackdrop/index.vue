<template>
  <div
    class="lg-ambient-root"
    aria-hidden="true"
  >
    <!-- 柔和流动极光光斑画布：为上层液态玻璃提供折射色源 -->
    <div class="lg-ambient-canvas">
      <span class="lg-orb lg-orb-1" />
      <span class="lg-orb lg-orb-2" />
      <span class="lg-orb lg-orb-3" />
      <span class="lg-orb lg-orb-4" />
      <div class="lg-caustic-ribbon" />
      <div class="lg-grain-overlay" />
    </div>

    <!-- 光学折射 SVG 滤镜定义（仅供装饰性玻璃边缘/光斑层使用，不模糊文字） -->
    <svg
      class="lg-svg-defs"
      width="0"
      height="0"
      focusable="false"
    >
      <defs>
        <filter
          id="lg-liquid-refract"
          x="-10%"
          y="-10%"
          width="120%"
          height="120%"
          color-interpolation-filters="sRGB"
        >
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.012 0.018"
            numOctaves="2"
            seed="7"
            result="noise"
          />
          <feGaussianBlur
            in="noise"
            stdDeviation="2.5"
            result="softNoise"
          />
          <feDisplacementMap
            in="SourceGraphic"
            in2="softNoise"
            scale="12"
            xChannelSelector="R"
            yChannelSelector="G"
          />
        </filter>
      </defs>
    </svg>
  </div>
</template>

<script lang="ts" setup>
import { onMounted, onUnmounted } from 'vue'

/**
 * 可响应鼠标流光反射的液态玻璃表面选择器。
 * 通过 CSS 变量 --lg-x / --lg-y 与 data-lg-hover 属性驱动镜面高光跟随。
 */
const GLASS_INTERACTIVE_SELECTOR = [
  '.stat-card',
  '.el-card',
  '.ant-card',
  '.insight-card',
  '.side-card',
  '.editor-panel',
  '.transcript-card',
  '.right-column',
  '.xiaomei-avatar-stage',
  '.config-card',
  '.config-header',
  '.config-footer',
  '.minutes-toolbar',
  '.search-bar',
  '.login-form',
  '.register-form',
  '.lock-card',
  '.pageHeaderContent',
].join(', ')

let activeEl: HTMLElement | null = null
let rafId: number | null = null
let pendingEvent: PointerEvent | null = null

function clearActiveHover() {
  if (activeEl) {
    activeEl.removeAttribute('data-lg-hover')
    activeEl = null
  }
}

function flushPointer() {
  rafId = null
  const e = pendingEvent
  pendingEvent = null
  if (!e) return

  const target = e.target instanceof Element ? e.target : null
  const surface = target ? (target.closest(GLASS_INTERACTIVE_SELECTOR) as HTMLElement | null) : null

  if (surface !== activeEl) {
    if (activeEl) {
      activeEl.removeAttribute('data-lg-hover')
    }
    activeEl = surface
    if (activeEl) {
      activeEl.setAttribute('data-lg-hover', 'true')
    }
  }

  if (activeEl) {
    const rect = activeEl.getBoundingClientRect()
    const x = e.clientX - rect.left
    const y = e.clientY - rect.top
    activeEl.style.setProperty('--lg-x', `${x.toFixed(1)}px`)
    activeEl.style.setProperty('--lg-y', `${y.toFixed(1)}px`)
  }
}

function handlePointerMove(e: PointerEvent) {
  if (e.pointerType === 'touch') return
  pendingEvent = e
  if (rafId === null) {
    rafId = window.requestAnimationFrame(flushPointer)
  }
}

function handlePointerLeave() {
  pendingEvent = null
  clearActiveHover()
}

onMounted(() => {
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  if (!reducedMotion) {
    window.addEventListener('pointermove', handlePointerMove, { passive: true })
    window.addEventListener('pointerleave', handlePointerLeave, { passive: true })
    window.addEventListener('blur', handlePointerLeave)
  }
})

onUnmounted(() => {
  window.removeEventListener('pointermove', handlePointerMove)
  window.removeEventListener('pointerleave', handlePointerLeave)
  window.removeEventListener('blur', handlePointerLeave)
  if (rafId !== null) {
    window.cancelAnimationFrame(rafId)
    rafId = null
  }
  clearActiveHover()
})
</script>

<style lang="scss" scoped>
.lg-ambient-root {
  position: fixed;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  overflow: hidden;
  user-select: none;
}

.lg-svg-defs {
  position: absolute;
  width: 0;
  height: 0;
  overflow: hidden;
}

.lg-ambient-canvas {
  position: absolute;
  inset: 0;
  background: var(--lg-canvas-bg);
  transition: background 0.45s cubic-bezier(0.22, 1, 0.36, 1);
}

.lg-orb {
  position: absolute;
  border-radius: 50%;
  filter: blur(80px);
  will-change: transform;
  opacity: var(--lg-orb-opacity, 0.82);
  transition: opacity 0.45s ease;
}

.lg-orb-1 {
  width: 52vw;
  height: 52vw;
  max-width: 760px;
  max-height: 760px;
  top: -16%;
  left: -10%;
  background: radial-gradient(circle at 40% 40%, var(--lg-orb-1), transparent 72%);
  animation: lgOrbDrift1 26s ease-in-out infinite alternate;
}

.lg-orb-2 {
  width: 48vw;
  height: 48vw;
  max-width: 680px;
  max-height: 680px;
  top: 8%;
  right: -12%;
  background: radial-gradient(circle at 55% 45%, var(--lg-orb-2), transparent 72%);
  animation: lgOrbDrift2 31s ease-in-out infinite alternate;
}

.lg-orb-3 {
  width: 54vw;
  height: 54vw;
  max-width: 780px;
  max-height: 780px;
  bottom: -22%;
  left: 20%;
  background: radial-gradient(circle at 50% 50%, var(--lg-orb-3), transparent 72%);
  animation: lgOrbDrift3 35s ease-in-out infinite alternate;
}

.lg-orb-4 {
  width: 36vw;
  height: 36vw;
  max-width: 520px;
  max-height: 520px;
  bottom: 12%;
  right: 16%;
  background: radial-gradient(circle at 50% 50%, var(--lg-orb-4), transparent 70%);
  animation: lgOrbDrift4 23s ease-in-out infinite alternate;
}

.lg-caustic-ribbon {
  position: absolute;
  inset: -15%;
  background: var(--lg-caustic-gradient);
  filter: url(#lg-liquid-refract) blur(34px);
  opacity: var(--lg-caustic-opacity, 0.42);
  transform: translate3d(0, 0, 0);
  animation: lgCausticWave 28s ease-in-out infinite alternate;
}

.lg-grain-overlay {
  position: absolute;
  inset: 0;
  opacity: var(--lg-grain-opacity, 0.028);
  background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 200 200' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
  background-size: 180px 180px;
}

@keyframes lgOrbDrift1 {
  0% {
    transform: translate3d(0, 0, 0) scale(1);
  }
  50% {
    transform: translate3d(6vw, 5vh, 0) scale(1.08);
  }
  100% {
    transform: translate3d(2vw, 11vh, 0) scale(0.95);
  }
}

@keyframes lgOrbDrift2 {
  0% {
    transform: translate3d(0, 0, 0) scale(1);
  }
  50% {
    transform: translate3d(-7vw, 6vh, 0) scale(1.06);
  }
  100% {
    transform: translate3d(-3vw, -5vh, 0) scale(0.94);
  }
}

@keyframes lgOrbDrift3 {
  0% {
    transform: translate3d(0, 0, 0) scale(1);
  }
  50% {
    transform: translate3d(5vw, -7vh, 0) scale(1.1);
  }
  100% {
    transform: translate3d(-6vw, -3vh, 0) scale(0.96);
  }
}

@keyframes lgOrbDrift4 {
  0% {
    transform: translate3d(0, 0, 0) scale(1);
  }
  100% {
    transform: translate3d(-5vw, -8vh, 0) scale(1.12);
  }
}

@keyframes lgCausticWave {
  0% {
    transform: translate3d(-2%, -1%, 0) rotate(-2deg) scale(1);
  }
  100% {
    transform: translate3d(2%, 2%, 0) rotate(2deg) scale(1.04);
  }
}

@media (prefers-reduced-motion: reduce) {
  .lg-orb,
  .lg-caustic-ribbon {
    animation: none !important;
  }
}
</style>
