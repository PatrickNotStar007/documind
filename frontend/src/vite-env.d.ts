/**
 * Typed access to the few Vite environment variables this app reads.
 * Vite's own `ImportMetaEnv` leaves custom keys untyped (`any`), so they are
 * declared here to keep `import.meta.env` checks honest.
 */
interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string
}
