import type * as Api from "../src/api/types";
import { API, expect, test } from "./lab";

/** Fails to compile if a key is not in the type, and fails to run if it is not in the response. */
const keys = <T>(...names: (keyof T & string)[]) => [...names].sort();

test("the running backend returns exactly the fields the interface expects", async ({ lab, request }) => {
  const get = async (path: string) => {
    const response = await request.get(`${API}${path}`);
    expect(response.status(), path).toBe(200);
    return response.json();
  };
  const fields = (value: object) => Object.keys(value).sort();
  const q = `operation_id=${lab.op}`;
  const route = `${q}&source_host_id=${lab.hosts.operator}`;

  expect(fields(await get(`/operations/${lab.op}`))).toEqual(
    keys<Api.Operation>("id", "name", "status", "scope_definition", "created_at"),
  );
  expect(fields((await get(`/hosts?${q}`))[0])).toEqual(
    keys<Api.Host>("id", "operation_id", "hostname", "primary_role", "evidence_source", "created_at", "updated_at"),
  );
  expect(fields((await get(`/networks?${q}`))[0])).toEqual(
    keys<Api.Network>("id", "operation_id", "cidr", "label", "is_target_scope", "created_at", "updated_at"),
  );
  expect(fields((await get(`/network-interfaces?${q}`))[0])).toEqual(
    keys<Api.NetworkInterface>("id", "host_id", "network_id", "ip_address", "interface_name", "created_at", "updated_at"),
  );
  expect(fields((await get(`/tunnels?${q}`))[0])).toEqual(
    keys<Api.Tunnel>(
      "id", "operation_id", "tunnel_type", "technology", "source_host_id", "target_host_id", "state",
      "state_updated_at", "last_verified_at", "listener_port", "listener_protocol", "evidence_source",
      "created_at", "updated_at",
    ),
  );
  expect(fields((await get(`/dependencies?${q}`))[0])).toEqual(
    keys<Api.Dependency>("id", "dependent_tunnel_id", "depends_on_tunnel_id", "dependency_type", "created_at"),
  );
  expect(fields((await get(`/events?${q}`))[0])).toEqual(
    keys<Api.OperationEvent>("id", "operation_id", "event_type", "payload", "source", "occurred_at", "ingested_at"),
  );
  expect(fields(await get(`/dependencies/${lab.tunnels.chisel}/impact`))).toEqual(
    keys<Api.DependencyImpact>("tunnel_id", "impacted_tunnel_ids"),
  );
  expect(fields(await get(`/routes/reachable?${route}`))).toEqual(
    keys<Api.Reachability>("source_host_id", "reachable_host_ids"),
  );
  const routes = await get(`/routes/alternatives?${route}&destination_host_id=${lab.hosts.dc}`);
  expect(fields(routes)).toEqual(keys<Api.RouteAlternatives>("reachable", "detail", "alternatives"));
  expect(fields(routes.alternatives[0])).toEqual(keys<Api.RouteAlternative>("nodes", "hops", "total_cost"));
  expect(fields(routes.alternatives[0].hops[0])).toEqual(
    keys<Api.RouteHop>("source_host_id", "target_host_id", "tunnel_id", "state", "cost"),
  );
  const spof = await get(`/routes/single-points-of-failure?${route}&destination_host_ids=${lab.hosts.dc}`);
  expect(fields(spof)).toEqual(
    keys<Api.SinglePointsOfFailure>(
      "source_host_id", "already_unreachable_destination_host_ids",
      "single_point_of_failure_hosts", "single_point_of_failure_tunnels",
    ),
  );
});
