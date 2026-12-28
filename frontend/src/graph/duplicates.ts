import type { Host, Network, NetworkInterface } from "../api/types";

/**
 * Hosts that might be the same machine recorded twice: they share an address or
 * a hostname. Only a hint. The same address behind two pivots is routine, so
 * the decision is the operator's.
 */
export function possibleDuplicates(host: Host, hosts: Host[], interfaces: NetworkInterface[]): Host[] {
  const own = new Set(interfaces.filter((i) => i.host_id === host.id).map((i) => i.ip_address));
  const sharing = new Set(interfaces.filter((i) => own.has(i.ip_address)).map((i) => i.host_id));
  const name = host.hostname?.toLowerCase();
  return hosts.filter(
    (other) => other.id !== host.id && (sharing.has(other.id) || (name && other.hostname?.toLowerCase() === name)),
  );
}

export const sameRange = (network: Network, networks: Network[]): Network[] =>
  networks.filter((other) => other.id !== network.id && other.cidr === network.cidr);
