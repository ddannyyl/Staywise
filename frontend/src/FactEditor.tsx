import { useId } from 'react'
import type { FactField, EditDraft, Observation } from './factFields'
import { observationLabel, observationText } from './factFields'
import type { Provenance } from './reviewTypes'

const sourceLabels = {
  apify_import: 'Apify import',
  pasted_text: 'Saved paste',
  fixture: 'Sample input',
  user_edit: 'Group correction',
}

export function FactSource({ provenance }: { provenance: Provenance }) {
  return (
    <div className="fact-source">
      {provenance.source && (
        <p className="hint">
          {sourceLabels[provenance.source]}
          {provenance.confirmed_by_user && provenance.source !== 'user_edit' ? ' · Confirmed by your group' : ''}
        </p>
      )}
      {provenance.evidence_text && <blockquote>{provenance.evidence_text}</blockquote>}
      {provenance.json_pointer && <p className="hint">Import field <code>{provenance.json_pointer}</code></p>}
      {provenance.explanation && <p className="hint">{provenance.explanation}</p>}
    </div>
  )
}

export function FactSummary({ observation, kind }: { observation: Observation; kind: string }) {
  return (
    <div className="fact-summary">
      <p className="fact-value"><span>{kind}</span> {observationText(observation)}</p>
      {'source_wording' in observation && observation.source_wording && (
        <p className="hint">Source wording “{observation.source_wording}”</p>
      )}
      <FactSource provenance={observation} />
    </div>
  )
}

export default function FactEditor({ field, edit, onEdit }: {
  field: FactField
  edit: EditDraft
  onEdit: (edit: EditDraft) => void
}) {
  const id = useId()
  const hasValue = field.kind !== 'amenity' && (edit.state === 'known' || edit.state === 'conditional')
  const states = [
    ...(field.kind === 'amenity' ? ['present', 'absent'] : ['known']),
    'unknown', 'conditional', 'conflicting',
  ]
  const options = field.kind === 'boolean' ? ['true', 'false'] : field.options

  return (
    <div className="fact-editor">
      <div className="field">
        <label htmlFor={id + '-state'}>{field.label} status</label>
        <select
          id={id + '-state'}
          value={edit.state}
          onChange={(event) => onEdit({ ...edit, state: event.currentTarget.value as EditDraft['state'] })}
        >
          {states.map((state) => <option key={state} value={state}>{observationLabel(state)}</option>)}
        </select>
      </div>
      {hasValue && field.kind === 'coordinates' && (
        <div className="coordinate-editor">
          {(['latitude', 'longitude'] as const).map((axis) => (
            <div className="field" key={axis}>
              <label htmlFor={id + axis}>{observationLabel(axis)}</label>
              <input
                id={id + axis}
                inputMode="decimal"
                value={edit.coordinates[axis]}
                onChange={(event) => onEdit({
                  ...edit, coordinates: { ...edit.coordinates, [axis]: event.currentTarget.value },
                })}
              />
            </div>
          ))}
          <div className="field">
            <label htmlFor={id + '-precision'}>Coordinate precision</label>
            <select
              id={id + '-precision'}
              value={edit.coordinates.precision}
              onChange={(event) => onEdit({
                ...edit,
                coordinates: { ...edit.coordinates, precision: event.currentTarget.value as EditDraft['coordinates']['precision'] },
              })}
            >
              {['exact', 'approximate', 'unknown'].map((item) => (
                <option key={item} value={item}>{observationLabel(item)}</option>
              ))}
            </select>
          </div>
        </div>
      )}
      {hasValue && field.kind !== 'coordinates' && (
        <div className="field">
          <label htmlFor={id + '-value'}>{field.label} value</label>
          {options ? (
            <select
              id={id + '-value'}
              value={edit.value}
              onChange={(event) => onEdit({ ...edit, value: event.currentTarget.value })}
            >
              <option value="">Choose…</option>
              {options.map((value) => (
                <option key={value} value={value}>
                  {value === 'true' ? 'Yes' : value === 'false' ? 'No' : observationLabel(value)}
                </option>
              ))}
            </select>
          ) : field.path === 'cancellation' || field.path === 'pets.restrictions' ? (
            <textarea
              id={id + '-value'}
              rows={3}
              maxLength={2000}
              value={edit.value}
              onChange={(event) => onEdit({ ...edit, value: event.currentTarget.value })}
            />
          ) : (
            <input
              id={id + '-value'}
              type={field.kind === 'date' ? 'date' : 'text'}
              inputMode={field.kind === 'count' ? 'numeric' : field.kind === 'money' ? 'decimal' : undefined}
              maxLength={field.kind === 'currency' ? 3 : 2000}
              value={edit.value}
              onChange={(event) => onEdit({ ...edit, value: event.currentTarget.value })}
            />
          )}
          {field.path === 'pets.restrictions' && <p className="hint">Leave blank with Known only if you confirmed there are no restrictions.</p>}
        </div>
      )}
      {edit.state === 'conditional' && (
        <div className="field">
          <label htmlFor={id + '-condition'}>Conditions for {field.label.toLowerCase()}</label>
          <textarea
            id={id + '-condition'}
            rows={2}
            maxLength={2000}
            value={edit.conditions}
            onChange={(event) => onEdit({ ...edit, conditions: event.currentTarget.value })}
          />
        </div>
      )}
      <details className="edit-evidence">
        <summary>Evidence and explanation</summary>
        <div className="field">
          <label htmlFor={id + '-evidence'}>Exact excerpt from the saved input (optional)</label>
          <textarea
            id={id + '-evidence'}
            rows={2}
            maxLength={2000}
            value={edit.evidence}
            onChange={(event) => onEdit({ ...edit, evidence: event.currentTarget.value })}
          />
        </div>
        <div className="field">
          <label htmlFor={id + '-explanation'}>How the group verified this correction (optional)</label>
          <textarea
            id={id + '-explanation'}
            rows={2}
            maxLength={4000}
            value={edit.explanation}
            onChange={(event) => onEdit({ ...edit, explanation: event.currentTarget.value })}
          />
        </div>
      </details>
    </div>
  )
}
