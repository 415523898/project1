import { cpSync, existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath, URL } from 'node:url';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import { frontendConfig } from './src/config.ts';
const frontend = fileURLToPath(new URL('.', import.meta.url));
const localRoot = resolve(frontend, '../.local');
const cacheDir = resolve(localRoot, 'cache/vite');
const localPublic = resolve(localRoot, 'public');
const publicDir = existsSync(localPublic) ? localPublic : resolve(frontend, 'public');
if (publicDir === localPublic)
    cpSync(resolve(frontend, 'public'), publicDir, { recursive: true });
const backendPort = process.env.FOREST_PORT || frontendConfig.server.backendPort;
const BACKEND = process.env.FOREST_BACKEND_URL || `http://127.0.0.1:${backendPort}`;
const CERT_FILE = process.env.FOREST_HTTPS_CERT || resolve(localRoot, 'certs/dev-cert.pem');
const KEY_FILE = process.env.FOREST_HTTPS_KEY || resolve(localRoot, 'certs/dev-key.pem');
function tls() {
    if (process.env.FOREST_HTTPS === '0')
        return undefined;
    if (!existsSync(CERT_FILE) || !existsSync(KEY_FILE))
        return undefined;
    return { cert: readFileSync(CERT_FILE), key: readFileSync(KEY_FILE) };
}
const https = tls();
export default defineConfig({
    cacheDir,
    publicDir,
    plugins: [vue(), tailwindcss()],
    resolve: {
        alias: {
            '@': fileURLToPath(new URL('./src', import.meta.url)),
        },
    },
    server: {
        host: frontendConfig.server.host,
        port: frontendConfig.server.port,
        strictPort: true,
        https,
        fs: {
            allow: [frontend, cacheDir, resolve(frontend, '../backend/agent/assets/model-providers.json')],
        },
        proxy: {
            '/api': {
                target: BACKEND,
                changeOrigin: true,
                secure: false,
            },
        },
    },
    preview: {
        host: frontendConfig.server.host,
        port: frontendConfig.server.port,
        https,
    },
    build: {
        outDir: resolve(localRoot, 'dist'),
        emptyOutDir: true,
    },
});
