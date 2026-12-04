import { NavLink } from 'react-router-dom';
import { useConnection } from '../../hooks/useConnection';
import { useGenerationJobs } from '../../hooks/useGenerationJobs';

const NAV_LINKS = [
  { to: '/console',  label: 'Console'  },
  { to: '/library',  label: 'Library'  },
  { to: '/jobs',     label: 'Jobs'     },
  { to: '/atlas',    label: 'Atlas'    },
  { to: '/settings', label: 'Settings' },
] as const;

export default function PageHeader() {
  const { status, openConnect } = useConnection();
  const { jobs: runningJobs } = useGenerationJobs('running');
  const connectionLabel = status?.ready
    ? `${status.global.provider} · ${status.global.model}`
    : 'Not connected';
  return (
    <header
      className="sticky top-0 z-10 bg-vellum border-b border-border"
      style={{ borderTop: '2px solid #7A5C10' }}
    >
      {/* Skip to main content — visible on focus for keyboard users */}
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:bg-vellum focus:text-gold focus:border focus:border-gold focus:px-3 focus:py-1 focus:font-mono focus:text-xs focus:tracking-widest focus:uppercase"
      >
        Skip to main content
      </a>
      <div className="flex flex-wrap items-center justify-between gap-x-3 min-h-14 px-3 py-2 sm:px-6">

        {/* Logo */}
        <NavLink
          to="/"
          className="flex items-center gap-2.5 hover:opacity-85 transition-opacity duration-150"
        >
          <img
            src="/DeviationEngine_logo.png"
            alt="Deviation Engine"
            className="h-8 w-8 object-cover rounded-full"
          />
          <span className="font-display text-gold text-3xl leading-none">
            Deviation Engine
          </span>
        </NavLink>

        {/* Nav */}
        <nav className="flex items-center gap-1">
          {/* Separator after logo */}
          <span className="text-faint font-mono text-sm mr-3">|</span>

          {NAV_LINKS.map(({ to, label }) => (
            <NavLink
              key={to}
              to={to}
              aria-label={to === '/jobs' && runningJobs ? `Jobs, ${runningJobs.length} running` : undefined}
              className={({ isActive }) => [
                'px-3 py-1 font-mono text-xs tracking-widest uppercase transition-colors duration-150',
                isActive
                  ? 'text-gold border-b border-gold'
                  : 'text-dim hover:text-ink',
              ].join(' ')}
            >
              {label}
              {to === '/jobs' && runningJobs && <span className="whitespace-nowrap"> ({runningJobs.length} running)</span>}
            </NavLink>
          ))}

          {/* Quantum state tag */}
          <NavLink
            to="/about"
            aria-label="About"
            className={({ isActive }) => [
              'ml-4 font-mono text-xs transition-colors duration-150',
              isActive ? 'text-gold border-b border-gold' : 'text-dim hover:text-ink',
            ].join(' ')}
          >
            <span aria-hidden="true">|ψ⟩ About</span>
          </NavLink>
        </nav>
        <button
          type="button"
          className="min-w-0 max-w-full truncate border border-border px-2 py-1 font-mono text-xs text-gold hover:border-gold cursor-pointer"
          aria-haspopup="dialog"
          title={connectionLabel}
          onClick={() => openConnect()}
        >
          {connectionLabel}
        </button>
      </div>
    </header>
  );
}
