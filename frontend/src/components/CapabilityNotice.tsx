import { Link } from 'react-router-dom';
import { useConnection } from '../hooks/useConnection';
import type { ConnectionProvider } from '../types';

interface CapabilityNoticeProps {
  reason: string;
  setup: { to: string } | { provider?: ConnectionProvider };
}

const setupClass = 'ml-1.5 text-gold underline underline-offset-2 hover:text-ink cursor-pointer';

export default function CapabilityNotice({ reason, setup }: CapabilityNoticeProps) {
  const { openConnect } = useConnection();
  return (
    <p className="font-caption text-xs text-warning" role="status">
      {reason}
      {'to' in setup ? (
        <Link className={setupClass} to={setup.to}>Set up</Link>
      ) : (
        <button className={setupClass} type="button" onClick={() => openConnect(setup.provider)}>Set up</button>
      )}
    </p>
  );
}
