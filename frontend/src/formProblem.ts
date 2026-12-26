import { RequestError } from './api'
import type { FormError } from './feedback'

export function formProblem(problem: unknown): FormError | null {
  if (problem instanceof RequestError && problem.code === 'STALE_REVISION') return null
  return problem instanceof Error ? problem : { message: 'Something went wrong. Try again.' }
}

export function fieldIssue(error: FormError | null, field: string) {
  return error?.issues?.find((issue) => issue.field === field)?.message
}
