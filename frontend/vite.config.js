import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

// THE SCREEN BUILD ID.
//
// The app version proves nothing about which SCREENS a browser is showing: an
// install can report 0.7.13 while the browser still runs a cached or half-
// replaced 0.7.13-or-older front end. So every build stamps itself, twice:
//   * into the code, as __UI_BUILD__, which the page sends with every API call
//     (X-ParaIQ-UI) and compares with what the server holds;
//   * into dist/build.json, which the server reads to know what it is handing
//     out, and which the installer's manifest covers.
// The id STARTS WITH the app version (the control plane relies on that to spot a
// front end built for a different release than the back end beside it).
function appVersion() {
  const src = fs.readFileSync(path.resolve(here, '../backend/app/version.py'), 'utf8')
  const m = src.match(/APP_VERSION\s*=\s*"([^"]+)"/)
  if (!m) throw new Error('could not read APP_VERSION from backend/app/version.py')
  return m[1]
}

function stamp() {
  if (process.env.PP_UI_STAMP) return process.env.PP_UI_STAMP
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  return `${String(d.getUTCFullYear()).slice(2)}${p(d.getUTCMonth() + 1)}${p(d.getUTCDate())}` +
    `${p(d.getUTCHours())}${p(d.getUTCMinutes())}`
}

function uiBuildPlugin(build, version) {
  return {
    name: 'paraiq-ui-build',
    generateBundle() {
      this.emitFile({
        type: 'asset',
        fileName: 'build.json',
        source: JSON.stringify({ ui_build: build, app_version: version,
                                 built_at: new Date().toISOString() }, null, 2),
      })
    },
  }
}

// https://vite.dev/config/
export default defineConfig(({ command }) => {
  const version = appVersion()
  const build = command === 'build' ? `${version}+${stamp()}` : `${version}+dev`
  return {
    plugins: [react(), uiBuildPlugin(build, version)],
    define: { __UI_BUILD__: JSON.stringify(build) },
    build: { target: ['chrome96', 'edge96', 'firefox98', 'safari15'] },
  }
})
