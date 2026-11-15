import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { viteSingleFile } from 'vite-plugin-singlefile';

// `npm run build:single` → dist-single/index.html 한 파일 (미리보기 공유용)
export default defineConfig(({ mode }) => ({
  base: './',
  plugins: [react(), ...(mode === 'single' ? [viteSingleFile()] : [])],
  build: mode === 'single' ? { outDir: 'dist-single' } : undefined,
  // 개발 중에는 /api 요청을 검토 서버로 넘겨요 (python -m backend.review.dev_app 또는 python -m backend)
  server: {
    proxy: { '/api': process.env.VOC_API ?? 'http://127.0.0.1:8001' },
  },
}));
