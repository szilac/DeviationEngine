import { useState, useEffect } from 'react';
import { useParams, useNavigate, useSearchParams, Link } from 'react-router-dom';
import { getTimeline, deleteTimeline, deleteGeneration, exportTimeline } from '../services/api';
import type { Timeline, Generation, ErrorResponse, SupportedLanguage } from '../types';
import { TimelineUtils } from '../types';
import TimelineHeader from '../components/layout/TimelineHeader';
import GenerationSelector from '../components/layout/GenerationSelector';
import { ContentView } from '../components/ContentView';
import { SkeletonModal } from '../components/SkeletonModal';
import ImagePromptEditorModal from '../components/ImagePromptEditorModal';
import ImageGenerationDialog from '../components/ImageGenerationDialog';
import AudioStudioOverlay from '../components/overlays/AudioStudioOverlay';
import CharactersOverlay from '../components/overlays/CharactersOverlay';
import RippleMapOverlay from '../components/overlays/RippleMapOverlay';
import NovellaOverlay from '../components/overlays/NovellaOverlay';
import Dialog from '../components/ui/Dialog';
import { useScrollSpy } from '../hooks/useScrollSpy';

type ContentTab = 'structured' | 'narrative' | 'images';

const structuredSectionIds = [
  'executive-summary',
  'political-changes',
  'conflicts-wars',
  'economic-impacts',
  'social-developments',
  'technological-shifts',
  'key-figures',
  'long-term-implications',
];

function ReportViewPage() {
  const { timelineId } = useParams<{ timelineId: string }>();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedGenerationId = searchParams.get('generation');

  // Core data state
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [selectedGeneration, setSelectedGeneration] = useState<Generation | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<ErrorResponse | null>(null);

  // Content tab state
  const [activeContentTab, setActiveContentTab] = useState<ContentTab>(() =>
    searchParams.get('view') === 'images' ? 'images' : 'structured');

  const showRippleMap = searchParams.has('ripple');
  const showAudio = searchParams.has('audio');
  const showCharacters = searchParams.has('character');
  const showNovella = searchParams.has('novella');
  const showImages = searchParams.has('generateImages');
  const currentImagePromptSkeletonId = searchParams.get('imagePrompt');
  const [showSkeletonModal, setShowSkeletonModal] = useState(false);

  function updateReportParams(values: Record<string, string | null>) {
    setSearchParams(previous => {
      const updated = new URLSearchParams(previous);
      for (const [name, value] of Object.entries(values)) {
        if (value === null) updated.delete(name);
        else updated.set(name, value);
      }
      return updated;
    }, { replace: true });
  }

  // Translation state
  const [currentLanguage, setCurrentLanguage] = useState<SupportedLanguage>('en');
  const [translatedContent, setTranslatedContent] = useState<Record<string, any>>({});
  const [translatedNarrative, setTranslatedNarrative] = useState<Record<string, string>>({});

  const activeSection = useScrollSpy(
    activeContentTab === 'structured' ? structuredSectionIds : []
  );

  useEffect(() => {
    if (timelineId) fetchTimelineData(timelineId);
  }, [timelineId]);

  useEffect(() => {
    if (timeline && timeline.generations.length > 0) {
      const requested = timeline.generations.find(generation => generation.id === requestedGenerationId);
      const generation = requested ?? TimelineUtils.getLatestGeneration(timeline);
      if (generation) setSelectedGeneration(generation);
    } else {
      setSelectedGeneration(null);
    }
  }, [timeline, requestedGenerationId]);

  useEffect(() => {
    if (selectedGeneration) {
      setTranslatedContent(selectedGeneration.report_translations ?? {});
      setTranslatedNarrative(selectedGeneration.narrative_translations ?? {});
      setCurrentLanguage('en');
      window.scrollTo(0, 0);
    } else {
      setTranslatedContent({});
      setTranslatedNarrative({});
      setCurrentLanguage('en');
    }
  }, [selectedGeneration?.id]);

  const fetchTimelineData = async (id: string) => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await getTimeline(id);
      if (response.error) setError(response.error);
      else if (response.data) setTimeline(response.data);
    } catch {
      setError({ error: 'UnknownError', message: 'Failed to load timeline.' });
    }
    setIsLoading(false);
  };

  const handleSectionNavigate = (sectionId: string) => {
    document.getElementById(sectionId)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const handleImagePromptsGenerated = (skeletonId: string) => {
    updateReportParams({ generateImages: null, imagePrompt: skeletonId });
  };

  const handleImagePromptEditorComplete = () => {
    updateReportParams({ imagePrompt: null, view: 'images' });
    setActiveContentTab('images');
    if (timelineId) fetchTimelineData(timelineId);
  };

  const handleTranslationComplete = () => {
    if (timelineId) fetchTimelineData(timelineId);
  };

  const handleExportTimeline = async () => {
    if (!timelineId) return;
    try {
      const response = await exportTimeline(timelineId);
      if (response.error) {
        setError(response.error);
      } else if (response.data) {
        const { blob, filename } = response.data;
        const url = window.URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        window.URL.revokeObjectURL(url);
      }
    } catch {
      setError({ error: 'UnknownError', message: 'Failed to export timeline.' });
    }
  };

  const handleDeleteTimeline = async () => {
    if (!timelineId) return;
    if (!confirm('Are you sure you want to delete this timeline? This action cannot be undone.')) return;
    try {
      const response = await deleteTimeline(timelineId);
      if (response.error) setError(response.error);
      else navigate('/library');
    } catch {
      setError({ error: 'UnknownError', message: 'Failed to delete timeline.' });
    }
  };

  const handleDeleteGeneration = async () => {
    if (!timelineId || !selectedGeneration) return;
    if (!confirm('Are you sure you want to delete this generation? This action cannot be undone.')) return;
    try {
      const response = await deleteGeneration(timelineId, selectedGeneration.id);
      if (response.error) setError(response.error);
      else fetchTimelineData(timelineId);
    } catch {
      setError({ error: 'UnknownError', message: 'Failed to delete generation.' });
    }
  };

  // ── Loading ──────────────────────────────────────────────────────────────
  if (isLoading) {
    return (
      <div className="h-screen flex items-center justify-center bg-vellum">
        <div className="text-center">
          <p className="font-mono text-xs text-dim tracking-widest uppercase animate-pulse">
            Loading chronicle…
          </p>
        </div>
      </div>
    );
  }

  // ── Error ────────────────────────────────────────────────────────────────
  if (error) {
    return (
      <div className="h-screen flex items-center justify-center bg-vellum">
        <div className="max-w-md w-full mx-4 border border-rubric-dim p-6 corner-brackets">
          <p className="rubric-label mb-2">Error</p>
          <p className="font-body text-ink">{error.message || 'An error occurred'}</p>
          <button
            onClick={() => window.location.reload()}
            className="mt-4 font-mono text-xs text-dim hover:text-ink tracking-widest uppercase transition-colors"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!timeline) {
    return (
      <div className="h-screen flex items-center justify-center bg-vellum">
        <p className="font-mono text-xs text-dim tracking-widest uppercase">No timeline data found.</p>
      </div>
    );
  }

  const skeletonSource = selectedGeneration?.source_skeleton_id || selectedGeneration?.has_skeleton_snapshot
    ? selectedGeneration
    : null;

  // ── Main layout ──────────────────────────────────────────────────────────
  return (
    <div className="flex flex-col h-[calc(100vh-3.5rem)] overflow-hidden bg-vellum">

      {/* Timeline-level header */}
      <TimelineHeader
        timeline={timeline}
        onRippleMap={() => updateReportParams({ ripple: '' })}
        onNovella={() => updateReportParams({ novella: '' })}
        onAudioStudio={() => updateReportParams({ audio: '' })}
        onCharacters={() => updateReportParams({ character: '' })}
        onExport={handleExportTimeline}
        onDeleteTimeline={handleDeleteTimeline}
        onViewSkeleton={skeletonSource ? () => setShowSkeletonModal(true) : undefined}
      />

      {/* Breadcrumb bar */}
      <div className="shrink-0 flex items-center gap-1.5 px-4 py-1.5 border-b border-border/50 bg-parchment/40">
        <Link
          to="/library"
          className="font-mono text-[9px] tracking-wider text-faint hover:text-gold-dim transition-colors"
        >
          Library
        </Link>
        <span className="font-mono text-[9px] text-faint/50">›</span>
        <span className="font-mono text-[9px] text-dim truncate max-w-[300px]">
          {timeline?.timeline_name || timeline?.root_deviation_description || '…'}
        </span>
      </div>

      {/* Two-zone layout */}
      <div className="flex flex-1 overflow-hidden">

        {/* Left: Generation selector */}
        <GenerationSelector
          timeline={timeline}
          selectedGenId={selectedGeneration?.id ?? null}
          onSelect={setSelectedGeneration}
          onExtend={() => navigate(`/reports/${timelineId}/extend`)}
        />

        {/* Right: Generation content */}
        <div className="flex-1 overflow-hidden">
          <ContentView
            timeline={timeline}
            selectedGeneration={selectedGeneration}
            activeTab={activeContentTab}
            onTabChange={setActiveContentTab}
            currentLanguage={currentLanguage}
            onLanguageChange={setCurrentLanguage}
            translatedContent={currentLanguage !== 'en' ? translatedContent[currentLanguage] : undefined}
            translatedNarrative={currentLanguage !== 'en' ? translatedNarrative[currentLanguage] : undefined}
            onTranslationComplete={handleTranslationComplete}
            activeSection={activeSection}
            onSectionNavigate={handleSectionNavigate}
            onGenerateImages={() => updateReportParams({ generateImages: '', generation: selectedGeneration?.id ?? null })}
            onDeleteGeneration={handleDeleteGeneration}
          />
        </div>
      </div>

      {/* ── Overlays ─────────────────────────────────────────────────────── */}

      <RippleMapOverlay
        open={showRippleMap}
        onClose={() => updateReportParams({ ripple: null })}
        timeline={timeline}
      />

      <AudioStudioOverlay
        open={showAudio}
        onClose={() => updateReportParams({ audio: null, audioFile: null, notebookJob: null })}
        timeline={timeline}
      />

      <CharactersOverlay
        open={showCharacters}
        onClose={() => updateReportParams({ character: null, profile: null })}
        timeline={timeline}
      />

      <NovellaOverlay
        open={showNovella}
        onClose={() => updateReportParams({ novella: null })}
        timeline={timeline}
      />

      {/* Image generation dialog */}
      <Dialog
        open={showImages}
        onOpenChange={(v) => updateReportParams({ generateImages: v ? '' : null })}
        title="Generate Images"
        description="Create period-appropriate imagery for this generation"
        width="max-w-xl"
      >
        {selectedGeneration && (
          <ImageGenerationDialog
            timeline={timeline}
            generationId={selectedGeneration.id}
            onSuccess={handleImagePromptsGenerated}
          />
        )}
      </Dialog>

      {/* Skeleton modal */}
      {showSkeletonModal && skeletonSource && (
        <SkeletonModal
          timeline={timeline}
          generationId={skeletonSource.id}
          onClose={() => setShowSkeletonModal(false)}
        />
      )}

      {/* Image prompt editor modal */}
      {currentImagePromptSkeletonId && selectedGeneration && (
        <ImagePromptEditorModal
          skeletonId={currentImagePromptSkeletonId}
          timeline={timeline}
          generation={selectedGeneration}
          onComplete={handleImagePromptEditorComplete}
          onCancel={() => updateReportParams({ imagePrompt: null })}
        />
      )}
    </div>
  );
}

export default ReportViewPage;
