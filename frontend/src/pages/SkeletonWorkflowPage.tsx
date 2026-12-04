import { useConnection } from '../hooks/useConnection';
import { useContextMode } from '../hooks/useContextMode';
/**
 * Skeleton Workflow Page
 *
 * Orchestrates the skeleton timeline generation workflow:
 * 1. Generate skeleton from deviation parameters
 * 2. Edit skeleton events
 * 3. Approve skeleton
 * 4. Generate full report
 */

import { useState, useEffect } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import type {
  Skeleton,
  SkeletonEvent,
  SkeletonEventUpdate,
  GenerateFromSkeletonRequest,
  NarrativeMode,
} from '../types';
import { NarrativeMode as NarrativeModeEnum, SkeletonUtils } from '../types';
import { api, extendFromSkeleton } from '../services/api';
import SkeletonEditor from '../components/SkeletonEditor';
import NarrativeModeSelector from '../components/wizard/NarrativeModeSelector';
import ContextModeSelector from '../components/ContextModeSelector';
import InkTitle from '../components/layout/InkTitle';
import { useGenerationKey } from '../hooks/useGenerationKey';

const SkeletonWorkflowPage = () => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  const [skeleton, setSkeleton] = useState<Skeleton | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [draft, setDraft] = useState<{ events: SkeletonEvent[]; deletedIds: string[] } | null>(null);
  const [action, setAction] = useState<'save' | 'approve' | 'generate' | 'approve-and-generate' | null>(null);
  const isGenerating = action === 'generate' || action === 'approve-and-generate';
  const busy = action !== null;
  const [error, setError] = useState<string | null>(null);

  const [isExtensionSkeleton, setIsExtensionSkeleton] = useState(false);
  const [parentTimelineId, setParentTimelineId] = useState<string | null>(null);

  const [narrativeMode, setNarrativeMode] = useState<NarrativeMode>(NarrativeModeEnum.BASIC);
  const [customPov, setCustomPov] = useState<string>('');
  const generationKey = useGenerationKey();

  const skeletonId = searchParams.get('id');
  const sourceJobId = searchParams.get('job');

  useEffect(() => {
    if (!skeletonId) return;
    let disposed = false;

    async function loadSkeleton(id: string) {
      setIsLoading(true);
      setError(null);
      const response = await api.getSkeleton(id);
      if (disposed) return;
      setIsLoading(false);
      if (response.error) {
        setError(response.error.message);
        return;
      }
      const loaded = response.data!;
      setSkeleton(loaded);
      setDraft(null);

      const extension = loaded.skeleton_type === 'extension_draft' && !!loaded.parent_timeline_id;
      setIsExtensionSkeleton(extension);
      setParentTimelineId(extension ? loaded.parent_timeline_id! : null);
      const extMode = extension && sourceJobId && sessionStorage.getItem(`extensionNarrativeMode:${sourceJobId}`);
      const extPov = extension && sourceJobId && sessionStorage.getItem(`extensionNarrativeCustomPov:${sourceJobId}`);
      setNarrativeMode((extMode || NarrativeModeEnum.BASIC) as NarrativeMode);
      setCustomPov(extPov || '');
    }

    void loadSkeleton(skeletonId);
    return () => { disposed = true; };
  }, [skeletonId, sourceJobId]);

  const { requireConnection } = useConnection();
  const { mode: contextMode, setMode: setContextMode, blocked: smartSearchBlocked } = useContextMode(skeleton?.context_mode);

  const handleAction = async (nextAction: NonNullable<typeof action>) => {
    if (!skeleton || busy) return;
    const generate = nextAction === 'generate' || nextAction === 'approve-and-generate';
    const approve = nextAction === 'approve' || nextAction === 'approve-and-generate';
    if (generate && smartSearchBlocked) return;
    if (generate && narrativeMode === NarrativeModeEnum.ADVANCED_CUSTOM_POV && !customPov.trim()) {
      setError('Please provide custom perspective instructions for Advanced Custom POV mode');
      return;
    }

    setAction(nextAction);
    setError(null);
    try {
      if (generate && !(await requireConnection())) return;
      let saved = skeleton;
      if (draft && nextAction !== 'generate') {
        const eventsUpdate: SkeletonEventUpdate[] = draft.events.map(event => ({
          id: event.id.startsWith('temp-') ? null : event.id,
          event_date: event.event_date,
          location: event.location,
          description: event.description,
          event_order: event.event_order,
        }));
        const response = await api.updateSkeletonEvents(saved.id, {
          events_update: eventsUpdate,
          deleted_event_ids: draft.deletedIds,
        });
        if (response.error) {
          setError(response.error.message);
          return;
        }
        saved = response.data!;
        setSkeleton(saved);
        setDraft(null);
      }

      if (approve) {
        const response = await api.approveSkeleton(saved.id, saved.revision);
        if (response.error) {
          setError(response.error.message);
          return;
        }
        saved = response.data!;
        setSkeleton(saved);
      }

      if (!generate) return;
      const request: GenerateFromSkeletonRequest = {
        skeleton_id: saved.id,
        revision: saved.revision,
        narrative_mode: narrativeMode,
        narrative_custom_pov: narrativeMode === NarrativeModeEnum.ADVANCED_CUSTOM_POV ? customPov : undefined,
        context_mode: contextMode,
      };
      const extension = isExtensionSkeleton && parentTimelineId
        ? { ...request, timeline_id: parentTimelineId }
        : null;
      const response = extension
        ? await extendFromSkeleton(extension, generationKey('extend-from-skeleton', extension))
        : await api.generateFromSkeleton(request, generationKey('generate-from-skeleton', request));
      if (response.error) setError(response.error.message);
      else if (response.data) navigate(`/jobs/${response.data.job_id}`);
    } catch {
      setError('An unexpected error occurred while processing the skeleton');
    } finally {
      setAction(null);
    }
  };

  // Loading state
  if (isLoading) {
    return (
      <div className="min-h-screen bg-vellum flex items-center justify-center">
        <div className="text-center space-y-3">
          <div className="inline-block w-10 h-10 border border-gold border-t-transparent rounded-full animate-spin" />
          <p className="font-mono text-[10px] tracking-widest uppercase text-dim">Loading skeleton...</p>
        </div>
      </div>
    );
  }

  // Error state
  if (error && !skeleton) {
    return (
      <div className="min-h-screen bg-vellum flex items-center justify-center px-4">
        <div className="max-w-md w-full bg-parchment border border-rubric p-6 corner-brackets">
          <h2 className="font-display text-xl text-rubric mb-2">Error</h2>
          <p className="font-body text-sm text-dim">{error}</p>
        </div>
      </div>
    );
  }

  // No skeleton state
  if (!skeleton) {
    return (
      <div className="min-h-screen bg-vellum flex items-center justify-center px-4">
        <div className="max-w-md w-full bg-parchment border border-border p-6 corner-brackets">
          <h2 className="font-display text-xl text-ink mb-2">No Skeleton Found</h2>
          <p className="font-body text-sm text-dim mb-5">
            Generate a skeleton from the Deviation Console to begin your workflow.
          </p>
          <button
            onClick={() => navigate('/console')}
            className="font-mono text-[10px] tracking-widest uppercase border border-gold text-gold px-4 py-2 hover:bg-gold/10 transition-colors"
          >
            Go to Console
          </button>
        </div>
      </div>
    );
  }

  const approved = SkeletonUtils.canGenerateReport(skeleton) && !draft;

  return (
    <div className="min-h-screen bg-vellum">
      <div className="max-w-5xl mx-auto px-4 py-8">
        {/* Page Header */}
        <header className="mb-6 pb-5 border-b border-border">
          <InkTitle className="font-display text-2xl md:text-3xl text-ink" delay={0.1}>
            {isExtensionSkeleton ? 'Extension Skeleton Workflow' : 'Skeleton Workflow'}
          </InkTitle>
          <p className="font-body text-sm text-dim mt-1 max-w-2xl">
            Review, refine, and approve your AI-generated skeleton timeline before generating a full analytical report.
          </p>
        </header>

        {/* Inline error banner */}
        {error && (
          <div className="mb-5 flex items-start gap-3 p-3 border border-rubric/50 bg-rubric/5">
            <span className="font-mono text-[10px] text-rubric shrink-0">ERR</span>
            <p className="font-body text-sm text-dim">{error}</p>
            <button onClick={() => setError(null)} className="ml-auto text-faint hover:text-dim font-mono">×</button>
          </div>
        )}

        {/* Top action bar — always visible so the primary CTA is never buried */}
        <div className="mb-6 flex items-center justify-between px-5 py-3 bg-parchment border border-border">
          <div className="flex items-center gap-3">
            <span className={`font-mono text-[9px] tracking-widest uppercase border px-2 py-0.5 ${
              approved
                ? 'border-success/50 text-success'
                : 'border-gold-dim text-gold-dim'
            }`}>
              {approved
                ? '✓ Approved'
                : draft ? 'Unsaved changes' : skeleton.status === 'pending' ? 'Pending Review' : skeleton.status}
            </span>
            <span className="font-mono text-[9px] text-faint">
              {skeleton.events?.length ?? 0} events
            </span>
          </div>

          <div className="flex gap-3">
            {!approved && (
              <button
                onClick={() => handleAction('approve')}
                disabled={busy}
                className="font-mono text-[9px] tracking-widest uppercase border border-quantum/60 text-quantum px-5 py-2 hover:bg-quantum/10 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {action === 'approve' ? 'Approving…' : 'Approve Skeleton'}
              </button>
            )}
            <button
              onClick={() => handleAction(approved ? 'generate' : 'approve-and-generate')}
              disabled={busy || !!smartSearchBlocked}
              className="font-mono text-[9px] tracking-widest uppercase border border-gold text-gold px-5 py-2 hover:bg-gold/10 hover:shadow-[var(--shadow-gold)] transition-all disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {isGenerating ? 'Generating…' : approved ? 'Generate Full Report' : 'Approve & Generate'}
            </button>
          </div>
        </div>

        {/* Narrative Mode */}
        <section className="mb-6 bg-parchment border border-border p-6 corner-brackets" aria-label="Narrative Generation Settings">
          <div className="mb-4 pb-3 border-b border-border">
            <h2 className="font-mono text-[9px] tracking-widest uppercase text-dim">Narrative Generation Settings</h2>
            <p className="font-body text-sm text-dim mt-1">
              Choose how the narrative layer should be generated when creating the final report.
            </p>
          </div>
          <NarrativeModeSelector
            narrativeMode={narrativeMode}
            customPov={customPov}
            onModeChange={setNarrativeMode}
            onCustomPovChange={setCustomPov}
          />
          <div className="mt-5 pt-4 border-t border-border">
            <ContextModeSelector name="draft-context-mode" value={contextMode} onChange={setContextMode} disabled={busy} />
            {skeleton.context_mode && (
              <p className="font-caption text-xs text-faint mt-2">
                This draft was created with {skeleton.context_mode === 'rag' ? 'Smart Search' : skeleton.context_mode === 'full' ? 'Full Context' : 'Auto'}.
              </p>
            )}
          </div>
        </section>

        {/* Skeleton Editor */}
        <section aria-label="Skeleton Timeline Editor">
          <SkeletonEditor
            skeleton={skeleton}
            events={draft?.events ?? SkeletonUtils.sortEventsByOrder(skeleton.events)}
            onChange={(events, deletedId) => setDraft(prev => ({
              events,
              deletedIds: deletedId ? [...(prev?.deletedIds ?? []), deletedId] : prev?.deletedIds ?? [],
            }))}
            onSave={() => handleAction('save')}
            hasChanges={draft !== null}
            busy={busy}
          />
        </section>
      </div>
    </div>
  );
};

export default SkeletonWorkflowPage;
