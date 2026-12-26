import type { Issue } from './api'

export interface FormError {
  message: string
  issues?: Issue[]
}

export function ErrorNotice({ error }: { error: FormError | null }) {
  if (!error) return null

  return (
    <div className="notice notice-error" role="alert">
      <p>{error.message}</p>
      {error.issues && error.issues.length > 0 && (
        <ul>{error.issues.map((issue, index) => <li key={index}>{issue.message}</li>)}</ul>
      )}
    </div>
  )
}
