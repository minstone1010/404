import { NavLink, useLocation } from 'react-router-dom';
import korailLogo from '../assets/korail-logo.png';
import { useStore } from '../store';
import { fmt } from './ui';

/** v3/Sidebar (Figma 82:93 · 82:107 · 82:121) */
export function Sidebar() {
  const { intake, departments } = useStore();
  const unsent = departments.filter((g) => g.readyCount > 0).length;
  const remaining = intake.registeredCount - intake.approvedCount;
  const { pathname } = useLocation();

  const item = ({ isActive }: { isActive: boolean }) =>
    `sidebar__item ${isActive ? 'is-active' : ''}`;

  return (
    <nav className="sidebar" aria-label="주 메뉴">
      <div className="sidebar__brand">
        <img className="sidebar__logo" src={korailLogo} alt="KORAIL" width={378} height={91} />
        <span className="sidebar__product">VOC 업무 자동화 시스템</span>
      </div>
      <NavLink
        to="/"
        end
        className={({ isActive }) =>
          item({ isActive: isActive || pathname.startsWith('/analysis') })
        }
      >
        새 민원 분석
      </NavLink>
      <NavLink to="/review" className={item}>
        검토함
        {remaining > 0 && <span className="sidebar__count">{fmt(remaining)}</span>}
      </NavLink>
      <NavLink to="/delivery" className={item}>
        부서별 엑셀 및 전송
        {unsent > 0 && <span className="sidebar__count sidebar__count--info">{unsent}곳</span>}
      </NavLink>
      <NavLink to="/stats" className={item}>
        통계·보고서
      </NavLink>
      <NavLink to="/history" className={item}>
        처리 이력
      </NavLink>
    </nav>
  );
}
