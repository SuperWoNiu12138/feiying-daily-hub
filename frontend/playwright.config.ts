import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e', timeout: 30000, workers: 1,
  use: { baseURL: process.env.GAME_HUB_E2E_URL || 'http://127.0.0.1:17408'  /* scripts/e2e-server.py; 17321 is the real client */, channel: 'msedge', headless: true, screenshot: 'only-on-failure' },
  outputDir: '../.tmp/browser-results',
})
