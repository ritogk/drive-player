import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'path'
import fs from 'fs'

export default defineConfig({
  plugins: [
    vue(),
    {
      name: 'serve-local-files',
      configureServer(server) {
        const parentDir = path.resolve(__dirname)
        // Serve /videos/* and /data/* from parent directory
        for (const prefix of ['/videos', '/data']) {
          server.middlewares.use(prefix, (req, res, next) => {
            const filePath = path.join(parentDir, decodeURIComponent(req.url || ''))
            if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
              const ext = path.extname(filePath).toLowerCase()
              const mimeTypes: Record<string, string> = {
                '.mp4': 'video/mp4',
                '.mov': 'video/quicktime',
                '.webm': 'video/webm',
                '.avi': 'video/x-msvideo',
                '.mkv': 'video/x-matroska',
                '.json': 'application/json',
              }
              const stat = fs.statSync(filePath)
              const contentType = mimeTypes[ext] || 'application/octet-stream'
              const range = req.headers.range

              if (range) {
                const parts = range.replace(/bytes=/, '').split('-')
                const start = parseInt(parts[0], 10)
                const end = parts[1] ? parseInt(parts[1], 10) : stat.size - 1
                res.writeHead(206, {
                  'Content-Range': `bytes ${start}-${end}/${stat.size}`,
                  'Accept-Ranges': 'bytes',
                  'Content-Length': end - start + 1,
                  'Content-Type': contentType,
                })
                fs.createReadStream(filePath, { start, end }).pipe(res)
              } else {
                res.writeHead(200, {
                  'Content-Length': stat.size,
                  'Content-Type': contentType,
                  'Accept-Ranges': 'bytes',
                })
                fs.createReadStream(filePath).pipe(res)
              }
            } else {
              next()
            }
          })
        }
      },
    },
  ],
  server: {
    host: '0.0.0.0',
    port: 5173,
  },
})
