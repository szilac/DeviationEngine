import React, { useEffect, useState } from 'react';
import type { DeviationDateRange } from '../../types';

interface ManuscriptDatePickerProps {
  value: string; // YYYY-MM-DD
  onChange: (date: string) => void;
  range?: DeviationDateRange;
  hasError?: boolean;
}

const MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

function daysInMonth(year: number, month: number): number {
  // setFullYear avoids the Date constructor mapping years 0–99 to 1900–1999
  const d = new Date(2000, 0, 1);
  d.setFullYear(year, month, 0);
  return d.getDate();
}

function parseDate(value: string): { year: number; month: number; day: number } {
  if (!value) return { year: 1914, month: 6, day: 28 };
  const parts = value.split('-').map(Number);
  return {
    year: parts[0] || 1914,
    month: parts[1] || 6,
    day: parts[2] || 28,
  };
}

function clampDate(date: string, range: DeviationDateRange): string {
  if (date < range.min) return range.min;
  if (date > range.max) return range.max;
  return date;
}

const chevron = (
  <span className="absolute right-2.5 top-1/2 -translate-y-1/2 text-dim pointer-events-none">
    <svg width="10" height="6" viewBox="0 0 10 6" fill="none">
      <path d="M1 1l4 4 4-4" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>
  </span>
);

const ManuscriptDatePicker: React.FC<ManuscriptDatePickerProps> = ({
  value,
  onChange,
  range,
  hasError = false,
}) => {
  const displayedDate = value || '1914-06-28';
  const boundedDate = range ? clampDate(displayedDate, range) : displayedDate;
  const { year, month, day } = parseDate(boundedDate);
  const min = range ? parseDate(range.min) : undefined;
  const max = range ? parseDate(range.max) : undefined;
  const firstMonth = min && year === min.year ? min.month : 1;
  const lastMonth = max && year === max.year ? max.month : 12;
  const firstDay = min && year === min.year && month === min.month ? min.day : 1;
  const lastDay = max && year === max.year && month === max.month ? max.day : daysInMonth(year, month);

  // Free-typed year draft; only in-range years are emitted
  const [yearText, setYearText] = useState(String(year));
  useEffect(() => setYearText(String(year)), [year]);

  const emit = (y: number, m: number, d: number) => {
    if (!range) return;
    const validDay = Math.min(d, daysInMonth(y, m));
    const date = `${String(y).padStart(4, '0')}-${String(m).padStart(2, '0')}-${String(validDay).padStart(2, '0')}`;
    onChange(clampDate(date, range));
  };

  const borderClass = hasError ? 'border-rubric' : 'border-border';
  const selectClass = `w-full appearance-none bg-vellum border ${borderClass} text-ink font-mono text-base py-3 px-4 pr-8 focus:outline-none focus:border-gold transition-colors cursor-pointer`;

  return (
    <fieldset className="flex gap-2" disabled={!range} aria-label="Deviation date">
      {/* Day */}
      <div className="w-[22%]">
        <div className="font-mono text-[9px] tracking-widest uppercase text-faint mb-1.5">Day</div>
        <div className="relative">
          <select
            aria-label="Day"
            value={day}
            onChange={e => emit(year, month, parseInt(e.target.value))}
            className={selectClass}
          >
            {Array.from({ length: lastDay - firstDay + 1 }, (_, i) => i + firstDay).map(d => (
              <option key={d} value={d} style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>
                {String(d).padStart(2, '0')}
              </option>
            ))}
          </select>
          {chevron}
        </div>
      </div>

      {/* Month */}
      <div className="flex-1">
        <div className="font-mono text-[9px] tracking-widest uppercase text-faint mb-1.5">Month</div>
        <div className="relative">
          <select
            aria-label="Month"
            value={month}
            onChange={e => emit(year, parseInt(e.target.value), day)}
            className={selectClass}
          >
            {MONTHS.slice(firstMonth - 1, lastMonth).map((m, i) => (
              <option key={m} value={i + firstMonth} style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>
                {m}
              </option>
            ))}
          </select>
          {chevron}
        </div>
      </div>

      {/* Year */}
      <div className="w-[28%]">
        <div className="font-mono text-[9px] tracking-widest uppercase text-faint mb-1.5">Year</div>
        <div className="relative">
          <input
            type="number"
            aria-label="Year"
            value={yearText}
            min={min?.year}
            max={max?.year}
            onChange={e => {
              setYearText(e.target.value);
              const y = parseInt(e.target.value);
              if (min && max && y >= min.year && y <= max.year) emit(y, month, day);
            }}
            onBlur={() => setYearText(String(year))}
            className={selectClass}
          />
        </div>
      </div>
    </fieldset>
  );
};

export default ManuscriptDatePicker;
