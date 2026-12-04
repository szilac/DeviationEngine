import { isModelProviderConfigured, useCapabilities } from '../hooks/useCapabilities';

const providers = {
  google: 'Google Gemini',
  openrouter: 'OpenRouter',
  anthropic: 'Anthropic Claude',
  openai: 'OpenAI (ChatGPT)',
  cliproxy: 'CLIProxy (Subscription)',
} as const;

export default function ModelProviderOptions() {
  const { capabilities } = useCapabilities();
  return (
    <>
      <option value="" disabled>Choose a connected or saved provider</option>
      {(Object.keys(providers) as (keyof typeof providers)[]).map((provider) => {
        return isModelProviderConfigured(capabilities, provider) ? (
          <option key={provider} value={provider} style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>
            {providers[provider]}
          </option>
        ) : null;
      })}
    </>
  );
}
