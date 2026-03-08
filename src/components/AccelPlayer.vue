<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'

const videoRef = ref<HTMLVideoElement | null>(null)
const containerRef = ref<HTMLDivElement | null>(null)

const videoSrc = '/videos/mikawawan_skyline.mov'

// ── Telemetry data ──
interface GpsPoint { timestamp: string; latitude: number; longitude: number; t: number }
interface AccelPoint { timestamp: string; x: number; y: number; z: number; t: number }
interface CorrectedAccel { t: number; latG: number; longG: number; vertG: number; mag: number }

let gpsData: GpsPoint[] = []
let accelData: AccelPoint[] = []
let correctedAccel: CorrectedAccel[] = []
let dataStartTime = 0 // ms since epoch of first data point
const G_CONST = 9.81

// Display refs for telemetry
const gpsSpeed = ref(0)       // km/h calculated from GPS
const latG = ref(0)   // lateral G (corrected)
const longG = ref(0)  // longitudinal G (corrected)
const totalG = ref(0) // total G magnitude
const latitude = ref(0)
const longitude = ref(0)

// Mini-map: SVG polyline of full route + current position
const mapTrailPoints = ref('')  // SVG polyline points string
const mapCurrentX = ref(0)
const mapCurrentY = ref(0)
const MAP_SIZE = 260

let mapMinLat = 0, mapMaxLat = 0, mapMinLon = 0, mapMaxLon = 0

// Moving average window size (number of samples, ~50ms each → 500ms window)
const MA_WINDOW = 40

// Moving average on raw accel data
function applyMA(data: AccelPoint[], win: number): AccelPoint[] {
  const half = Math.floor(win / 2)
  return data.map((d, i) => {
    const lo = Math.max(0, i - half)
    const hi = Math.min(data.length - 1, i + half)
    const n = hi - lo + 1
    let sx = 0, sy = 0, sz = 0
    for (let j = lo; j <= hi; j++) { sx += data[j].x; sy += data[j].y; sz += data[j].z }
    return { ...d, x: sx / n, y: sy / n, z: sz / n }
  })
}

// Gravity removal + horizontal plane projection (from reference visualizer)
function removeGravityAndProject(data: AccelPoint[]): CorrectedAccel[] {
  // Estimate gravity from static samples (first & last 2 seconds, ~20fps)
  const staticN = 40
  const staticSamples = [
    ...data.slice(0, Math.min(staticN, data.length)),
    ...data.slice(Math.max(0, data.length - staticN))
  ]
  let gx = 0, gy = 0, gz = 0
  for (const d of staticSamples) { gx += d.x; gy += d.y; gz += d.z }
  gx /= staticSamples.length
  gy /= staticSamples.length
  gz /= staticSamples.length

  // Pitch & roll from gravity vector
  const pitch = Math.atan2(-gy, Math.sqrt(gx * gx + gz * gz))
  const roll = Math.atan2(gx, gz)
  const cp = Math.cos(pitch), sp = Math.sin(pitch)
  const cr = Math.cos(roll), sr = Math.sin(roll)

  return data.map(d => {
    // Remove gravity bias
    const ax = d.x - gx, ay = d.y - gy, az = d.z - gz
    // Project onto horizontal plane (pitch/roll correction)
    const latG = ax * cr - az * sr
    const longG = ax * sr * sp + ay * cp + az * cr * sp
    const vertG = -ax * sr * cp + ay * sp + az * cr * cp
    return { t: d.t, latG, longG, vertG, mag: Math.sqrt(latG * latG + longG * longG) }
  })
}

async function loadTelemetry() {
  const res = await fetch('/data/gps_kasokudo.json')
  const data = await res.json()

  const parseTime = (ts: string) => new Date(ts).getTime()

  gpsData = data.gps.map((p: any) => ({ ...p, t: parseTime(p.timestamp) }))
  accelData = data.accelerometer.map((p: any) => ({ ...p, t: parseTime(p.timestamp) }))

  // Apply moving average then gravity removal + projection
  const smoothed = applyMA(accelData, MA_WINDOW)
  correctedAccel = removeGravityAndProject(smoothed)

  dataStartTime = Math.min(gpsData[0].t, accelData[0].t)

  buildMapTrail()
}

function gpsToMapXY(lat: number, lon: number): { x: number; y: number } {
  const pad = 10
  const usable = MAP_SIZE - pad * 2
  const x = pad + ((lon - mapMinLon) / (mapMaxLon - mapMinLon || 1)) * usable
  const y = pad + ((mapMaxLat - lat) / (mapMaxLat - mapMinLat || 1)) * usable  // flip Y
  return { x, y }
}

function buildMapTrail() {
  if (gpsData.length === 0) return
  // Compute bounds with padding
  mapMinLat = Infinity; mapMaxLat = -Infinity
  mapMinLon = Infinity; mapMaxLon = -Infinity
  for (const p of gpsData) {
    if (p.latitude < mapMinLat) mapMinLat = p.latitude
    if (p.latitude > mapMaxLat) mapMaxLat = p.latitude
    if (p.longitude < mapMinLon) mapMinLon = p.longitude
    if (p.longitude > mapMaxLon) mapMaxLon = p.longitude
  }
  // Add 5% padding
  const latPad = (mapMaxLat - mapMinLat) * 0.05
  const lonPad = (mapMaxLon - mapMinLon) * 0.05
  mapMinLat -= latPad; mapMaxLat += latPad
  mapMinLon -= lonPad; mapMaxLon += lonPad

  // Build polyline points string
  const pts = gpsData.map(p => {
    const { x, y } = gpsToMapXY(p.latitude, p.longitude)
    return `${x},${y}`
  })
  mapTrailPoints.value = pts.join(' ')
}

// Binary search for nearest index
function findNearestIdx<T extends { t: number }>(arr: T[], targetT: number): number {
  if (arr.length === 0) return -1
  let lo = 0, hi = arr.length - 1
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (arr[mid].t < targetT) lo = mid + 1
    else hi = mid
  }
  if (lo > 0 && Math.abs(arr[lo - 1].t - targetT) < Math.abs(arr[lo].t - targetT)) {
    return lo - 1
  }
  return lo
}

// Haversine distance in meters
function haversine(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371000
  const toRad = (d: number) => d * Math.PI / 180
  const dLat = toRad(lat2 - lat1)
  const dLon = toRad(lon2 - lon1)
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

// Check if dataT is within range of the data array (with 2s tolerance)
function isInRange<T extends { t: number }>(arr: T[], dataT: number): boolean {
  if (arr.length === 0) return false
  const tolerance = 2000 // 2 seconds
  return dataT >= arr[0].t - tolerance && dataT <= arr[arr.length - 1].t + tolerance
}

const gpsActive = ref(false)

// Video tilt/shift based on G-force
const videoTilt = ref('')
const SHIFT_PX = 180       // 1Gあたりの平行移動px
const ROLL_DEG = 35         // 1Gあたりのロール角度
const PITCH_DEG = 20        // 1Gあたりのピッチ角度
const BASE_SCALE = 1.25     // 黒縁防止の拡大率

function updateVideoTilt() {
  if (!gpsActive.value) {
    videoTilt.value = ''
    return
  }
  // 横G: 右コーナー→画面が右にずれ、右にロール
  const tx = latG.value * SHIFT_PX
  // 縦G: ブレーキ→画面が下にずれる（ノーズダイブ感）
  const ty = -(longG.value * SHIFT_PX * 0.6)
  const roll = -(latG.value * ROLL_DEG)
  const pitch = longG.value * PITCH_DEG

  videoTilt.value = `translate(${tx.toFixed(1)}px, ${ty.toFixed(1)}px) rotateZ(${roll.toFixed(1)}deg) rotateX(${pitch.toFixed(1)}deg) scale(${BASE_SCALE})`
}

function resetTelemetry() {
  gpsSpeed.value = 0
  latG.value = 0
  longG.value = 0
  totalG.value = 0
  latitude.value = 0
  longitude.value = 0
  gpsActive.value = false
  updateVideoTilt()
}

function updateTelemetry(videoTime: number) {
  if (gpsData.length === 0) return

  // offsetSec = GPSデータ先頭から何秒目が動画の0:00に対応するか
  const offsetSec = parseMMSS(gpsOffsetInput.value)
  const dataT = dataStartTime + (offsetSec + videoTime) * 1000

  // GPS → speed + position
  if (!isInRange(gpsData, dataT)) {
    resetTelemetry()
    return
  }

  gpsActive.value = true
  const gpsIdx = findNearestIdx(gpsData, dataT)
  if (gpsIdx >= 0) {
    const gp = gpsData[gpsIdx]
    latitude.value = gp.latitude
    longitude.value = gp.longitude

    // Update mini-map position
    const { x, y } = gpsToMapXY(gp.latitude, gp.longitude)
    mapCurrentX.value = x
    mapCurrentY.value = y

    if (gpsIdx < gpsData.length - 1) {
      const next = gpsData[gpsIdx + 1]
      const dist = haversine(gp.latitude, gp.longitude, next.latitude, next.longitude)
      const dtSec = (next.t - gp.t) / 1000
      gpsSpeed.value = dtSec > 0 ? (dist / dtSec) * 3.6 : 0
    }
  }

  // Corrected accelerometer (gravity removed, projected, -1/G scaled)
  if (isInRange(correctedAccel, dataT)) {
    const accelIdx = findNearestIdx(correctedAccel, dataT)
    if (accelIdx >= 0) {
      const ad = correctedAccel[accelIdx]
      latG.value = -ad.latG / G_CONST    // lateral G (right = positive)
      longG.value = -ad.longG / G_CONST  // longitudinal G (accel = positive)
      totalG.value = ad.mag / G_CONST
    }
  }

  updateVideoTilt()
}

// ── Accel (playback speed) state ──
let accel = 0
let rightHeld = false
let rightStartY = 0
const MOUSE_SENSITIVITY = 0.4
const DECREASE_RATE = 120

const accelPercent = ref(0)
const speedText = ref('1.00x')
const isPlaying = ref(false)
const progressPercent = ref(0)
const currentTimeText = ref('0:00')
const durationText = ref('0:00')

// GPS time offset: video time at which GPS data starts (MM:SS format)
const gpsOffsetInput = ref('03:57')

function parseMMSS(str: string): number {
  const parts = str.split(':')
  if (parts.length === 2) {
    const m = parseInt(parts[0], 10) || 0
    const s = parseInt(parts[1], 10) || 0
    return m * 60 + s
  }
  return 0
}

let lastTime = 0
let animFrame: number | null = null

function formatTime(s: number): string {
  const m = Math.floor(s / 60)
  const sec = Math.floor(s % 60)
  return `${m}:${sec.toString().padStart(2, '0')}`
}

function update(now: number) {
  const dt = (now - lastTime) / 1000
  lastTime = now

  if (!rightHeld) {
    accel = Math.max(0, accel - DECREASE_RATE * dt)
  }

  const speed = 1.0 + (accel / 100) * 3.0
  const clampedSpeed = Math.max(1.0, Math.min(4, speed))

  if (videoRef.value) {
    videoRef.value.playbackRate = clampedSpeed
  }

  accelPercent.value = Math.round(accel)
  speedText.value = clampedSpeed.toFixed(2) + 'x'

  if (videoRef.value) {
    const v = videoRef.value
    const dur = v.duration || 0
    progressPercent.value = dur > 0 ? (v.currentTime / dur) * 100 : 0
    currentTimeText.value = formatTime(v.currentTime)
    durationText.value = formatTime(dur)
    updateTelemetry(v.currentTime)
  }

  animFrame = requestAnimationFrame(update)
}

// ── Mouse handlers ──
function onMouseDown(e: MouseEvent) {
  if (e.button === 2) {
    rightHeld = true
    rightStartY = e.clientY
    if (videoRef.value?.paused) videoRef.value.play()
  }
}

function onMouseMove(e: MouseEvent) {
  if (rightHeld) {
    const dy = rightStartY - e.clientY
    accel = Math.max(0, Math.min(100, dy * MOUSE_SENSITIVITY))
  }
}

function onMouseUp(e: MouseEvent) {
  if (e.button === 2) rightHeld = false
}

function onContextMenu(e: Event) {
  e.preventDefault()
}

function onWheel(e: WheelEvent) {
  e.preventDefault()
  if (!rightHeld) return
  const delta = e.deltaY < 0 ? 10 : -10
  accel = Math.max(0, Math.min(100, accel + delta))
}

function togglePlay() {
  if (!videoRef.value) return
  if (videoRef.value.paused) videoRef.value.play()
  else videoRef.value.pause()
}

function onSliderInput(e: Event) {
  if (!videoRef.value) return
  const val = Number((e.target as HTMLInputElement).value)
  const dur = videoRef.value.duration
  if (!dur || isNaN(dur)) return
  videoRef.value.currentTime = (val / 1000) * dur
}

// G-meter: clamp value to canvas range
function gMeterOffset(val: number, maxG: number, radius: number): number {
  const clamped = Math.max(-maxG, Math.min(maxG, val))
  return (clamped / maxG) * radius
}

onMounted(async () => {
  lastTime = performance.now()
  animFrame = requestAnimationFrame(update)

  document.addEventListener('mousemove', onMouseMove)
  document.addEventListener('mouseup', onMouseUp)
  document.addEventListener('contextmenu', onContextMenu)

  if (videoRef.value) {
    videoRef.value.addEventListener('play', () => (isPlaying.value = true))
    videoRef.value.addEventListener('pause', () => (isPlaying.value = false))
  }

  await loadTelemetry()
})

onUnmounted(() => {
  if (animFrame) cancelAnimationFrame(animFrame)
  document.removeEventListener('mousemove', onMouseMove)
  document.removeEventListener('mouseup', onMouseUp)
  document.removeEventListener('contextmenu', onContextMenu)
})
</script>

<template>
  <div
    ref="containerRef"
    class="player-container"
    @mousedown="onMouseDown"
    @wheel.prevent="onWheel"
  >
    <video
      ref="videoRef"
      :src="videoSrc"
      @click="togglePlay"
      preload="auto"
      :style="videoTilt ? { transform: videoTilt } : {}"
    />

    <!-- ── Left panel: Map → G-meter → Speed ── -->
    <div class="left-panel" :class="{ inactive: !gpsActive }">
      <!-- Mini-map -->
      <div class="mini-map">
        <svg :viewBox="`0 0 ${MAP_SIZE} ${MAP_SIZE}`" class="mini-map-svg">
          <rect x="0" y="0" :width="MAP_SIZE" :height="MAP_SIZE" fill="rgba(0,0,0,0.6)" rx="4" />
          <polyline :points="mapTrailPoints" fill="none" stroke="rgba(255,255,255,0.25)" stroke-width="1.5" stroke-linejoin="round" />
          <circle :cx="mapCurrentX" :cy="mapCurrentY" r="3" fill="rgba(0,220,100,0.9)" stroke="#fff" stroke-width="1" />
        </svg>
      </div>

      <!-- G-meter -->
      <div class="g-meter">
        <svg viewBox="0 0 120 120" class="g-meter-svg">
          <circle cx="60" cy="60" r="55" fill="rgba(0,0,0,0.5)" stroke="rgba(255,255,255,0.2)" stroke-width="1" />
          <circle cx="60" cy="60" r="27" fill="none" stroke="rgba(255,255,255,0.1)" stroke-width="0.5" />
          <line x1="60" y1="5" x2="60" y2="115" stroke="rgba(255,255,255,0.1)" stroke-width="0.5" />
          <line x1="5" y1="60" x2="115" y2="60" stroke="rgba(255,255,255,0.1)" stroke-width="0.5" />
          <text x="60" y="14" text-anchor="middle" fill="rgba(255,255,255,0.4)" font-size="7">BRAKE</text>
          <text x="60" y="112" text-anchor="middle" fill="rgba(255,255,255,0.4)" font-size="7">ACCEL</text>
          <text x="8" y="63" text-anchor="middle" fill="rgba(255,255,255,0.4)" font-size="7">L</text>
          <text x="112" y="63" text-anchor="middle" fill="rgba(255,255,255,0.4)" font-size="7">R</text>
          <circle
            :cx="60 + gMeterOffset(latG, 1.5, 50)"
            :cy="60 - gMeterOffset(longG, 1.5, 50)"
            r="5"
            :fill="totalG > 0.8 ? '#ff4040' : totalG > 0.5 ? '#ffaa00' : 'rgba(0, 220, 100, 0.9)'"
            stroke="#fff"
            stroke-width="1"
          />
        </svg>
        <div class="g-values">
          LAT:{{ latG.toFixed(2) }}G LONG:{{ longG.toFixed(2) }}G
        </div>
      </div>

      <!-- Speed + coords -->
      <div class="telemetry">
        <div class="tele-speed">
          <span class="tele-speed-val">{{ Math.round(gpsSpeed) }}</span>
          <span class="tele-speed-unit">km/h</span>
        </div>
        <div class="tele-coords">
          {{ latitude.toFixed(5) }}, {{ longitude.toFixed(5) }}
        </div>
      </div>
    </div>

    <!-- ── Playback speed + Pedal (bottom-right) ── -->
    <div class="speed-display">{{ speedText }}</div>
    <div class="overlay">
      <div class="pedal">
        <div class="pedal-fill" :style="{ height: accelPercent + '%' }"></div>
        <span class="pedal-pct">{{ accelPercent }}%</span>
        <span class="pedal-label">RClick</span>
      </div>
    </div>

    <!-- ── GPS offset input ── -->
    <div class="gps-offset">
      <label class="gps-offset-label">GPS起点</label>
      <input
        v-model="gpsOffsetInput"
        type="text"
        class="gps-offset-input"
        placeholder="MM:SS"
        @click.stop
        @mousedown.stop
      />
      <span class="gps-status" :class="{ active: gpsActive }">{{ gpsActive ? '● SYNC' : '○ ---' }}</span>
    </div>

    <!-- ── Bottom controls ── -->
    <div class="controls-bar" @mousedown.stop @click.stop>
      <button class="play-btn" @click="togglePlay">
        {{ isPlaying ? '⏸' : '▶' }}
      </button>
      <span class="time">{{ currentTimeText }} / {{ durationText }}</span>
      <input
        type="range"
        class="seek-slider"
        min="0"
        max="1000"
        :value="Math.round(progressPercent * 10)"
        @input="onSliderInput"
        @mousedown.stop
      />
    </div>
  </div>
</template>

<style scoped>
.player-container {
  position: relative;
  width: 100vw;
  height: 100vh;
  background: #000;
  user-select: none;
  cursor: crosshair;
}

video {
  position: relative;
  z-index: 1;
  width: 100%;
  height: 100%;
  object-fit: contain;
  transition: transform 0.15s ease-out;
  will-change: transform;
}

/* ── Left panel ── */
.left-panel {
  position: absolute;
  bottom: 50px;
  left: 16px;
  pointer-events: none;
  z-index: 10;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.left-panel.inactive {
  opacity: 0.3;
}

.telemetry {}

.tele-speed {
  display: flex;
  align-items: baseline;
  gap: 4px;
}

.tele-speed-val {
  font-family: 'Courier New', monospace;
  font-size: 48px;
  font-weight: bold;
  color: #fff;
  text-shadow: 0 0 12px rgba(0,0,0,0.9);
  line-height: 1;
}

.tele-speed-unit {
  font-family: 'Courier New', monospace;
  font-size: 16px;
  color: rgba(255,255,255,0.7);
  text-shadow: 0 0 8px rgba(0,0,0,0.9);
}

.tele-coords {
  font-family: 'Courier New', monospace;
  font-size: 11px;
  color: rgba(255,255,255,0.5);
  text-shadow: 0 0 4px rgba(0,0,0,0.8);
  margin-top: 2px;
}

/* ── Mini-map ── */
.mini-map-svg {
  width: 25vw;
  height: 25vw;
  border-radius: 4px;
  border: 1px solid rgba(255,255,255,0.15);
}

/* ── G-meter ── */
.g-meter {
  display: flex;
  flex-direction: column;
  align-items: center;
}

.g-meter-svg {
  width: 120px;
  height: 120px;
}

.g-values {
  font-family: 'Courier New', monospace;
  font-size: 10px;
  color: rgba(255,255,255,0.5);
  text-shadow: 0 0 4px rgba(0,0,0,0.8);
  margin-top: 2px;
}

/* ── Playback speed display ── */
.speed-display {
  position: absolute;
  bottom: 60px;
  right: 75px;
  color: #fff;
  font-family: 'Courier New', monospace;
  font-size: 28px;
  font-weight: bold;
  text-shadow: 0 0 8px rgba(0,0,0,0.8);
  pointer-events: none;
  z-index: 10;
}

/* ── Pedal ── */
.overlay {
  position: absolute;
  bottom: 60px;
  right: 20px;
  display: flex;
  align-items: flex-end;
  gap: 12px;
  pointer-events: none;
  z-index: 10;
}

.pedal {
  width: 40px;
  height: 140px;
  border: 2px solid rgba(255,255,255,0.5);
  border-radius: 6px;
  position: relative;
  overflow: hidden;
  background: rgba(0,0,0,0.4);
  backdrop-filter: blur(4px);
}

.pedal-fill {
  position: absolute;
  bottom: 0;
  left: 0;
  width: 100%;
  background: rgba(0, 200, 80, 0.8);
}

.pedal-label {
  position: absolute;
  bottom: -22px;
  left: 50%;
  transform: translateX(-50%);
  color: #fff;
  font-family: 'Courier New', monospace;
  font-size: 11px;
  white-space: nowrap;
  text-shadow: 0 0 4px rgba(0,0,0,0.8);
}

.pedal-pct {
  position: absolute;
  top: -20px;
  left: 50%;
  transform: translateX(-50%);
  color: #fff;
  font-family: 'Courier New', monospace;
  font-size: 12px;
  text-shadow: 0 0 4px rgba(0,0,0,0.8);
}

/* ── GPS offset input ── */
.gps-offset {
  position: absolute;
  top: 12px;
  right: 16px;
  display: flex;
  align-items: center;
  gap: 6px;
  z-index: 20;
  pointer-events: auto;
}

.gps-offset-label {
  font-family: 'Courier New', monospace;
  font-size: 12px;
  color: rgba(255,255,255,0.7);
  text-shadow: 0 0 4px rgba(0,0,0,0.8);
}

.gps-offset-input {
  width: 60px;
  padding: 4px 6px;
  font-family: 'Courier New', monospace;
  font-size: 13px;
  color: #fff;
  background: rgba(0,0,0,0.6);
  border: 1px solid rgba(255,255,255,0.3);
  border-radius: 4px;
  text-align: center;
  backdrop-filter: blur(4px);
}

.gps-offset-input:focus {
  outline: none;
  border-color: rgba(0,200,80,0.8);
}

.gps-status {
  font-family: 'Courier New', monospace;
  font-size: 11px;
  color: rgba(255,255,255,0.4);
  text-shadow: 0 0 4px rgba(0,0,0,0.8);
}

.gps-status.active {
  color: rgba(0,220,100,0.9);
}

/* ── Bottom controls ── */
.controls-bar {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  background: linear-gradient(transparent, rgba(0,0,0,0.7));
  padding: 16px 16px 10px;
  display: flex;
  align-items: center;
  gap: 10px;
  z-index: 10;
}

.play-btn {
  background: none;
  border: none;
  color: #fff;
  font-size: 18px;
  cursor: pointer;
  padding: 4px 8px;
}

.time {
  font-size: 12px;
  color: #fff;
  opacity: 0.7;
  font-family: 'Courier New', monospace;
  white-space: nowrap;
}

.seek-slider {
  flex: 1;
  height: 6px;
  -webkit-appearance: none;
  appearance: none;
  background: rgba(255,255,255,0.2);
  border-radius: 3px;
  cursor: pointer;
  outline: none;
}

.seek-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: rgba(0, 200, 80, 0.9);
  border: 2px solid #fff;
  cursor: pointer;
}

.seek-slider::-moz-range-thumb {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: rgba(0, 200, 80, 0.9);
  border: 2px solid #fff;
  cursor: pointer;
}
</style>
