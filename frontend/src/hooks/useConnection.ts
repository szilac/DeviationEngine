import { createContext, useContext } from 'react';
import type { ConnectionProvider, ConnectionStatus } from '../types';

interface ConnectionControls {
  status: ConnectionStatus | null;
  openConnect: (provider?: ConnectionProvider) => void;
  requireConnection: (provider?: 'deepl' | 'google') => Promise<boolean>;
}

export const ConnectionContext = createContext<ConnectionControls | null>(null);

export function useConnection() {
  const controls = useContext(ConnectionContext);
  if (!controls) throw new Error('Connection controls must be used within ConnectionProvider.');
  return controls;
}
