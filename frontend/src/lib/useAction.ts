import { ApiError } from '../api/client'
import { useToast } from '../components/toast'

interface RunOptions {
  success: string // success toast message
  onSuccess?: () => void // extra side effect (e.g. close a modal, clear a field)
}

/**
 * Runs a mutation (via its `mutateAsync`) with toast feedback: a success toast on completion,
 * and on failure an error toast whose "Try again" button re-runs the same call. React Query's
 * own onSuccess (cache invalidation) still fires — this only layers UX feedback on top.
 */
export function useAction() {
  const { showToast } = useToast()

  return function run(mutateAsync: () => Promise<unknown>, opts: RunOptions): void {
    const attempt = () => {
      mutateAsync()
        .then(() => {
          showToast({ type: 'success', message: opts.success })
          opts.onSuccess?.()
        })
        .catch((error: unknown) => {
          showToast({
            type: 'error',
            message: error instanceof ApiError ? error.message : 'Action failed.',
            retry: attempt,
          })
        })
    }
    attempt()
  }
}
