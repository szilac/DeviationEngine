import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import {
  CAPABILITIES_CHANGED, CONNECTION_REQUIRED, getCapabilities, recheckNotebookLM,
} from '../services/api';
import type { Capabilities, ConnectionProvider as Provider } from '../types';
import { ConnectionContext } from '../hooks/useConnection';
import ConnectDialog from './ConnectDialog';

export default function ConnectionProvider({ children }: { children: ReactNode }) {
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const status = capabilities?.generation ?? null;
  const [requestedProvider, setRequestedProvider] = useState<Provider | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const statusRequest = useRef(0);
  const checking = useRef(false);
  const notebookLMRequest = useRef<Promise<string | null> | null>(null);

  const refreshCapabilities = useCallback(async () => {
    const request = ++statusRequest.current;
    const response = await getCapabilities();
    if (request === statusRequest.current) {
      setCapabilities(response.data ?? null);
      setStatusError(response.error?.message ?? null);
    }
    return response;
  }, []);

  const refreshStatus = useCallback(async () =>
    (await refreshCapabilities()).data?.generation, [refreshCapabilities]);


  const refreshNotebookLM = useCallback(() => {
    if (!notebookLMRequest.current) {
      notebookLMRequest.current = recheckNotebookLM().then(async (response) => {
        if (response.error) return response.error.message;
        const refreshed = await refreshCapabilities();
        return refreshed.error?.message ?? null;
      }).finally(() => { notebookLMRequest.current = null; });
    }
    return notebookLMRequest.current;
  }, [refreshCapabilities]);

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
    window.addEventListener(CAPABILITIES_CHANGED, updateStatus);
    updateStatus();
    return () => window.removeEventListener(CAPABILITIES_CHANGED, updateStatus);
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
    <ConnectionContext.Provider value={{
      capabilities, capabilitiesError: statusError, recheckNotebookLM: refreshNotebookLM,
      status, openConnect, requireConnection,
    }}>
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
