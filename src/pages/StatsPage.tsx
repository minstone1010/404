// [AI] Codex(OpenAI), 2026-11-30. 민원 분석 페이지(시안 06) 구현. 기록부 14주차 #5
import { PageHeader } from '../components/ui';
import { InsightPage } from './InsightPage';

export function StatsPage() {
  return (
    <main className="page">
      <PageHeader title="통계·보고서" desc="월별 민원 추이와 해마다 반복되는 시기를 확인합니다." />
      <InsightPage />
    </main>
  );
}
