/**
 * Deviation Console Component (Wizard Redesign)
 *
 * Multi-step wizard for creating alternate history timelines.
 * Supports both direct generation and skeleton workflows.
 */

import React, { useState, useMemo } from 'react';
import type { TimelineCreationRequest, SkeletonGenerationRequest } from '../types';
import { ScenarioType, NarrativeMode } from '../types';
import type { ScenarioExample } from '../data/scenarioExamples';
import { useCapabilities } from '../hooks/useCapabilities';
import CapabilityNotice from './CapabilityNotice';

import Stepper from './Stepper';
import type { StepDefinition } from './Stepper';
import StepperNavigation from './StepperNavigation';
import WorkflowSelector from './wizard/WorkflowSelector';
import ScenarioTypePicker from './wizard/ScenarioTypePicker';
import ScenarioExamplePicker from './wizard/ScenarioExamplePicker';
import DeviationInputs from './wizard/DeviationInputs';
import NarrativeModeSelector from './wizard/NarrativeModeSelector';
import ReviewSummary from './wizard/ReviewSummary';

interface DeviationConsoleProps {
  onSubmit: (request: TimelineCreationRequest) => void;
  onSkeletonSubmit: (request: SkeletonGenerationRequest) => void;
  isLoading: boolean;
  onBack?: () => void;
}

interface FormData {
  deviation_date: string;
  deviation_description: string;
  simulation_years: number;
  scenario_type: ScenarioType;
  narrative_mode: NarrativeMode;
  narrative_custom_pov: string;
}

interface FormErrors {
  date?: string;
  description?: string;
}

const DeviationConsole: React.FC<DeviationConsoleProps> = ({
  onSubmit,
  onSkeletonSubmit,
  isLoading,
}) => {
  const [currentStep, setCurrentStep] = useState(0);
  const [completedSteps, setCompletedSteps] = useState<number[]>([]);
  const [workflowType, setWorkflowType] = useState<'direct' | 'skeleton'>('direct');
  const [selectedScenario, setSelectedScenario] = useState<string>('custom');

  const [formData, setFormData] = useState<FormData>({
    deviation_date: '',
    deviation_description: '',
    simulation_years: 5,
    scenario_type: ScenarioType.LOCAL_DEVIATION,
    narrative_mode: NarrativeMode.BASIC,
    narrative_custom_pov: '',
  });

  const { capabilities, capabilitiesError } = useCapabilities();
  const dateRange = capabilities?.date_range;
  const corpus = capabilities?.corpus;
  const useRag = capabilities?.context.effective === 'rag';
  const dateError = !formData.deviation_date
    ? 'Deviation date is required'
    : dateRange && (formData.deviation_date < dateRange.min || formData.deviation_date > dateRange.max)
      ? `Date must be between ${dateRange.min} and ${dateRange.max}`
      : undefined;

  const [errors, setErrors] = useState<FormErrors>({});

  const totalSteps = workflowType === 'direct' ? 4 : 3;

  const steps: StepDefinition[] = useMemo(() => {
    const baseSteps = [
      { id: 1, title: 'Workflow & Scenario' },
      { id: 2, title: 'Deviation Details' },
    ];
    if (workflowType === 'direct') {
      return [...baseSteps, { id: 3, title: 'Narrative Config' }, { id: 4, title: 'Review & Generate' }];
    } else {
      return [...baseSteps, { id: 3, title: 'Review & Generate' }];
    }
  }, [workflowType]);

  const handleScenarioTypeChange = (newScenarioType: ScenarioType) => {
    setFormData(prev => ({ ...prev, scenario_type: newScenarioType, deviation_date: '', deviation_description: '', simulation_years: 5 }));
    setSelectedScenario('custom');
  };

  const handleScenarioSelect = (scenario: ScenarioExample | 'custom') => {
    if (scenario === 'custom') {
      setSelectedScenario('custom');
      setFormData(prev => ({ ...prev, deviation_date: '', deviation_description: '', simulation_years: 5 }));
    } else {
      setSelectedScenario(scenario.id);
      setFormData(prev => ({ ...prev, deviation_date: scenario.date, deviation_description: scenario.description, simulation_years: scenario.years }));
    }
  };

  const getValidationErrors = (): FormErrors => {
    const newErrors: FormErrors = {};
    switch (currentStep) {
      case 0: return {};
      case 1:
        if (dateError) newErrors.date = dateError;
        if (!formData.deviation_description) {
          newErrors.description = 'Deviation description is required';
        } else if (formData.deviation_description.length < 10) {
          newErrors.description = 'Description must be at least 10 characters';
        } else if (formData.deviation_description.length > 1500) {
          newErrors.description = 'Description must not exceed 1500 characters';
        }
        return newErrors;
      case 2:
        if (workflowType === 'direct' && formData.narrative_mode === NarrativeMode.ADVANCED_CUSTOM_POV && !formData.narrative_custom_pov.trim()) {
          return { description: 'Custom perspective is required for this narrative mode' };
        }
        return {};
      case 3: return {};
      default: return {};
    }
  };

  const isCurrentStepValid = (): boolean => Object.keys(getValidationErrors()).length === 0;

  const handleNext = () => {
    const validationErrors = getValidationErrors();
    if (Object.keys(validationErrors).length === 0) {
      setCompletedSteps([...completedSteps, currentStep]);
      setCurrentStep(currentStep + 1);
      setErrors({});
    } else {
      setErrors(validationErrors);
    }
  };

  const handleBack = () => {
    setCurrentStep(currentStep - 1);
    setErrors({});
  };

  const handleEditStep = (stepNumber: number) => {
    setCurrentStep(stepNumber);
    setErrors({});
  };

  const isReview = currentStep === totalSteps - 1;
  const canSubmit = corpus?.ok === true && !!dateRange && !dateError;

  const handleSubmit = () => {
    if (!canSubmit) return;
    const validationErrors = getValidationErrors();
    if (Object.keys(validationErrors).length > 0) { setErrors(validationErrors); return; }

    if (workflowType === 'skeleton') {
      const skeletonRequest: SkeletonGenerationRequest = {
        deviation_date: formData.deviation_date,
        deviation_description: formData.deviation_description,
        simulation_years: formData.simulation_years,
        scenario_type: formData.scenario_type,
        use_rag: useRag,
      };
      onSkeletonSubmit(skeletonRequest);
    } else {
      const directRequest: TimelineCreationRequest = {
        deviation_date: formData.deviation_date,
        deviation_description: formData.deviation_description,
        simulation_years: formData.simulation_years,
        scenario_type: formData.scenario_type,
        narrative_mode: formData.narrative_mode,
        narrative_custom_pov: formData.narrative_mode === NarrativeMode.ADVANCED_CUSTOM_POV ? formData.narrative_custom_pov : undefined,
        use_rag: useRag,
      };
      onSubmit(directRequest);
    }
  };

  const getNextLabel = (): string | undefined => {
    if (currentStep === totalSteps - 1) return workflowType === 'direct' ? 'Generate Timeline' : 'Generate Skeleton';
    if (currentStep === totalSteps - 2) return 'Review Configuration';
    return undefined;
  };

  const renderStepContent = () => {
    switch (currentStep) {
      case 0:
        return (
          <div className="space-y-8">
            <WorkflowSelector
              value={workflowType}
              onChange={(value) => {
                setWorkflowType(value);
                setCurrentStep(0);
                setCompletedSteps([]);
              }}
            />
            <ScenarioTypePicker value={formData.scenario_type} onChange={handleScenarioTypeChange} />
          </div>
        );
      case 1:
        return (
          <div className="space-y-8">
            <ScenarioExamplePicker
              scenarioType={formData.scenario_type}
              selectedId={selectedScenario}
              onSelect={handleScenarioSelect}
            />
            <DeviationInputs
              dateRange={dateRange}
              deviationDate={formData.deviation_date}
              deviationDescription={formData.deviation_description}
              simulationYears={formData.simulation_years}
              onDateChange={(date) => setFormData({ ...formData, deviation_date: date })}
              onDescriptionChange={(desc) => setFormData({ ...formData, deviation_description: desc })}
              onYearsChange={(years) => setFormData({ ...formData, simulation_years: years })}
              errors={{ ...errors, date: errors.date ?? (formData.deviation_date ? dateError : undefined) }}
            />
          </div>
        );
      case 2:
        if (workflowType === 'skeleton') {
          return (
            <ReviewSummary
              workflowType={workflowType}
              scenarioType={formData.scenario_type}
              deviationDate={formData.deviation_date}
              deviationDescription={formData.deviation_description}
              simulationYears={formData.simulation_years}
              onEditStep={handleEditStep}
            />
          );
        } else {
          return (
            <NarrativeModeSelector
              narrativeMode={formData.narrative_mode}
              customPov={formData.narrative_custom_pov}
              onModeChange={(mode) => setFormData({ ...formData, narrative_mode: mode })}
              onCustomPovChange={(pov) => setFormData({ ...formData, narrative_custom_pov: pov })}
            />
          );
        }
      case 3:
        return (
          <ReviewSummary
            workflowType={workflowType}
            scenarioType={formData.scenario_type}
            deviationDate={formData.deviation_date}
            deviationDescription={formData.deviation_description}
            simulationYears={formData.simulation_years}
            narrativeMode={formData.narrative_mode}
            customPov={formData.narrative_custom_pov}
            onEditStep={handleEditStep}
          />
        );
      default:
        return null;
    }
  };

  return (
    <div className="w-full max-w-4xl mx-auto">
      {/* Stepper */}
      <Stepper steps={steps} currentStep={currentStep} completedSteps={completedSteps} />

      <div className="space-y-2 mb-4">
        {capabilitiesError && <p role="alert" className="font-caption text-xs text-rubric">{capabilitiesError}</p>}
        {corpus?.reason && (
          <CapabilityNotice reason={corpus.reason} setup={{ to: '/settings/advanced#debug' }} />
        )}
        {capabilities?.embeddings.reason && (
          <CapabilityNotice reason={`Embeddings: ${capabilities.embeddings.reason}`} setup={{ provider: 'google' }} />
        )}
        {capabilities?.rag.state === 'missing' && (
          <CapabilityNotice reason="Smart Search (RAG) index is missing." setup={{ to: '/settings/advanced#debug' }} />
        )}
        {capabilities?.rag.state === 'disabled' && (
          <CapabilityNotice reason="Smart Search (RAG) vector store is disabled." setup={{ to: '/settings/advanced#debug' }} />
        )}
        {capabilities?.context.configured === 'rag' && !useRag && (
          <p className="font-caption text-xs text-dim">This timeline will use full historical reports.</p>
        )}
        {isReview && dateRange && dateError && <p role="alert" className="font-caption text-xs text-rubric">{dateError}</p>}
      </div>

      {/* Step Content */}
      <div className="bg-parchment border border-border p-8 corner-brackets">
        {renderStepContent()}
      </div>

      {/* Navigation */}
      <StepperNavigation
        currentStep={currentStep}
        totalSteps={totalSteps}
        canGoNext={isCurrentStepValid() && (!isReview || canSubmit)}
        canGoBack={currentStep > 0}
        onNext={isReview ? handleSubmit : handleNext}
        onBack={handleBack}
        nextLabel={getNextLabel()}
        isGenerating={isLoading}
      />
    </div>
  );
};

export default DeviationConsole;
