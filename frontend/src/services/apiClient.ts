/**
 * Minimal API client base. Phase 4 adds real request functions here for
 * operations, hosts, tunnels and routes once the topology UI exists;
 * Phase 2 only needs the base URL resolved correctly against the
 * backend's current port mapping (18080, not 8000 -- see
 * infrastructure/docker/docker-compose.yml and the root README).
 */
export const API_BASE_URL: string =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://localhost:18080";
