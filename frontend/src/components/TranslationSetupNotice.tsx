import { useCapabilities } from '../hooks/useCapabilities';
import CapabilityNotice from './CapabilityNotice';

export default function TranslationSetupNotice({ method }: { method: 'deepl' | 'llm' }) {
  const { capabilities } = useCapabilities();
  const translation = capabilities?.translation;
  const reason = translation?.[method === 'deepl' ? 'deepl' : 'ai'].reason;

  if (!reason) return null;
  if (method === 'llm') return <CapabilityNotice reason={reason} setup={{}} />;
  if (translation?.deepl.state === 'connected') {
    return <CapabilityNotice reason={reason} setup={{ to: '/settings/advanced#translation' }} />;
  }
  return <CapabilityNotice reason={reason} setup={{ provider: 'deepl' }} />;
}
