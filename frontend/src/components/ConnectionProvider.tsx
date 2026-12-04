import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import {
  CONNECTIONS_CHANGED, CONNECTION_REQUIRED, getConnectionStatus,
} from '../services/api';
import type { ConnectionProvider as Provider, ConnectionStatus } from '../types';
import { ConnectionContext } from '../hooks/useConnection';
import ConnectDialog from './ConnectDialog';

export default function ConnectionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<ConnectionStatus | null>(null);
  const [requestedProvider, setRequestedProvider] = useState<Provider | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const statusRequest = useRef(0);
  const checking = useRef(false);

  const refreshStatus = useCallback(async () => {
    const request = ++statusRequest.current;
    const response = await getConnectionStatus();
    if (request === statusRequest.current) {
      setStatus(response.data ?? null);
      setStatusError(response.error?.message ?? null);
    }
    return response.data;
  }, []);

  const openConnect = (provider?: Provider) => {
    setRequestedProvider(provider ?? status?.global.provider ?? 'google');
    void refreshStatus();
  };

  const requireConnection = async (provider?: 'deepl' | 'google') => {
    if (checking.current) return false;
    checking.current = true;
    try {
      const current = await refreshStatus();
      if (provider ? current?.providers[provider].state === 'connected' : current?.ready) return true;
      setRequestedProvider(provider ?? current?.global.provider ?? 'google');
      return false;
    } finally {
      checking.current = false;
    }
  };

  useEffect(() => {
    const updateStatus = () => { void refreshStatus(); };
    window.addEventListener(CONNECTIONS_CHANGED, updateStatus);
    updateStatus();
    return () => window.removeEventListener(CONNECTIONS_CHANGED, updateStatus);
  }, [refreshStatus]);

  useEffect(() => {
    const onRequired = (event: Event) => {
      const provider: Provider | undefined = (event as CustomEvent<Provider | undefined>).detail;
      setRequestedProvider(provider ?? status?.global.provider ?? 'google');
      void refreshStatus();
    };
    window.addEventListener(CONNECTION_REQUIRED, onRequired);
    return () => window.removeEventListener(CONNECTION_REQUIRED, onRequired);
  }, [refreshStatus, status?.global.provider]);

  return (
    <ConnectionContext.Provider value={{ status, openConnect, requireConnection }}>
      {children}
      {requestedProvider && (
        <ConnectDialog
          key={requestedProvider}
          initialProvider={requestedProvider}
          status={status}
          statusError={statusError}
          onStatusChange={refreshStatus}
          onClose={() => setRequestedProvider(null)}
        />
      )}
    </ConnectionContext.Provider>
  );
}
