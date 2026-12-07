import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { viteSingleFile } from 'vite-plugin-singlefile';

// `npm run build:single` → dist-single/index.html 한 파일 (미리보기 공유용)
export default defineConfig(({ mode }) => ({
  base: './',
  server: { proxy: { '/api': process.env.VOC_API_TARGET ?? 'http://127.0.0.1:8000' } },
  plugins: [react(), ...(mode === 'single' ? [viteSingleFile()] : [])],
  build: mode === 'single' ? { outDir: 'dist-single' } : undefined,
}));
