/**
 * 生成应用图标：build/icon.png（512x512）与 build/icon.ico（256x256）。
 *
 * 用纯 Node 实现（zlib + CRC），不引入图像处理依赖；图案与托盘图标一致（蓝底白心）。
 * 运行：node scripts/generate-icons.mjs
 */

import { deflateSync } from 'node:zlib'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const buildDir = join(here, '..', 'build')

function crc32(buffer) {
  let crc = 0xffffffff
  for (const byte of buffer) {
    crc ^= byte
    for (let bit = 0; bit < 8; bit += 1) {
      crc = crc & 1 ? (crc >>> 1) ^ 0xedb88320 : crc >>> 1
    }
  }
  return (crc ^ 0xffffffff) >>> 0
}

function chunk(type, data) {
  const length = Buffer.alloc(4)
  length.writeUInt32BE(data.length, 0)
  const typeBuffer = Buffer.from(type, 'ascii')
  const crcBuffer = Buffer.alloc(4)
  crcBuffer.writeUInt32BE(crc32(Buffer.concat([typeBuffer, data])), 0)
  return Buffer.concat([length, typeBuffer, data, crcBuffer])
}

function renderIcon(size) {
  const raw = Buffer.alloc((size * 4 + 1) * size)
  const radius = Math.round(size * 0.22)
  for (let y = 0; y < size; y += 1) {
    const rowStart = y * (size * 4 + 1)
    raw[rowStart] = 0
    for (let x = 0; x < size; x += 1) {
      const offset = rowStart + 1 + x * 4
      const inCorner =
        (x < radius && y < radius && Math.hypot(radius - x, radius - y) > radius) ||
        (x >= size - radius && y < radius && Math.hypot(x - (size - radius - 1), radius - y) > radius) ||
        (x < radius && y >= size - radius && Math.hypot(radius - x, y - (size - radius - 1)) > radius) ||
        (x >= size - radius &&
          y >= size - radius &&
          Math.hypot(x - (size - radius - 1), y - (size - radius - 1)) > radius)

      // 白色圆心
      const cx = size / 2
      const cy = size / 2
      const inner = Math.hypot(x - cx, y - cy) <= size * 0.2

      if (inCorner) {
        raw[offset] = 0
        raw[offset + 1] = 0
        raw[offset + 2] = 0
        raw[offset + 3] = 0
      } else if (inner) {
        raw[offset] = 255
        raw[offset + 1] = 255
        raw[offset + 2] = 255
        raw[offset + 3] = 255
      } else {
        raw[offset] = 37
        raw[offset + 1] = 99
        raw[offset + 2] = 235
        raw[offset + 3] = 255
      }
    }
  }

  const header = Buffer.alloc(13)
  header.writeUInt32BE(size, 0)
  header.writeUInt32BE(size, 4)
  header[8] = 8 // 位深
  header[9] = 6 // RGBA
  header[10] = 0
  header[11] = 0
  header[12] = 0

  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header),
    chunk('IDAT', deflateSync(raw)),
    chunk('IEND', Buffer.alloc(0)),
  ])
}

function buildIco(png, size) {
  const header = Buffer.alloc(6)
  header.writeUInt16LE(0, 0)
  header.writeUInt16LE(1, 2) // ICO
  header.writeUInt16LE(1, 4) // 1 张
  const entry = Buffer.alloc(16)
  entry[0] = size >= 256 ? 0 : size
  entry[1] = size >= 256 ? 0 : size
  entry[2] = 0
  entry[3] = 0
  entry.writeUInt16LE(1, 4)
  entry.writeUInt16LE(32, 6)
  entry.writeUInt32LE(png.length, 8)
  entry.writeUInt32LE(header.length + entry.length, 12)
  return Buffer.concat([header, entry, png])
}

mkdirSync(buildDir, { recursive: true })
const png512 = renderIcon(512)
writeFileSync(join(buildDir, 'icon.png'), png512)
const png256 = renderIcon(256)
writeFileSync(join(buildDir, 'icon.ico'), buildIco(png256, 256))
console.log('已生成 build/icon.png 与 build/icon.ico')
